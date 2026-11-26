"""The only module that runs FFmpeg and ffprobe, plus the small audio helpers around them."""

import json
import os
import re
import statistics
import subprocess
import wave
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np

from studio.models import ClipInfo
from studio.timeutil import format_time

STANDARD_RATES = [
    Fraction(24000, 1001),
    Fraction(24),
    Fraction(25),
    Fraction(30000, 1001),
    Fraction(30),
    Fraction(48),
    Fraction(50),
    Fraction(60000, 1001),
    Fraction(60),
    Fraction(120000, 1001),
    Fraction(120),
]
STANDARD_RATE_TOLERANCE = Fraction(5, 1000)

# Timestamps: an interval counts as irregular if it is 10 % away from the median one, and the clip
# is VFR if over 2 % of the intervals are. A few dropped frames don't make a clip VFR.
VFR_SAMPLE_SECONDS = 10
VFR_INTERVAL_TOLERANCE = 0.10
VFR_IRREGULAR_RATIO = 0.02

CHANNEL_SAMPLE_SECONDS = 60
INDEPENDENT_CHANNELS_MAX_CORRELATION = 0.5
SILENT_CHANNEL_RATIO = 0.03  # about 30 dB below the other channel

CFR_CRF = 18
CFR_PRESET = "veryfast"
CFR_AUDIO_BITRATE = "256k"

PREVIEW_CRF = 23
PREVIEW_PRESET = "veryfast"
PREVIEW_AUDIO_BITRATE = "96k"
PREVIEW_BLACK_FPS = 30
# libass, at the info level: "fontselect: (Montserrat, 700, 0) -> Montserrat-Bold, 0, ..." for a
# font from fontsdir, or a path like /usr/share/fonts/... when it fell back to the system's.
_FONTSELECT = re.compile(r"fontselect: \((?P<family>.+?), \d+, \d+\) -> (?P<chosen>[^,]+),")

ERROR_TAIL = 300  # for a file's problem, the end of stderr says the most

DEVICE_TAGS = (
    "com.apple.quicktime.model",
    "com.android.model",
    "model",
    "com.apple.quicktime.make",
    "com.android.manufacturer",
    "make",
)


@dataclass(frozen=True)
class FontChoice:
    """Which font libass used for a requested family, and whether it came from fontsdir."""

    family: str
    chosen: str
    from_fontsdir: bool


class MediaError(RuntimeError):
    """FFmpeg or ffprobe failed, or isn't installed."""


class MediaToolError(MediaError):
    """FFmpeg or ffprobe itself doesn't work, whatever the file: nothing can go on without it."""


def probe(path: Path, root: Path) -> ClipInfo | None:
    """Describe a media file. None if it has neither video nor audio."""
    data = _ffprobe_json(path, ["-show_format", "-show_streams"])
    streams = data.get("streams", [])
    video = next((s for s in streams if _is_real_video(s)), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None and audio is None:
        return None
    file_format = data.get("format", {})
    tags = _merged_tags(file_format, video, audio, *streams)

    info: dict[str, Any] = {
        "path": path.relative_to(root).as_posix(),
        "kind": "video" if video else "audio",
        "duration": format_time(_duration(video or audio or {}, file_format)),
        "size_bytes": path.stat().st_size,
        "codec": (video or audio or {}).get("codec_name"),
        "timecode": tags.get("timecode"),
        "creation_time": tags.get("creation_time"),
        "device": next((tags[tag] for tag in DEVICE_TAGS if tags.get(tag)), None),
    }
    if video is not None:
        info |= _video_fields(path, video)
    if audio is not None:
        channels = int(audio.get("channels", 0))
        info |= {
            "has_audio": True,
            "channels": channels,
            "sample_rate": int(audio["sample_rate"]) if audio.get("sample_rate") else None,
        }
        if video is not None:
            info["audio_lead"] = format_time(_audio_lead(video, audio))
        if channels == 2:
            duration = float(_duration(audio, file_format))
            info["independent_channels"] = _sample_channel_independence(path, duration)
    return ClipInfo(**info)


def decode_audio(path: Path, rate: int) -> np.ndarray:
    """The whole audio of a file as mono float32 at `rate`. Empty if it has no audio."""
    streams = _audio_streams(path)
    if not streams:
        return np.zeros(0, dtype=np.float32)
    raw = _run_ffmpeg_bytes(["-i", str(path), "-vn", "-ac", "1", "-ar", str(rate), *_RAW_FLOAT])
    return _trim_to_streams(np.frombuffer(raw, dtype=np.float32), streams, rate)


def decode_channel(path: Path, channel: int, rate: int) -> np.ndarray:
    """One channel (1-based) of a file as mono float32 at `rate`."""
    pan = f"pan=mono|c0=c{channel - 1}"
    raw = _run_ffmpeg_bytes(["-i", str(path), "-vn", "-af", pan, "-ar", str(rate), *_RAW_FLOAT])
    return _trim_to_streams(np.frombuffer(raw, dtype=np.float32), _audio_streams(path), rate)


def _audio_streams(path: Path) -> list[dict[str, Any]]:
    return _ffprobe_json(path, ["-select_streams", "a", "-show_streams"]).get("streams", [])


def _trim_to_streams(decoded: np.ndarray, streams: list[dict[str, Any]], rate: int) -> np.ndarray:
    """Cut what a decoder returns past the declared end of the audio.

    That is the padding of the last AAC frame, which some FFmpeg builds (8.0.1 on Ubuntu) decode
    as if it were sound. A stream shorter than declared is never padded.
    """
    declared = max((_duration(stream, {}) for stream in streams), default=Fraction(0))
    if declared <= 0:
        return decoded  # nothing declared: trust the decoder
    keep = int(declared * rate + Fraction(1, 2))
    return decoded[:keep] if len(decoded) > keep else decoded


def wav_duration(path: Path) -> Fraction:
    """The exact length of a WAV file, from its sample count."""
    with wave.open(str(path), "rb") as file:
        return Fraction(file.getnframes(), file.getframerate())


def channels_are_independent(left: np.ndarray, right: np.ndarray) -> bool:
    """True if two channels carry different signals: separate mics, not stereo or dual mono."""
    left_level = float(np.sqrt(np.mean(np.square(left, dtype=np.float64)))) if len(left) else 0.0
    right_level = float(np.sqrt(np.mean(np.square(right, dtype=np.float64)))) if len(right) else 0.0
    if min(left_level, right_level) <= max(left_level, right_level) * SILENT_CHANNEL_RATIO:
        return False
    correlation = float(np.corrcoef(left, right)[0, 1])
    return abs(correlation) < INDEPENDENT_CHANNELS_MAX_CORRELATION


def nominal_fps(r_frame_rate: Fraction | None, avg_frame_rate: Fraction | None) -> Fraction | None:
    """The rate a clip is meant to run at.

    The average when it is close to a standard rate. Otherwise frames are missing, so the average
    is too low and r_frame_rate tells the real rate, if that is a standard one.
    """
    if avg_frame_rate is None or avg_frame_rate <= 0:
        return r_frame_rate
    snapped = _snap_to_standard(avg_frame_rate)
    if snapped in STANDARD_RATES or r_frame_rate is None:
        return snapped
    return r_frame_rate if r_frame_rate in STANDARD_RATES else snapped


def timestamps_are_irregular(timestamps: list[int]) -> bool:
    """True if the frame timestamps of a sample don't follow a steady rate."""
    # Sorted for B-frames; deduplicated because two sampled intervals can overlap after seeking.
    ordered = sorted(set(timestamps))
    intervals = [later - earlier for earlier, later in pairwise(ordered)]
    if len(intervals) < 2:
        return False
    median = statistics.median(intervals)
    if median <= 0:
        return False
    irregular = sum(abs(i - median) > median * VFR_INTERVAL_TOLERANCE for i in intervals)
    return irregular / len(intervals) > VFR_IRREGULAR_RATIO


def make_cfr_copy(
    source: Path,
    destination: Path,
    fps: Fraction,
    duration_seconds: float,
    on_progress: Callable[[float], None] | None = None,
) -> None:
    """Transcode to constant frame rate: H.264, CRF 18, same nominal fps. Written atomically."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_name(f"{destination.stem}.tmp{destination.suffix}")
    command = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-nostats",
        "-progress",
        "pipe:1",
        "-i",
        str(source),
        "-map",
        "0:v:0",
        "-map",
        "0:a?",
        "-fps_mode",
        "cfr",
        "-r",
        f"{fps.numerator}/{fps.denominator}",
        "-c:v",
        "libx264",
        "-crf",
        str(CFR_CRF),
        "-preset",
        CFR_PRESET,
        "-c:a",
        "aac",
        "-b:a",
        CFR_AUDIO_BITRATE,
        str(tmp),
    ]
    try:
        process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
    except FileNotFoundError as exc:
        raise MediaToolError(_MISSING_TOOL) from exc
    assert process.stdout is not None
    for line in process.stdout:
        key, _, value = line.strip().partition("=")
        if key == "out_time_us" and on_progress and duration_seconds > 0 and value.isdigit():
            on_progress(min(int(value) / 1_000_000 / duration_seconds, 1.0))
    _, errors = process.communicate()
    if process.returncode != 0:
        tmp.unlink(missing_ok=True)
        _check_tool("ffmpeg")
        raise MediaError(f"ffmpeg a eșuat pe {source.name}: {errors.strip()[-ERROR_TAIL:]}")
    os.replace(tmp, destination)


def require_libass() -> None:
    """Burning subtitles in needs FFmpeg built with libass: without it, stop with FFmpeg's word."""
    try:
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, check=False
        )
    except FileNotFoundError as exc:
        raise MediaToolError(_MISSING_TOOL) from exc
    if result.returncode != 0:
        _check_tool("ffmpeg")
        raise MediaToolError(f"ffmpeg -filters a eșuat: {result.stderr.strip()[-ERROR_TAIL:]}")
    names = {line.split()[1] for line in result.stdout.splitlines() if len(line.split()) > 2}
    if "subtitles" not in names:
        raise MediaToolError(
            "ffmpeg nu are libass (filtrul subtitles): vezi instalarea din README."
        )


def render_subtitle_preview(
    *,
    video: Path | None,
    video_start: Fraction,
    audio: Path,
    audio_start: Fraction,
    duration: Fraction,
    subtitles: Path,
    fonts_dir: Path,
    width: int,
    height: int,
    destination: Path,
) -> list[FontChoice]:
    """An MP4 of `duration`: the video cropped to width×height (or black), the subtitles burned in.

    Returns the fonts libass chose, so a silent fallback to a system font can be reported.
    Written atomically.
    """
    if duration <= 0 or video_start < 0 or audio_start < 0:
        raise ValueError(f"Bad preview interval: {video_start}, {audio_start}, {duration}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_name(f"{destination.stem}.tmp{destination.suffix}")
    seconds = _seconds(duration)
    if video is None:
        picture = ["-f", "lavfi", "-i", f"color=c=black:s={width}x{height}:r={PREVIEW_BLACK_FPS}"]
    else:
        picture = ["-ss", _seconds(video_start), "-t", seconds, "-i", str(video)]
    frame = (
        f"crop=w='min(iw,ih*{width}/{height})':h='min(ih,iw*{height}/{width})',"
        f"scale={width}:{height},setsar=1,"
        f"subtitles=filename={_filter_value(subtitles)}:fontsdir={_filter_value(fonts_dir)}"
    )
    command = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-nostdin",
        "-nostats",
        "-v",
        "info",  # the level at which libass says which font it chose
        *picture,
        "-ss",
        _seconds(audio_start),
        "-t",
        seconds,
        "-i",
        str(audio),
        "-filter_complex",
        f"[0:v]{frame}[v]",
        "-map",
        "[v]",
        "-map",
        "1:a:0",
        "-t",
        seconds,
        "-c:v",
        "libx264",
        "-crf",
        str(PREVIEW_CRF),
        "-preset",
        PREVIEW_PRESET,
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        PREVIEW_AUDIO_BITRATE,
        "-movflags",
        "+faststart",
        str(tmp),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        raise MediaToolError(_MISSING_TOOL) from exc
    if result.returncode != 0:
        tmp.unlink(missing_ok=True)
        _check_tool("ffmpeg")
        errors = "\n".join(
            line for line in result.stderr.splitlines() if "fontselect" not in line
        ).strip()
        raise MediaError(f"ffmpeg a eșuat pe preview: {errors[-ERROR_TAIL:]}")
    os.replace(tmp, destination)
    return font_choices(result.stderr)


def font_choices(log: str) -> list[FontChoice]:
    """The fontselect lines of a libass log, once per family and chosen font, in order."""
    choices: list[FontChoice] = []
    for match in _FONTSELECT.finditer(log):
        chosen = match["chosen"].strip()
        # A font loaded from fontsdir is named by itself; a system one by its path. A system font
        # is reported even when it is the same family: then assets/fonts isn't the one in use.
        from_fontsdir = not Path(chosen).is_absolute()
        choice = FontChoice(match["family"].strip(), chosen, from_fontsdir)
        if choice not in choices:
            choices.append(choice)
    return choices


def _seconds(value: Fraction) -> str:
    return f"{float(value):.6f}"


def _filter_value(path: Path) -> str:
    """A path as an option value inside a filter graph: escaped once for the option (: ' \\),
    then again for the graph (, ; [ ] ' \\)."""
    value = str(path)
    for char in ("\\", "'", ":"):
        value = value.replace(char, f"\\{char}")
    for char in ("\\", "'", ",", ";", "[", "]"):
        value = value.replace(char, f"\\{char}")
    return value


def write_wav(path: Path, samples: np.ndarray, rate: int) -> None:
    """Write mono float samples as 16-bit PCM, through a temporary file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(str(tmp), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(pcm.tobytes())
    os.replace(tmp, path)


_RAW_FLOAT = ["-f", "f32le", "-acodec", "pcm_f32le", "-"]
_MISSING_TOOL = "Nu găsesc ffmpeg/ffprobe în PATH (vezi README)."


def _is_real_video(stream: dict[str, Any]) -> bool:
    """A video stream that isn't cover art or a thumbnail embedded in the file."""
    if stream.get("codec_type") != "video":
        return False
    return not stream.get("disposition", {}).get("attached_pic")


def _merged_tags(*sections: dict[str, Any] | None) -> dict[str, str]:
    """Tags from every section, lowercase; the earlier section wins."""
    tags: dict[str, str] = {}
    for section in sections:
        for key, value in ((section or {}).get("tags") or {}).items():
            tags.setdefault(key.lower(), value)
    return tags


def _duration(stream: dict[str, Any], file_format: dict[str, Any]) -> Fraction:
    """The most exact duration available: stream ticks, then the decimal fields."""
    time_base = _rate(stream.get("time_base"))
    ticks = stream.get("duration_ts")
    if time_base is not None and ticks is not None:
        return int(ticks) * time_base
    for value in (stream.get("duration"), file_format.get("duration")):
        if value is not None:
            return Fraction(value)
    return Fraction(0)


def _video_fields(path: Path, video: dict[str, Any]) -> dict[str, Any]:
    rotation = _rotation(video)
    width, height = video.get("width"), video.get("height")
    if rotation in (90, 270):
        width, height = height, width
    fps = nominal_fps(_rate(video.get("r_frame_rate")), _rate(video.get("avg_frame_rate")))
    return {
        "fps": f"{fps.numerator}/{fps.denominator}" if fps else None,
        "width": width,
        "height": height,
        "rotation": rotation,
        "vfr": _sample_is_vfr(path, video),
    }


def _rotation(video: dict[str, Any]) -> int:
    for side_data in video.get("side_data_list", []):
        if "rotation" in side_data:
            return round(float(side_data["rotation"])) % 360
    rotate = (video.get("tags") or {}).get("rotate")
    return round(float(rotate)) % 360 if rotate else 0


def _audio_lead(video: dict[str, Any], audio: dict[str, Any]) -> Fraction:
    """How long after the first frame the first audio sample comes.

    A negative start time is encoder priming, which the decoder discards, so it counts as zero.
    """
    video_start = _start_time(video)
    audio_start = _start_time(audio)
    return max(audio_start, Fraction(0)) - max(video_start, Fraction(0))


def _start_time(stream: dict[str, Any]) -> Fraction:
    time_base = _rate(stream.get("time_base"))
    ticks = stream.get("start_pts")
    if time_base is not None and isinstance(ticks, int):
        return ticks * time_base
    value = stream.get("start_time")
    return Fraction(value) if value not in (None, "N/A") else Fraction(0)


def _rate(text: str | None) -> Fraction | None:
    """A rational from ffprobe, like "30000/1001"; None for "0/0" or a missing one."""
    if not text:
        return None
    try:
        value = Fraction(text)
    except (ValueError, ZeroDivisionError):
        return None
    return value if value != 0 else None


def _snap_to_standard(rate: Fraction) -> Fraction:
    nearest = min(STANDARD_RATES, key=lambda standard: abs(standard - rate))
    if abs(nearest - rate) <= rate * STANDARD_RATE_TOLERANCE:
        return nearest
    return rate.limit_denominator(1001)


def _sample_is_vfr(path: Path, video: dict[str, Any]) -> bool:
    """Decide from frame timestamps at the start and the middle of the clip.

    Comparing r_frame_rate with avg_frame_rate would be cheaper, but they also differ on regular
    files, and a false alarm means hours of transcoding 4K for nothing.
    """
    duration = float(_duration(video, {}))
    middle = max(duration / 2 - VFR_SAMPLE_SECONDS / 2, VFR_SAMPLE_SECONDS)
    intervals = f"%+{VFR_SAMPLE_SECONDS}"
    if duration > VFR_SAMPLE_SECONDS * 2:
        intervals += f",{middle:.3f}%+{VFR_SAMPLE_SECONDS}"
    data = _ffprobe_json(
        path,
        ["-select_streams", "v:0", "-read_intervals", intervals, "-show_entries", "packet=pts"],
    )
    return timestamps_are_irregular(
        [p["pts"] for p in data.get("packets", []) if isinstance(p.get("pts"), int)]
    )


def _sample_channel_independence(path: Path, duration: float) -> bool:
    """Compare the channels of a stereo file over a sample from its first third."""
    start = max(duration / 3 - CHANNEL_SAMPLE_SECONDS / 2, 0)
    raw = _run_ffmpeg_bytes(
        [
            "-ss",
            f"{start:.3f}",
            "-t",
            str(CHANNEL_SAMPLE_SECONDS),
            "-i",
            str(path),
            "-vn",
            "-ac",
            "2",
            "-ar",
            "8000",
            *_RAW_FLOAT,
        ]
    )
    samples = np.frombuffer(raw, dtype=np.float32)
    return channels_are_independent(samples[0::2], samples[1::2])


def _ffprobe_json(path: Path, arguments: list[str]) -> dict[str, Any]:
    command = ["ffprobe", "-v", "error", "-print_format", "json", *arguments, str(path)]
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        raise MediaToolError(_MISSING_TOOL) from exc
    if result.returncode != 0:
        _check_tool("ffprobe")
        errors = result.stderr.strip().replace(f"{path}: ", "")[-ERROR_TAIL:]
        raise MediaError(f"ffprobe a eșuat pe {path.name}: {errors}")
    return json.loads(result.stdout)


def _check_tool(tool: str) -> None:
    """After a failure: was it the file, or does the tool fail on anything at all?"""
    try:
        result = subprocess.run([tool, "-version"], capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        raise MediaToolError(_MISSING_TOOL) from exc
    if result.returncode != 0:
        # The cause comes first here, for example a shared library the loader can't find.
        lines = result.stderr.strip().splitlines()
        raise MediaToolError(f"{tool} nu pornește: {lines[0] if lines else result.returncode}")


def _run_ffmpeg_bytes(arguments: list[str]) -> bytes:
    command = ["ffmpeg", "-v", "error", "-nostdin", *arguments]
    try:
        result = subprocess.run(command, capture_output=True, check=False)
    except FileNotFoundError as exc:
        raise MediaToolError(_MISSING_TOOL) from exc
    if result.returncode != 0:
        _check_tool("ffmpeg")
        errors = result.stderr.decode("utf-8", "replace").strip()[-ERROR_TAIL:]
        raise MediaError(f"ffmpeg a eșuat: {errors}")
    return result.stdout
