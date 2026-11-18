"""Synthetic media for the setup test matrix (docs/SETUP_DETECTION.md section 8).

Everything is generated with FFmpeg `lavfi` (testsrc2 + drawtext) and numpy/scipy audio. No
downloads, no real footage. Generation is deterministic (a fixed seed per scenario), done once and
cached in `backend/tests/fixtures/generated/<name>/`:

    generated/<name>/episode/          what the pipeline gets: media + episode.toml, nothing else
    generated/<name>/ground_truth.json exact offsets, speech schedule, expected setup/warnings

Public API: `SCENARIOS`, `build(name) -> Path`. Run as a script:

    python make_fixtures.py [--all | name ...] [--force]

How the world is modelled. A master timeline (t = 0) with N "speakers": distinct band-limited
noise signals with a syllable-like envelope (3-6 Hz, random), following a known schedule with
pauses and overlaps. Every device (camera, recorder, microphone) hears the speakers through its
own gains, its own short FIR (direct path + echoes), and its own noise floor, so no two devices
carry identical audio. A clip is a slice of its device signal that starts at an exact sample
(16 kHz) of the master timeline; its video starts at the same instant.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import zlib
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Literal

import numpy as np
from scipy import signal
from scipy.io import wavfile

try:  # the repo helper, when the `studio` package is importable
    from studio.timeutil import format_time
except ImportError:  # pragma: no cover - the script also runs with a bare interpreter

    def format_time(value: Fraction | int) -> str:
        value = Fraction(value)
        if value.denominator == 1:
            return f"{value.numerator}s"
        return f"{value.numerator}/{value.denominator}s"


# Bump to force every scenario to regenerate (generator logic or truth format changed).
FIXTURES_VERSION = 9

SR = 16_000  # audio sample rate of every device
HERE = Path(__file__).resolve().parent
GENERATED = HERE / "generated"
VERSION_FILE = ".fixtures_version"
GAP_MIN = Fraction(1)  # seconds: smaller coverage holes are not reported as COVERAGE_GAP
BASE_WALL = datetime(2025, 3, 14, 10, 0, 0, tzinfo=UTC)
TC_BASE_SECONDS = 10 * 3600 + 30 * 60  # timecode 10:30:00:00 is master t = 0 in `timecode_ok`

# One distinct band and syllable rate per speaker.
BANDS = [(100, 900), (500, 2300), (1500, 4200), (250, 1500), (2500, 6000)]
RATES = [3.2, 4.4, 5.6, 3.8, 5.0]
SPEAKER_RMS = 0.12  # active-speech RMS (about -18 dBFS)
BLEED = 0.1  # -20 dB

Role = Literal["wide", "single", "two-shot"]


# --------------------------------------------------------------------------------------------
# Spec
# --------------------------------------------------------------------------------------------


@dataclass
class Ch:
    """What one audio channel hears: everything ("mix"), one speaker's mic ("mic"), or a camera
    near a speaker ("near": the speaker at full level, the others at `other_level`). A channel can
    also be noisier than usual (`noise_db`) or overdriven until it clips (`drive`)."""

    kind: Literal["mix", "mic", "near"]
    speaker: str | None = None
    other_level: float = 0.5
    noise_db: float | None = None
    drive: float = 1.0


@dataclass
class ClipSpec:
    file: str
    start: int  # samples at SR on the master timeline
    length: int | None = None  # samples; None = until the end of the master timeline
    timecode: str | None = None


@dataclass
class CameraSpec:
    id: str
    clips: list[ClipSpec]
    role: Role
    shows: list[str]
    audio: list[Ch] | None  # None = no audio track
    dual_mono: bool = False  # two channels, R is a copy of L
    width: int = 320
    height: int = 180
    fps: str = "30/1"
    vfr: bool = False
    rotation: int | None = None  # display rotation as ffprobe reports it (-90 = portrait phone)
    drift: Fraction | None = None  # master time per clip time (e.g. 541/540 = clip runs fast)
    timescale: int | None = None  # force the mp4 video track timescale
    timecode_start: bool = False  # tags follow the real position on the master timeline


@dataclass
class AudioFileSpec:
    id: str
    file: str
    kind: Literal["recorder", "mic"]
    channels: list[Ch]
    start: int
    length: int | None = None


@dataclass
class ScenarioSpec:
    name: str
    speakers: list[str]
    duration: int  # master timeline length, samples
    cameras: list[CameraSpec]
    audio_files: list[AudioFileSpec] = field(default_factory=list)
    needs_answers: bool = False
    manual_offset_camera: str | None = None  # id of a camera whose offset is in episode.toml
    reference_audio: str | None = None  # reference_audio in episode.toml
    timecode_mode: Literal["none", "ok", "wrong"] = "none"
    stereo_channel_map: dict[str, str] = field(default_factory=dict)  # for the question case
    lengths: tuple[int, int] = (20, 45)  # turn length range, tenths of a second
    overlaps: tuple[int, ...] = (1, 4)  # turn indices that start before the previous one ends
    note: str = ""

    @property
    def seed(self) -> int:
        return zlib.crc32(self.name.encode()) & 0x7FFFFFFF


def S(seconds: str | float) -> int:
    """Seconds -> samples at SR (exact for the decimal strings used here)."""
    value = Fraction(str(seconds)) * SR
    if value.denominator != 1:
        raise ValueError(f"{seconds} s is not a whole number of samples")
    return int(value)


def cam(
    cam_id: str,
    start: str | float,
    role: Role,
    shows: list[str],
    near: str | None = None,
    *,
    file: str | None = None,
    audio: bool = True,
    **kwargs,
) -> CameraSpec:
    channels = None
    if audio:
        channels = [Ch("near", near)] if near else [Ch("mix")]
    clip = ClipSpec(file or f"{cam_id}.mp4", S(start))
    return CameraSpec(cam_id, [clip], role, shows, channels, **kwargs)


def mic_file(speaker: str, start: str | float) -> AudioFileSpec:
    return AudioFileSpec(
        f"mic_{speaker}", f"mic_{speaker}.wav", "mic", [Ch("mic", speaker)], S(start)
    )


def recorder(start: str | float) -> AudioFileSpec:
    return AudioFileSpec("recorder", "recorder.wav", "recorder", [Ch("mix")], S(start))


def multichannel(speakers: list[str], start: str | float) -> AudioFileSpec:
    return AudioFileSpec(
        "mics", "mics.wav", "recorder", [Ch("mic", speaker) for speaker in speakers], S(start)
    )


NAMES = ["host", "guest", "guest2", "guest3", "guest4"]


def _spec(
    name: str,
    n_speakers: int,
    cameras: list[CameraSpec],
    audio_files: list[AudioFileSpec] | None = None,
    duration: str | int = 30,
    **kwargs,
) -> ScenarioSpec:
    spec = ScenarioSpec(name, NAMES[:n_speakers], S(duration), cameras, audio_files or [], **kwargs)
    for camera in spec.cameras:
        for clip in camera.clips:
            if clip.length is None:
                clip.length = spec.duration - clip.start
                if camera.drift is not None:
                    raise ValueError("drift cameras need an explicit clip length")
    for audio in spec.audio_files:
        if audio.length is None:
            audio.length = spec.duration - audio.start
    return spec


def _two_cams(name: str, **kwargs) -> ScenarioSpec:
    """The 2-camera base of the special cases: wide (both speakers) + a guest camera."""
    cameras = kwargs.pop("cameras", None) or [
        cam("cam_wide", "1.5", "wide", ["host", "guest"]),
        cam("cam_guest", "4.0", "single", ["guest"], "guest"),
    ]
    return _spec(name, 2, cameras, **kwargs)


def _build_scenarios() -> dict[str, ScenarioSpec]:
    specs: list[ScenarioSpec] = []
    wide2 = ["host", "guest"]
    wide3 = ["host", "guest", "guest2"]

    # --- standard grid -------------------------------------------------------------------
    specs.append(_spec("cam1_mix_spk1", 1, [cam("cam_main", "1.5", "single", ["host"], "host")]))
    specs.append(_spec("cam1_mix_spk2", 2, [cam("cam_wide", "1.5", "wide", wide2)]))
    specs.append(_two_cams("cam2_mix_spk2"))
    specs.append(
        _spec(
            "cam3_mix_spk3",
            3,
            [
                cam("cam_wide", "1.5", "wide", wide3),
                cam("cam_guest", "4.0", "single", ["guest"], "guest"),
                cam("cam_guest2", "2.5", "single", ["guest2"], "guest2"),
            ],
        )
    )
    specs.append(
        _spec(
            "cam2_dedicated_mix_spk2",
            2,
            [
                cam("cam_host", "1.5", "single", ["host"], "host"),
                cam("cam_guest", "4.0", "single", ["guest"], "guest"),
            ],
            reference_audio="cam_host",
        )
    )
    specs.append(_two_cams("cam2_recorder_spk2", audio_files=[recorder("0.7")]))
    specs.append(
        _spec(
            "cam1_recorder_spk3",
            3,
            [cam("cam_wide", "1.5", "wide", wide3)],
            [recorder("0.3")],
        )
    )
    specs.append(
        _two_cams(
            "cam2_mics_spk2", audio_files=[mic_file("host", "0.75"), mic_file("guest", "3.1875")]
        )
    )
    specs.append(
        _spec(
            "cam1_mics_spk2",
            2,
            [cam("cam_wide", "1.5", "wide", wide2)],
            [mic_file("host", "0.75"), mic_file("guest", "3.1875")],
        )
    )
    specs.append(
        _spec(
            "cam3_mics_spk3",
            3,
            [
                cam("cam_wide", "1.5", "wide", wide3),
                cam("cam_guest", "4.0", "single", ["guest"], "guest"),
                cam("cam_guest2", "2.5", "single", ["guest2"], "guest2"),
            ],
            [mic_file("host", "0.6"), mic_file("guest", "2.8125"), mic_file("guest2", "5.0625")],
        )
    )
    specs.append(_two_cams("cam2_multichannel_spk2", audio_files=[multichannel(wide2, "0.9")]))
    specs.append(
        _spec(
            "cam1_multichannel_spk3",
            3,
            [cam("cam_wide", "1.5", "wide", wide3)],
            [multichannel(wide3, "0.9")],
        )
    )
    specs.append(
        _spec(
            "cam2_hybrid_spk3",
            3,
            [
                cam("cam_wide", "1.5", "wide", wide3),
                cam("cam_guest2", "4.0", "single", ["guest2"], "guest2"),
            ],
            [mic_file("host", "0.75"), mic_file("guest", "3.9375")],
        )
    )
    specs.append(
        _spec(
            "cam1_mic_spk1",
            1,
            [cam("cam_main", "1.5", "single", ["host"], "host")],
            [mic_file("host", "0.75")],
        )
    )

    # --- special cases (2-camera base) ----------------------------------------------------
    specs.append(
        _two_cams(
            "split_files",
            cameras=[
                CameraSpec(
                    "cam_wide",
                    [
                        ClipSpec("C0001.MP4", S("1.5"), S("14")),
                        ClipSpec("C0002.MP4", S("15.5"), S("14.5")),
                    ],
                    "wide",
                    ["host", "guest"],
                    [Ch("mix")],
                ),
                cam("cam_guest", "4.0", "single", ["guest"], "guest"),
            ],
        )
    )
    specs.append(
        _two_cams(
            "split_gap",
            cameras=[
                CameraSpec(
                    "cam_wide",
                    [
                        ClipSpec("C0001.MP4", S("1.5"), S("12")),
                        ClipSpec("C0002.MP4", S("16.5"), S("13.5")),
                    ],
                    "wide",
                    ["host", "guest"],
                    [Ch("mix")],
                ),
                cam("cam_guest", "4.0", "single", ["guest"], "guest"),
            ],
        )
    )
    # The second file starts 0.25 s after the first ends, but creation_time (whole seconds) shows
    # them back to back, like the two files of ep02's DJI camera: only the sound can place it.
    specs.append(
        _two_cams(
            "split_hidden_gap",
            cameras=[
                CameraSpec(
                    "cam_wide",
                    [
                        ClipSpec("C0001.MP4", S("1.5"), S("14")),
                        ClipSpec("C0002.MP4", S("15.75"), S("14.25")),
                    ],
                    "wide",
                    ["host", "guest"],
                    [Ch("mix")],
                ),
                cam("cam_guest", "4.0", "single", ["guest"], "guest"),
            ],
            reference_audio="cam_wide",  # the split camera has to be the reference
        )
    )
    guest_short = cam("cam_guest", "4.0", "single", ["guest"], "guest")
    guest_short.clips[0].length = S("16")  # ends at 20 s, 10 s before the wide
    specs.append(
        _two_cams(
            "camera_stops_early",
            cameras=[cam("cam_wide", "1.5", "wide", wide2), guest_short],
        )
    )
    for name, manual in (("camera_no_audio", None), ("camera_no_audio_manual", "cam_guest")):
        specs.append(
            _two_cams(
                name,
                cameras=[
                    cam("cam_wide", "1.0", "wide", wide2),
                    cam("cam_guest", "4.5", "single", ["guest"], audio=False),
                ],
                manual_offset_camera=manual,
            )
        )
    specs.append(
        _two_cams(
            "vfr_clip",
            cameras=[
                cam("cam_wide", "1.5", "wide", wide2),
                cam("cam_guest", "4.0", "single", ["guest"], "guest", vfr=True),
            ],
        )
    )
    specs.append(
        _two_cams(
            "cfr_rounded_rates",
            cameras=[
                cam("cam_wide", "1.5", "wide", wide2, fps="30000/1001"),
                cam(
                    "cam_guest",
                    "4.0",
                    "single",
                    ["guest"],
                    "guest",
                    fps="30000/1001",
                    timescale=1000,
                ),
            ],
        )
    )
    specs.append(
        _two_cams(
            "big_offset",
            cameras=[
                cam("cam_wide", "0", "wide", wide2),
                cam("cam_guest", "8.5", "single", ["guest"], "guest"),
            ],
        )
    )
    drift_guest = cam("cam_guest", "1.5", "single", ["guest"], "guest", drift=Fraction(541, 540))
    drift_guest.clips[0].length = S("36")
    specs.append(
        _two_cams(
            "drift",
            duration=38,
            cameras=[cam("cam_wide", "0.5", "wide", wide2), drift_guest],
        )
    )
    specs.append(
        _two_cams(
            "timecode_ok",
            timecode_mode="ok",
            cameras=[
                cam("cam_wide", "1.5", "wide", wide2, timecode_start=True),
                cam("cam_guest", "4.0", "single", ["guest"], "guest", timecode_start=True),
            ],
        )
    )
    specs.append(
        _two_cams(
            "timecode_wrong",
            timecode_mode="wrong",
            cameras=[
                cam("cam_wide", "1.5", "wide", wide2),
                cam("cam_guest", "6.5", "single", ["guest"], "guest"),
            ],
        )
    )
    specs.append(
        _two_cams(
            "fps_mismatch",
            cameras=[
                cam("cam_wide", "1.5", "wide", wide2),
                cam("cam_guest", "4.0", "single", ["guest"], "guest", fps="25/1"),
            ],
        )
    )
    specs.append(
        _two_cams(
            "stereo_dual_mono",
            cameras=[
                cam("cam_wide", "1.5", "wide", wide2, dual_mono=True),
                cam("cam_guest", "4.0", "single", ["guest"], "guest"),
            ],
        )
    )
    split_wide = cam("cam_wide", "1.5", "wide", wide2)
    split_wide.audio = [Ch("mic", "host"), Ch("mic", "guest")]
    specs.append(
        _two_cams(
            "stereo_two_mics",
            cameras=[split_wide, cam("cam_guest", "4.0", "single", ["guest"], "guest")],
            needs_answers=True,
            stereo_channel_map={"cam_wide.mp4#1": "host", "cam_wide.mp4#2": "guest"},
        )
    )
    specs.append(
        _spec(
            "lowres_wide",
            2,
            [cam("cam_wide", "0.5", "wide", wide2, width=1920, height=1080)],
            duration=8,
            lengths=(12, 20),
            overlaps=(0,),
        )
    )
    specs.append(
        _spec(
            "five_speakers",
            5,
            [
                cam("cam_wide", "1.5", "wide", NAMES[:5]),
                cam("cam_guest", "4.0", "single", ["guest"], "guest"),
            ],
            duration=40,
            lengths=(15, 30),
            overlaps=(1, 4, 7),
        )
    )
    specs.append(
        _two_cams(
            "rotated_phone",
            cameras=[
                cam("cam_wide", "1.5", "wide", wide2),
                cam("cam_guest", "4.0", "single", ["guest"], "guest", rotation=-90),
            ],
        )
    )

    def _sounding(cam_id: str, start: str, channel: Ch) -> CameraSpec:
        return CameraSpec(cam_id, [ClipSpec(f"{cam_id}.mp4", S(start))], "wide", wide2, [channel])

    specs.append(
        _spec(
            "reference_choice",
            2,
            [
                _sounding("cam_noisy", "1.0", Ch("mix", noise_db=-22)),
                _sounding("cam_clipped", "1.5", Ch("mix", drive=9.0)),
                _sounding("cam_close", "2.0", Ch("near", "host", other_level=0.08)),
                _sounding("cam_clean", "2.5", Ch("mix")),
            ],
            duration=40,
            note="only cam_clean has a sound with no defect: it has to become the reference",
        )
    )
    return {spec.name: spec for spec in specs}


SCENARIOS: dict[str, ScenarioSpec] = _build_scenarios()


# --------------------------------------------------------------------------------------------
# Audio
# --------------------------------------------------------------------------------------------


def make_schedule(spec: ScenarioSpec) -> list[tuple[str, int, int]]:
    """Speech turns as (speaker, start, end) in tenths of a second on the master timeline."""
    rng = np.random.default_rng([spec.seed, 0])
    total = spec.duration * 10 // SR
    limit = total - 10  # nobody speaks in the last second
    counts = {s: 0 for s in spec.speakers}
    turns: list[tuple[str, int, int]] = []
    t, prev = 10, None
    for index in range(100):
        candidates = [s for s in spec.speakers if s != prev] or spec.speakers
        fewest = min(counts[s] for s in candidates)
        pool = [s for s in candidates if counts[s] == fewest]
        speaker = pool[int(rng.integers(len(pool)))]
        length = int(rng.integers(spec.lengths[0], spec.lengths[1] + 1))
        end = min(t + length, limit)
        if end - t < spec.lengths[0] // 2:
            break
        turns.append((speaker, t, end))
        counts[speaker] += 1
        prev = speaker
        if index in spec.overlaps and len(spec.speakers) > 1:
            t = end - min(int(rng.integers(6, 11)), length // 2)
        else:
            t = end + int(rng.integers(4, 13))
        if end >= limit:
            break
    return turns


def _syllable_envelope(rng: np.random.Generator, n: int, rate: float) -> np.ndarray:
    env = np.zeros(n)
    pos = 0
    while pos < n:
        period = SR / rate * rng.uniform(0.7, 1.3)
        width = max(int(period * rng.uniform(0.6, 0.9)), 8)
        amp = rng.uniform(0.25, 1.0)
        end = min(pos + width, n)
        env[pos:end] += amp * np.hanning(width)[: end - pos]
        pos += int(period)
    return env


def dry_signals(spec: ScenarioSpec, turns: list[tuple[str, int, int]]) -> dict[str, np.ndarray]:
    n = spec.duration
    smooth = np.hanning(481)
    smooth /= smooth.sum()
    out: dict[str, np.ndarray] = {}
    for k, speaker in enumerate(spec.speakers):
        rng = np.random.default_rng([spec.seed, 1, k])
        sos = signal.butter(4, BANDS[k], btype="band", fs=SR, output="sos")
        carrier = signal.sosfilt(sos, rng.standard_normal(n))
        gate = np.zeros(n)
        for who, a, b in turns:
            if who == speaker:
                gate[a * SR // 10 : b * SR // 10] = 1.0
        gate = np.convolve(gate, smooth, mode="same")
        sig = carrier * _syllable_envelope(rng, n, RATES[k]) * gate
        active = gate > 0.5
        sig *= SPEAKER_RMS / np.sqrt(np.mean(sig[active] ** 2))
        out[speaker] = sig
    return out


def _fir(rng: np.random.Generator) -> np.ndarray:
    """A short room-like response: direct path (tap 0, never delayed) plus a few echoes."""
    h = np.zeros(400)
    h[0] = 1.0
    for _ in range(3):
        h[int(rng.integers(20, 380))] += rng.uniform(0.05, 0.25) * rng.choice([-1, 1])
    tilt = np.array([1.0, rng.uniform(-0.35, 0.35)])
    return np.convolve(h, tilt)


def render_channel(
    spec: ScenarioSpec, dry: dict[str, np.ndarray], ch: Ch, device_key: tuple[int, ...]
) -> np.ndarray:
    """What one channel of one device records over the whole master timeline (float)."""
    rng = np.random.default_rng([spec.seed, 2, *device_key])
    fir = _fir(rng)
    gain = rng.uniform(0.7, 1.2)
    out = np.zeros(spec.duration)
    for speaker, sig in dry.items():
        if ch.kind == "mic":
            level = 1.0 if speaker == ch.speaker else BLEED
        elif ch.kind == "near":
            level = 1.0 if speaker == ch.speaker else ch.other_level
        else:
            level = 1.0
        level *= rng.uniform(0.85, 1.0)
        out += level * signal.fftconvolve(sig, fir)[: spec.duration]
    floor_db = rng.uniform(-56, -48)
    noise = signal.sosfilt(
        signal.butter(2, 4000, fs=SR, output="sos"), rng.standard_normal(spec.duration)
    )
    noise *= 10 ** ((ch.noise_db or floor_db) / 20) / np.std(noise)
    return ch.drive * gain * out + noise


def _to_int16(x: np.ndarray) -> np.ndarray:
    return np.round(np.clip(x, -0.98, 0.98) * 32767).astype(np.int16)


def _write_wav(path: Path, data: np.ndarray) -> None:
    wavfile.write(path, SR, data)


def render_device(
    spec: ScenarioSpec, dry: dict[str, np.ndarray], channels: list[Ch], device_index: int
) -> np.ndarray:
    """(channels, samples) float array for the whole master timeline."""
    return np.stack(
        [render_channel(spec, dry, ch, (device_index, i)) for i, ch in enumerate(channels)]
    )


# --------------------------------------------------------------------------------------------
# Video / muxing
# --------------------------------------------------------------------------------------------


def find_ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe is None or shutil.which("ffprobe") is None:
        raise RuntimeError(
            "ffmpeg/ffprobe not found in PATH: the fixture generator needs them "
            "(Ubuntu: sudo apt install ffmpeg; macOS: brew install ffmpeg-full)"
        )
    return exe


def find_font() -> str | None:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return path
    return None


def _run(cmd: list[str]) -> None:
    result = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:3])} failed:\n{result.stderr[-1500:]}")


def _wall_creation_time(skew: int, start: int) -> str:
    """creation_time as stored in an mp4 (whole seconds, UTC)."""
    wall = BASE_WALL + timedelta(seconds=skew) + timedelta(seconds=start // SR)
    return wall.strftime("%Y-%m-%dT%H:%M:%S.000000Z")


def _timecode(start: int, fps_int: int, base_seconds: int) -> str:
    frames_f = Fraction(start, SR) * fps_int
    if frames_f.denominator != 1:
        raise ValueError("timecode scenarios need frame-aligned starts")
    total = base_seconds * fps_int + int(frames_f)
    ff = total % fps_int
    secs = total // fps_int
    return f"{secs // 3600 % 24:02d}:{secs // 60 % 60:02d}:{secs % 60:02d}:{ff:02d}"


def _label_filters(
    label: str, start: int, width: int, height: int, drift: Fraction | None, font: str | None
) -> str:
    """Two drawtext layers: the camera name and the MASTER time of the frame."""
    size = max(min(width, height * 16 // 9) // 20, 12)
    font_opt = f"fontfile={font}:" if font else ""
    common = (
        f"drawtext={font_opt}fontsize={size}:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=3"
    )
    offset = f"{float(Fraction(start, SR)):.6f}"
    if drift is None:
        clock = f"%{{pts\\:hms\\:{offset}}}"
    else:
        # frame k of a drifting clip shows master time start + (k / fps) * drift
        master = f"(t*{drift.numerator}/{drift.denominator}+{offset})"
        clock = (
            f"%{{eif\\:floor({master}/60)\\:d\\:2}}\\:%{{eif\\:mod(floor({master})\\,60)\\:d\\:2}}"
            f".%{{eif\\:mod(floor({master}*1000)\\,1000)\\:d\\:3}}"
        )
    y1 = height * 3 // 10
    y2 = y1 + size * 3 // 2 + 6
    return (
        f"{common}:text='{label}':x=(w-text_w)/2:y={y1},"
        f"{common}:text='master {clock}':x=(w-text_w)/2:y={y2}"
    )


def encode_clip(
    path: Path,
    camera: CameraSpec,
    clip: ClipSpec,
    audio: np.ndarray | None,
    work: Path,
    creation_time: str,
    font: str | None,
) -> None:
    ffmpeg = find_ffmpeg()
    fps = Fraction(camera.fps)
    length = clip.length
    assert length is not None
    n_frames = round(Fraction(length, SR) * fps)
    coded_w, coded_h = camera.width, camera.height
    rotated = camera.rotation is not None
    if rotated:  # content is authored upright (portrait) and stored sideways
        coded_w, coded_h = camera.height, camera.width
    label = camera.id + (f" {clip.file}" if len(camera.clips) > 1 else "")
    chain = _label_filters(label, clip.start, coded_w, coded_h, camera.drift, font)
    if rotated:
        chain += ",transpose=2"  # portrait -> stored landscape (display rotation puts it back)
    if camera.vfr:
        chain += f",select='eq(n,0)+eq(n,{n_frames - 1})+gte(mod(floor(n*n/7),5),1)'"
    source_limit = f":duration={float(Fraction(length, SR)):.6f}" if camera.vfr else ""
    out = path if not rotated else work / f"{path.stem}.unrotated.mp4"
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc2=size={coded_w}x{coded_h}:rate={camera.fps}{source_limit}",
    ]  # fmt: skip
    wav = None
    if audio is not None:
        wav = work / f"{path.stem}.wav"
        _write_wav(wav, audio)
        cmd += ["-i", str(wav)]
    cmd += ["-vf", chain]
    if not camera.vfr:  # a VFR clip drops frames, so it is limited at the source instead
        cmd += ["-frames:v", str(n_frames)]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "44", "-pix_fmt", "yuv420p"]
    if camera.vfr:
        cmd += ["-fps_mode", "vfr"]
    if wav is not None:
        cmd += ["-c:a", "aac", "-b:a", "32k"]
    else:
        cmd += ["-an"]
    if camera.timescale:
        cmd += ["-video_track_timescale", str(camera.timescale)]
    if clip.timecode:
        cmd += ["-timecode", clip.timecode]
    cmd += ["-metadata", f"creation_time={creation_time}"]
    cmd += ["-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact", str(out)]
    _run(cmd)
    if rotated:
        _run([
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-display_rotation", str(camera.rotation), "-i", str(out),
            "-c", "copy", "-map_metadata", "0", str(path),
        ])  # fmt: skip
        out.unlink()
    if wav is not None:
        wav.unlink()


# --------------------------------------------------------------------------------------------
# Derived expectations
# --------------------------------------------------------------------------------------------


def _master_end(camera: CameraSpec, clip: ClipSpec) -> Fraction:
    assert clip.length is not None
    return (
        Fraction(clip.start + clip.length, SR)
        if camera.drift is None
        else (Fraction(clip.start, SR) + Fraction(clip.length, SR) * camera.drift)
    )


def _fps_value(camera: CameraSpec) -> float:
    return float(Fraction(camera.fps))


def derive_expected(spec: ScenarioSpec) -> dict:
    n = len(spec.speakers)
    manual = spec.manual_offset_camera
    excluded = [
        c.id
        for c in spec.cameras
        if c.audio is None and spec.timecode_mode == "none" and c.id != manual
    ]
    usable = [c for c in spec.cameras if c.id not in excluded]

    mic_speakers = {ch.speaker for a in spec.audio_files for ch in a.channels if ch.kind == "mic"}
    if not mic_speakers:
        audio_mode = "MIX"
    elif len(mic_speakers) >= n:
        audio_mode = "PER_MIC"
    else:
        audio_mode = "HYBRID"

    wides = [c for c in usable if c.role in ("wide", "two-shot")]
    singles = [c for c in usable if c.role == "single"]
    if n == 1:
        video_mode = "SINGLE"
    elif wides and not singles:
        video_mode = "WIDE_ONLY"
    elif not wides and {s for c in singles for s in c.shows} >= set(spec.speakers):
        video_mode = "DEDICATED"
    else:
        video_mode = "PARTIAL"

    if video_mode == "SINGLE":
        label = "D"
    elif audio_mode == "PER_MIC":
        label = "A"
    elif video_mode == "WIDE_ONLY":
        label = "C"
    else:
        label = "B"

    # HYBRID: microphones miss whoever has none, so a sound that hears the whole room goes first.
    room_recorder = any(all(ch.kind != "mic" for ch in a.channels) for a in spec.audio_files)
    if mic_speakers and audio_mode != "HYBRID":
        reference_kind = "mic"
    elif room_recorder:
        reference_kind = "recorder"
    else:
        reference_kind = "camera"

    # coverage gaps (master time): holes between clips of one camera, or a camera that stops
    # more than GAP_MIN before the last-ending camera. A late start is NOT a gap.
    gaps = []
    last_end = max((_master_end(c, c.clips[-1]) for c in usable), default=Fraction(0))
    for c in usable:
        for a, b in zip(c.clips, c.clips[1:], strict=False):
            a_end, b_start = _master_end(c, a), Fraction(b.start, SR)
            if b_start - a_end > GAP_MIN:
                gaps.append(
                    {"source": c.id, "start": format_time(a_end), "end": format_time(b_start)}
                )
        end = _master_end(c, c.clips[-1])
        if last_end - end > GAP_MIN:
            gaps.append({"source": c.id, "start": format_time(end), "end": format_time(last_end)})

    drift_frames: dict[str, float] = {}
    for c in usable:
        if c.drift is None:
            drift_frames[c.id] = 0
        else:
            clip = c.clips[0]
            assert clip.length is not None
            seconds = Fraction(clip.length, SR) * (c.drift - 1)
            drift_frames[c.id] = float(seconds * Fraction(c.fps))

    warnings: list[str] = []
    if excluded:
        warnings.append("CAMERA_EXCLUDED")
    if gaps:
        warnings.append("COVERAGE_GAP")
    if any(c.vfr for c in usable):
        warnings.append("VFR_COPY")
    if any(c.drift is not None for c in usable):
        warnings.append("DRIFT")
    rates = [_fps_value(c) for c in usable]
    if rates and max(rates) / min(rates) > 1.1:
        warnings.append("FPS_MISMATCH")
    if video_mode == "WIDE_ONLY":
        warnings.append("LOW_RES_WIDE_CROP")
    if audio_mode == "MIX" and n > 4:
        warnings.append("TOO_MANY_SPEAKERS")
    if spec.timecode_mode == "wrong":
        warnings.append("TIMECODE_MISMATCH")

    if spec.timecode_mode == "ok":
        sync_method = "timecode"
    elif manual:
        sync_method = "manual"
    else:
        sync_method = "audio"

    expected = {
        "audio_mode": audio_mode,
        "video_mode": video_mode,
        "label": label,
        "reference_kind": reference_kind,
        "warnings": sorted(warnings),
        "drift_frames": drift_frames,
        "excluded": excluded,
        "coverage_gaps": gaps,
        "sync_method": sync_method,
    }
    if excluded:
        expected["video_mode_before_exclusion"] = "PARTIAL"
    if spec.needs_answers:
        expected["questions"] = ["stereo_channel_mapping"]
    return expected


# --------------------------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------------------------


def _fraction_str(value: Fraction) -> str:
    return format_time(value)


def _episode_toml(spec: ScenarioSpec, manual_seconds: Fraction | None) -> str:
    lines = [f'title = "Fixture {spec.name}"']
    if spec.reference_audio:
        lines.append(f'reference_audio = "{spec.reference_audio}"')
    lines.append("")
    mic_of: dict[str, str] = {}
    if not spec.needs_answers:
        for audio in spec.audio_files:
            for index, ch in enumerate(audio.channels):
                if ch.kind == "mic" and ch.speaker:
                    many = len(audio.channels) > 1
                    mic_of[ch.speaker] = f"{audio.file}#{index + 1}" if many else audio.file
    cam_of = {s: c.id for c in spec.cameras if c.role == "single" for s in c.shows}
    for speaker in spec.speakers:
        lines += ["[[speakers]]", f'id = "{speaker}"', f'name = "{speaker.capitalize()}"']
        if speaker in mic_of:
            lines.append(f'mic = "{mic_of[speaker]}"')
        if speaker in cam_of:
            lines.append(f'camera = "{cam_of[speaker]}"')
        lines.append("")
    for camera in spec.cameras:
        files = ", ".join(f'"{c.file}"' for c in camera.clips)
        lines += [f"[sources.{camera.id}]", f"files = [{files}]", f'role = "{camera.role}"']
        if spec.manual_offset_camera == camera.id and manual_seconds is not None:
            lines.append(f"offset_seconds = {float(manual_seconds)!r}")
        lines.append("")
    for audio in spec.audio_files:
        lines += [f"[sources.{audio.id}]", f'files = ["{audio.file}"]', ""]
    return "\n".join(lines)


def _skews(spec: ScenarioSpec) -> dict[str, int]:
    """Per-camera clock error (whole seconds): creation_time must not be usable across cameras."""
    rng = np.random.default_rng([spec.seed, 3])
    return {c.id: int(rng.integers(-120, 121)) for c in spec.cameras}


def _device_resample(chunk: np.ndarray, drift: Fraction, length: int) -> np.ndarray:
    """Time-compress by 1/drift: a device whose clock is fast by `drift`."""
    out = signal.resample_poly(chunk, drift.denominator, drift.numerator, axis=-1)
    return out[..., :length]


def generate(spec: ScenarioSpec, root: Path) -> None:
    episode = root / "episode"
    work = root / "_work"
    episode.mkdir(parents=True)
    work.mkdir()
    font = find_font()
    turns = make_schedule(spec)
    dry = dry_signals(spec, turns)
    skews = _skews(spec)

    clips_truth: dict[str, dict] = {}
    sources_truth: dict[str, dict] = {}
    tracks: dict[str, str] = {}
    device_index = 0
    manual_seconds: Fraction | None = None
    ref_start = Fraction(spec.cameras[0].clips[0].start, SR)

    for camera in spec.cameras:
        signal_full = None
        if camera.audio is not None:
            if camera.dual_mono:
                one = render_device(spec, dry, camera.audio[:1], device_index)
                signal_full = np.concatenate([one, one])
            else:
                signal_full = render_device(spec, dry, camera.audio, device_index)
        device_index += 1
        fps = Fraction(camera.fps)
        coded = (camera.width, camera.height)
        eff = coded[::-1] if camera.rotation in (90, -90) else coded
        for clip in camera.clips:
            assert clip.length is not None
            if spec.timecode_mode == "ok" and camera.timecode_start:
                clip.timecode = _timecode(clip.start, int(fps), TC_BASE_SECONDS)
            elif spec.timecode_mode == "wrong":
                clip.timecode = "00:00:00:00" if camera is spec.cameras[0] else "00:00:00:21"
            audio = None
            if signal_full is not None:
                if camera.drift is not None:
                    need = int(clip.length * camera.drift) + 4000
                    chunk = signal_full[:, clip.start : clip.start + need]
                    chunk = _device_resample(chunk, camera.drift, clip.length)
                else:
                    chunk = signal_full[:, clip.start : clip.start + clip.length]
                audio = _to_int16(chunk.T)
            creation = _wall_creation_time(skews[camera.id], clip.start)
            encode_clip(episode / clip.file, camera, clip, audio, work, creation, font)
            clips_truth[clip.file] = {
                "source": camera.id,
                "offset": format_time(Fraction(clip.start, SR)),
                "duration": format_time(Fraction(clip.length, SR)),
                "has_audio": camera.audio is not None,
                "audio_channels": 0
                if camera.audio is None
                else (2 if camera.dual_mono else len(camera.audio)),
                "vfr": camera.vfr,
                "fps": camera.fps,
                "timecode": clip.timecode,
                "creation_time": creation,
                "width": eff[0],
                "height": eff[1],
                "coded_width": coded[0],
                "coded_height": coded[1],
                "rotation": camera.rotation,
                "container": "mp4",
            }
        sources_truth[camera.id] = {
            "kind": "camera",
            "clips": [c.file for c in camera.clips],
            "role": camera.role,
            "shows": camera.shows,
        }
        if camera.audio is not None and len(camera.audio) == 2 and not camera.dual_mono:
            pass  # the channel map is reported through `stereo_channel_map`
        if spec.manual_offset_camera == camera.id:
            manual_seconds = Fraction(camera.clips[0].start, SR) - ref_start

    for audio_spec in spec.audio_files:
        full = render_device(spec, dry, audio_spec.channels, device_index)
        device_index += 1
        assert audio_spec.length is not None
        chunk = full[:, audio_spec.start : audio_spec.start + audio_spec.length]
        data = _to_int16(chunk.T if len(audio_spec.channels) > 1 else chunk[0])
        _write_wav(episode / audio_spec.file, data)
        clips_truth[audio_spec.file] = {
            "source": audio_spec.id,
            "offset": format_time(Fraction(audio_spec.start, SR)),
            "duration": format_time(Fraction(audio_spec.length, SR)),
            "has_audio": True,
            "audio_channels": len(audio_spec.channels),
            "vfr": False,
            "fps": None,
            "timecode": None,
            "creation_time": None,
            "container": "wav",
        }
        sources_truth[audio_spec.id] = {
            "kind": audio_spec.kind,
            "clips": [audio_spec.file],
            "role": None,
            "shows": [],
        }
        for index, ch in enumerate(audio_spec.channels):
            if ch.kind == "mic" and ch.speaker:
                key = (
                    audio_spec.file
                    if len(audio_spec.channels) == 1
                    else f"{audio_spec.file}#{index + 1}"
                )
                tracks[key] = ch.speaker

    (episode / "episode.toml").write_text(_episode_toml(spec, manual_seconds), encoding="utf-8")

    expected = derive_expected(spec)
    truth = {
        "scenario": spec.name,
        "fixtures_version": FIXTURES_VERSION,
        "seed": spec.seed,
        "sample_rate": SR,
        "speakers": spec.speakers,
        "schedule": [
            {
                "speaker": who,
                "start": format_time(Fraction(a, 10)),
                "end": format_time(Fraction(b, 10)),
            }
            for who, a, b in turns
        ],
        "master_duration": format_time(Fraction(spec.duration, SR)),
        "clips": clips_truth,
        "sources": sources_truth,
        "tracks": tracks,
        "stereo_channel_map": spec.stereo_channel_map,
        "manual_offsets": (
            {spec.manual_offset_camera: float(manual_seconds)}
            if spec.manual_offset_camera and manual_seconds is not None
            else {}
        ),
        "expected": expected,
        "needs_answers": spec.needs_answers,
        "note": spec.note,
    }
    (root / "ground_truth.json").write_text(json.dumps(truth, indent=2) + "\n", encoding="utf-8")


def is_complete(path: Path) -> bool:
    version = path / VERSION_FILE
    return (
        version.is_file()
        and version.read_text().strip() == str(FIXTURES_VERSION)
        and (path / "ground_truth.json").is_file()
        and (path / "episode").is_dir()
    )


def build(name: str, force: bool = False) -> Path:
    """Generate (once) and return generated/<name>/. Regenerates if the version changed."""
    if name not in SCENARIOS:
        raise KeyError(f"unknown scenario {name!r}")
    find_ffmpeg()
    target = GENERATED / name
    if not force and is_complete(target):
        return target
    GENERATED.mkdir(parents=True, exist_ok=True)
    tmp = GENERATED / f".{name}.tmp{os.getpid()}"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    try:
        generate(SCENARIOS[name], tmp)
        shutil.rmtree(tmp / "_work", ignore_errors=True)
        (tmp / VERSION_FILE).write_text(str(FIXTURES_VERSION))
        if target.exists():
            shutil.rmtree(target)
        tmp.rename(target)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return target


def _dir_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def _build_timed(args: tuple[str, bool]) -> tuple[str, float]:
    name, force = args
    start = time.perf_counter()
    build(name, force)
    return name, time.perf_counter() - start


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("names", nargs="*", help="scenario names")
    parser.add_argument("--all", action="store_true", help="every scenario")
    parser.add_argument("--force", action="store_true", help="regenerate even if cached")
    parser.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1))
    args = parser.parse_args(argv)
    names = list(SCENARIOS) if args.all or not args.names else args.names
    start = time.perf_counter()
    if args.jobs > 1 and len(names) > 1:
        with ProcessPoolExecutor(args.jobs) as pool:
            results = list(pool.map(_build_timed, [(n, args.force) for n in names]))
    else:
        results = [_build_timed((n, args.force)) for n in names]
    total = 0
    for name, took in results:
        size = _dir_size(GENERATED / name)
        total += size
        print(f"{name:28s} {size / 1e6:6.2f} MB  {took:5.1f} s")
    print(f"{len(names)} scenarios, {total / 1e6:.1f} MB, {time.perf_counter() - start:.1f} s wall")
    return 0


if __name__ == "__main__":
    sys.exit(main())
