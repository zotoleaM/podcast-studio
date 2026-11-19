"""media.py on tiny files made here. The full setup matrix is tested through setup and ingest."""

import subprocess
import wave
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
from conftest import ffmpeg_build_problem

from studio import media
from studio.media import MediaError, MediaToolError
from studio.timeutil import parse_time


def ffmpeg(*arguments: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *arguments], check=True)


def fake_tool(folder: Path, name: str, script: str) -> None:
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
    path.chmod(0o755)


FILTERS_HEADER = "Filters:\n  T.. = Timeline support\n ------\n"


def fake_ffmpeg_build(folder: Path, filters: str) -> None:
    fake_tool(folder, "ffprobe", "exit 0")
    fake_tool(folder, "ffmpeg", f"/bin/cat <<'END'\n{FILTERS_HEADER}{filters}\nEND")


def test_a_full_ffmpeg_build_is_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_ffmpeg_build(
        tmp_path,
        " .. ass               V->V       Render ASS subtitles.\n"
        " T. drawtext          V->V       Draw text.",
    )
    monkeypatch.setenv("PATH", str(tmp_path))
    assert ffmpeg_build_problem() is None


def test_a_build_without_the_filters_names_them_and_the_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The words appear in another filter's description: only the name column counts.
    fake_ffmpeg_build(tmp_path, " .. scale             V->V       Not drawtext, not ass.")
    monkeypatch.setenv("PATH", str(tmp_path))
    problem = ffmpeg_build_problem()
    assert problem is not None
    assert "drawtext or ass filter" in problem
    assert "brew link --force --overwrite ffmpeg-full" in problem


def test_a_build_missing_one_filter_names_only_that_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_ffmpeg_build(tmp_path, " T. drawtext          V->V       Draw text.")
    monkeypatch.setenv("PATH", str(tmp_path))
    problem = ffmpeg_build_problem()
    assert problem is not None
    assert "has no ass filter" in problem


def test_a_missing_ffprobe_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_tool(tmp_path, "ffmpeg", "exit 0")
    monkeypatch.setenv("PATH", str(tmp_path))
    problem = ffmpeg_build_problem()
    assert problem is not None
    assert problem.startswith("ffprobe not found")


def test_an_ffmpeg_that_wont_start_shows_its_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_tool(tmp_path, "ffprobe", "exit 0")
    fake_tool(tmp_path, "ffmpeg", "echo 'Library not loaded: libass' >&2\nexit 134")
    monkeypatch.setenv("PATH", str(tmp_path))
    problem = ffmpeg_build_problem()
    assert problem is not None
    assert "Library not loaded: libass" in problem


def test_a_missing_tool_is_a_tool_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(MediaToolError, match="Nu găsesc"):
        media.probe(tmp_path / "cam.mp4", tmp_path)


def test_a_tool_that_cannot_start_shows_the_first_line_of_its_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A loader names the missing library first; the rest of its message only lists paths."""
    fake_tool(
        tmp_path / "bin",
        "ffprobe",
        "echo 'dyld: Library not loaded: libx265.215.dylib' >&2\n"
        "echo 'tried: nowhere (no such file)' >&2\n"
        "kill -ABRT $$",
    )
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    with pytest.raises(MediaToolError) as error:
        media.probe(tmp_path / "cam.mp4", tmp_path)
    assert str(error.value) == "ffprobe nu pornește: dyld: Library not loaded: libx265.215.dylib"


def test_a_tool_that_fails_only_on_this_file_blames_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "cam.mp4"
    fake_tool(
        tmp_path / "bin",
        "ffprobe",
        'if [ "$1" = "-version" ]; then exit 0; fi\n'
        f"echo '{path}: Invalid data found' >&2\n"
        "exit 1",
    )
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    with pytest.raises(MediaError) as error:
        media.probe(path, tmp_path)
    assert not isinstance(error.value, MediaToolError)
    assert str(error.value) == "ffprobe a eșuat pe cam.mp4: Invalid data found"


def test_a_broken_ffmpeg_is_a_tool_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_tool(tmp_path / "bin", "ffmpeg", "echo 'cannot load' >&2\nexit 127")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    with pytest.raises(MediaToolError, match="ffmpeg nu pornește: cannot load"):
        media.decode_channel(tmp_path / "a.wav", 1, 8000)


@pytest.mark.media
def test_decode_channel_picks_one_channel(tmp_path: Path) -> None:
    path = tmp_path / "two.wav"
    rate = 8000
    left = (np.sin(np.arange(rate) * 0.1) * 0.5 * 32767).astype("<i2")
    right = np.zeros(rate, dtype="<i2")
    with wave.open(str(path), "wb") as file:
        file.setnchannels(2)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(np.column_stack((left, right)).tobytes())
    assert np.abs(media.decode_channel(path, 1, rate)).max() > 0.4
    assert np.abs(media.decode_channel(path, 2, rate)).max() == 0


def test_wav_duration_is_exact(tmp_path: Path) -> None:
    path = tmp_path / "a.wav"
    media.write_wav(path, np.zeros(16001, dtype=np.float32), 16000)
    assert media.wav_duration(path) == Fraction(16001, 16000)


@pytest.fixture
def camera(tmp_path: Path) -> Path:
    path = tmp_path / "cam.mp4"
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30000/1001:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=2:sample_rate=16000",
        "-metadata", "creation_time=2026-01-02T03:04:05Z", "-timecode", "01:00:00:00",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(path),
    )  # fmt: skip
    return path


@pytest.mark.media
def test_probe_reads_a_camera_file(camera: Path) -> None:
    info = media.probe(camera, camera.parent)
    assert info is not None
    assert info.path == "cam.mp4"
    assert info.kind == "video"
    assert info.fps == "30000/1001"
    assert (info.width, info.height) == (320, 180)
    assert info.has_audio is True
    assert info.channels == 1
    assert info.vfr is False
    assert info.timecode == "01:00:00:00"
    assert info.creation_time is not None and info.creation_time.startswith("2026-01-02T03:04:05")
    assert abs(parse_time(info.duration) - 2) < Fraction(1, 10)


@pytest.mark.media
def test_probe_reads_a_wav(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "mic.wav"
    path.parent.mkdir()
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=300:duration=1:sample_rate=16000", str(path))
    info = media.probe(path, tmp_path)
    assert info is not None
    assert info.path == "sub/mic.wav"
    assert info.kind == "audio"
    assert info.channels == 1
    assert info.sample_rate == 16000
    assert parse_time(info.duration) == 1


@pytest.mark.media
def test_probe_swaps_width_and_height_on_a_rotated_clip(tmp_path: Path) -> None:
    source = tmp_path / "flat.mp4"
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=1",
        "-c:v", "libx264", "-preset", "ultrafast", str(source),
    )  # fmt: skip
    rotated = tmp_path / "phone.mp4"
    ffmpeg("-display_rotation", "90", "-i", str(source), "-c", "copy", str(rotated))
    info = media.probe(rotated, tmp_path)
    assert info is not None
    assert info.rotation in (90, 270)
    assert (info.width, info.height) == (180, 320)


@pytest.mark.media
def test_probe_fails_clearly_on_a_broken_file(tmp_path: Path) -> None:
    path = tmp_path / "broken.mp4"
    path.write_bytes(b"this is not a video")
    with pytest.raises(MediaError, match="broken.mp4"):
        media.probe(path, tmp_path)


@pytest.mark.media
def test_decode_audio_returns_mono_at_the_requested_rate(camera: Path) -> None:
    samples = media.decode_audio(camera, 8000)
    assert samples.dtype == np.float32
    assert samples.ndim == 1
    assert abs(len(samples) - 2 * 8000) < 2000
    assert float(np.abs(samples).max()) > 0.01


@pytest.mark.media
@pytest.mark.parametrize("seconds", ["1.5", "28.5"])
def test_decoded_aac_stops_where_the_stream_says_it_ends(tmp_path: Path, seconds: str) -> None:
    """The last AAC frame is padded to 1024 samples. Some decoders return the padding too
    (FFmpeg 8.0.1 on Ubuntu does): it isn't sound, so it must not lengthen the timeline."""
    path = tmp_path / "clip.mp4"
    ffmpeg(
        "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=16000:duration={seconds}",
        "-c:a", "aac", "-b:a", "32k", str(path),
    )  # fmt: skip
    expected = round(float(seconds) * 8000)
    assert len(media.decode_audio(path, 8000)) == expected
    assert len(media.decode_channel(path, 1, 8000)) == expected


@pytest.mark.media
def test_decoding_never_pads_a_short_stream(tmp_path: Path) -> None:
    path = tmp_path / "short.wav"
    media.write_wav(path, np.zeros(1000, dtype=np.float32), 16000)
    assert len(media.decode_audio(path, 16000)) == 1000


@pytest.mark.media
def test_decode_audio_of_a_file_without_audio_is_empty(tmp_path: Path) -> None:
    path = tmp_path / "mute.mp4"
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=1",
        "-c:v", "libx264", "-preset", "ultrafast", str(path),
    )  # fmt: skip
    assert len(media.decode_audio(path, 8000)) == 0


@pytest.mark.media
def test_write_wav_round_trips(tmp_path: Path) -> None:
    samples = np.sin(np.linspace(0, 100, 16000, dtype=np.float32)) * 0.5
    path = tmp_path / "audio.wav"
    media.write_wav(path, samples, 16000)
    decoded = media.decode_audio(path, 16000)
    assert len(decoded) == 16000
    assert np.max(np.abs(decoded - samples)) < 1e-3
    assert not (tmp_path / "audio.wav.tmp").exists()


@pytest.mark.parametrize(
    ("r_rate", "avg_rate", "expected"),
    [
        (Fraction(30), Fraction(30), Fraction(30)),
        (Fraction(30000, 1001), Fraction(30000, 1001), Fraction(30000, 1001)),
        # a regular file whose average is a little off because of the container
        (Fraction(30000, 1001), Fraction(2997, 100), Fraction(30000, 1001)),
        # a phone: r_frame_rate is the timebase, the average is what it really is
        (Fraction(90000), Fraction(29972, 1000), Fraction(30000, 1001)),
        # variable: frames are missing, so the average is too low to be the real rate
        (Fraction(30), Fraction(579, 26), Fraction(30)),
        (Fraction(25), None, Fraction(25)),
        (None, None, None),
    ],
)
def test_nominal_fps(
    r_rate: Fraction | None, avg_rate: Fraction | None, expected: Fraction | None
) -> None:
    assert media.nominal_fps(r_rate, avg_rate) == expected


def test_timestamps_steady_are_not_irregular() -> None:
    assert not media.timestamps_are_irregular(list(range(0, 3000, 100)))


def test_timestamps_rounding_jitter_is_not_irregular() -> None:
    assert not media.timestamps_are_irregular([round(i * 33.367) for i in range(300)])


def test_timestamps_a_few_dropped_frames_are_not_irregular() -> None:
    steady = [i for i in range(0, 30000, 100) if i not in (5000, 15000)]
    assert not media.timestamps_are_irregular(steady)


def test_timestamps_from_two_overlapping_samples_are_not_irregular() -> None:
    first = list(range(0, 1000, 10))
    second = list(range(800, 1800, 10))
    assert not media.timestamps_are_irregular(first + second)


def test_timestamps_truly_variable_are_irregular() -> None:
    rng = np.random.default_rng(1)
    timestamps = np.cumsum(rng.choice([33, 50, 66], size=300)).tolist()
    assert media.timestamps_are_irregular(timestamps)


def test_timestamps_in_decoding_order_are_sorted_first() -> None:
    assert not media.timestamps_are_irregular([0, 300, 100, 200, 600, 400, 500, 900, 700, 800])


def test_channels_dual_mono_are_not_independent() -> None:
    signal = np.random.default_rng(1).standard_normal(8000).astype(np.float32)
    assert not media.channels_are_independent(signal, signal * 0.8)


def test_channels_with_a_silent_side_are_not_independent() -> None:
    signal = np.random.default_rng(1).standard_normal(8000).astype(np.float32)
    assert not media.channels_are_independent(signal, np.zeros(8000, dtype=np.float32))


def test_channels_with_different_speakers_are_independent() -> None:
    rng = np.random.default_rng(1)
    host, guest = rng.standard_normal(8000), rng.standard_normal(8000)
    assert media.channels_are_independent(host + 0.1 * guest, guest + 0.1 * host)


@pytest.mark.media
def test_make_cfr_copy_gives_regular_frames(tmp_path: Path) -> None:
    source = tmp_path / "phone.mp4"
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=3",
        "-vf", "select='not(eq(mod(n,5),3))+lt(n,10)'", "-fps_mode", "vfr",
        "-c:v", "libx264", "-preset", "ultrafast", str(source),
    )  # fmt: skip
    progress: list[float] = []
    destination = tmp_path / "media" / "phone.mp4"
    media.make_cfr_copy(source, destination, Fraction(30), 3.0, progress.append)
    info = media.probe(destination, tmp_path)
    assert info is not None
    assert info.vfr is False
    assert info.fps == "30/1"
    assert progress
    assert all(0 <= value <= 1 for value in progress)


def test_make_cfr_copy_leaves_nothing_behind_on_failure(tmp_path: Path) -> None:
    source = tmp_path / "broken.mp4"
    source.write_bytes(b"nope")
    destination = tmp_path / "media" / "broken.mp4"
    with pytest.raises(MediaError):
        media.make_cfr_copy(source, destination, Fraction(30), 1.0)
    assert list(destination.parent.iterdir()) == []
