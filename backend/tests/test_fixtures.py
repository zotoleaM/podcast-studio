"""The synthetic setup matrix: check that ground_truth.json is true of the files on disk.

Uses the cache in tests/fixtures/generated/ (generated on first use, a few seconds per scenario).
"""

import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
from conftest import FIXTURES_DIR, Scenario
from scipy import signal

from studio.config import EpisodeConfig, load_episode
from studio.timeutil import parse_time

SR = 16_000
ALLOWED_WARNINGS = {
    "NO_MEDIA",
    "CAMERA_EXCLUDED",
    "COVERAGE_GAP",
    "VFR_COPY",
    "DRIFT",
    "FPS_MISMATCH",
    "LOW_RES_WIDE_CROP",
    "TOO_MANY_SPEAKERS",
    "TIMECODE_MISMATCH",
}
MEDIA_SUFFIXES = {".mp4", ".wav"}

sys.path.insert(0, str(FIXTURES_DIR))
import make_fixtures

ALL = sorted(make_fixtures.SCENARIOS)


def probe(path: Path) -> dict:
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out)


def video_timestamps(path: Path) -> list[float]:
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "packet=pts_time",
            "-of",
            "csv=p=0",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return sorted(float(x) for x in out.split())


def decode_mono(path: Path, channel: int = 0) -> np.ndarray:
    out = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-af",
            f"pan=mono|c0=c{channel}",
            "-ar",
            str(SR),
            "-f",
            "f32le",
            "-",
        ],
        check=True,
        capture_output=True,
    ).stdout
    return np.frombuffer(out, dtype="<f4").astype(np.float64)


def lag_samples(a: np.ndarray, b: np.ndarray) -> int:
    """k such that a[n + k] ~ b[n]: (start of b) - (start of a) when both are slices of one scene."""
    corr = signal.correlate(a, b, mode="full", method="fft")
    return int(np.argmax(corr)) - (len(b) - 1)


def seconds(text: str) -> Fraction:
    return parse_time(text)


# --------------------------------------------------------------------------------------------


def test_every_contract_scenario_exists() -> None:
    expected = {
        "cam1_mix_spk1", "cam1_mix_spk2", "cam2_mix_spk2", "cam3_mix_spk3",
        "cam2_dedicated_mix_spk2", "cam2_recorder_spk2", "cam1_recorder_spk3",
        "cam2_mics_spk2", "cam1_mics_spk2", "cam3_mics_spk3", "cam2_multichannel_spk2",
        "cam1_multichannel_spk3", "cam2_hybrid_spk3", "cam1_mic_spk1", "split_files",
        "split_gap", "split_hidden_gap", "camera_stops_early", "camera_no_audio",
        "camera_no_audio_manual",
        "vfr_clip", "cfr_rounded_rates", "big_offset", "drift", "timecode_ok",
        "timecode_wrong", "fps_mismatch", "stereo_dual_mono", "stereo_two_mics",
        "lowres_wide", "five_speakers", "rotated_phone", "reference_choice",
    }  # fmt: skip
    assert expected == set(ALL)


@pytest.mark.parametrize("name", ALL)
def test_truth_matches_files(name: str, make_scenario) -> None:
    sc: Scenario = make_scenario(name)
    truth, episode = sc.truth, sc.episode

    # layout: only media + episode.toml in the episode folder, truth outside it
    names = {p.name for p in episode.iterdir()}
    assert "ground_truth.json" not in names
    assert "episode.toml" in names
    assert {p.suffix.lower() for p in episode.iterdir()} <= MEDIA_SUFFIXES | {".toml"}
    assert set(truth["clips"]) == names - {"episode.toml"}

    # expected block
    exp = truth["expected"]
    assert set(exp["warnings"]) <= ALLOWED_WARNINGS
    assert exp["label"] in "ABCD"
    assert set(exp["drift_frames"]) <= set(truth["sources"])

    # schedule: sorted, inside the master timeline, known speakers, an overlap if >= 2 speakers
    master = seconds(truth["master_duration"])
    turns = [(t["speaker"], seconds(t["start"]), seconds(t["end"])) for t in truth["schedule"]]
    assert turns and {s for s, _, _ in turns} == set(truth["speakers"]) or name == "lowres_wide"
    assert all(0 <= a < b <= master for _, a, b in turns)
    if len(truth["speakers"]) > 1:
        assert any(turns[i][2] > turns[i + 1][1] for i in range(len(turns) - 1)), (
            "no overlap in the schedule"
        )

    # every source's clips are accounted for, speakers' tracks point at real files
    for source in truth["sources"].values():
        assert all(c in truth["clips"] for c in source["clips"])
    for track, speaker in truth["tracks"].items():
        assert track.split("#")[0] in truth["clips"] and speaker in truth["speakers"]

    for rel, clip in truth["clips"].items():
        info = probe(episode / rel)
        offset, duration = seconds(clip["offset"]), seconds(clip["duration"])
        assert offset * SR == int(offset * SR), "offsets are exact in samples"
        assert 0 <= offset and offset + duration <= master * Fraction(542, 540) + 1
        audio = [s for s in info["streams"] if s["codec_type"] == "audio"]
        video = [s for s in info["streams"] if s["codec_type"] == "video"]
        assert bool(audio) == clip["has_audio"]
        if audio:
            assert audio[0]["channels"] == clip["audio_channels"]
            assert int(audio[0]["sample_rate"]) == SR
        if clip["container"] == "wav":
            assert not video
            assert float(info["format"]["duration"]) == pytest.approx(float(duration), abs=1e-4)
            continue
        assert len(video) == 1
        v = video[0]
        assert float(info["format"]["duration"]) == pytest.approx(float(duration), abs=0.1)
        assert Fraction(v["r_frame_rate"]) == Fraction(clip["fps"])
        assert (v["width"], v["height"]) == (clip["coded_width"], clip["coded_height"])
        rotation = None
        for side in v.get("side_data_list", []):
            if "rotation" in side:
                rotation = int(side["rotation"])
        assert rotation == clip["rotation"]
        if rotation in (90, -90):  # effective size swaps
            assert (clip["width"], clip["height"]) == (v["height"], v["width"])
        tc = v.get("tags", {}).get("timecode")
        assert tc == clip["timecode"]
        assert v["tags"]["creation_time"] == clip["creation_time"]

        # VFR / CFR claims, from per-packet timestamps
        ts = video_timestamps(episode / rel)
        steps = np.diff(ts)
        nominal = 1 / float(Fraction(clip["fps"]))
        if clip["vfr"]:
            assert Fraction(v["avg_frame_rate"]) < Fraction(v["r_frame_rate"]) * Fraction(9, 10)
            assert steps.max() > 2.5 * nominal and len(set(np.round(steps, 3))) >= 3
        else:
            assert np.abs(steps - nominal).max() < 0.0016, "CFR clip with irregular timestamps"
            assert abs(len(ts) - float(duration) / nominal) <= 1.5
        # video and audio start together
        assert float(v["start_time"]) == pytest.approx(0, abs=0.02)
        if audio:
            assert float(audio[0]["start_time"]) == pytest.approx(0, abs=0.07)


@pytest.mark.parametrize("name", ALL)
def test_episode_toml_validates(name: str, make_scenario) -> None:
    sc = make_scenario(name)
    config = load_episode(sc.episode)
    assert isinstance(config, EpisodeConfig)
    assert [s.id for s in config.speakers] == sc.truth["speakers"]
    for source_id, source in config.sources.items():
        assert source_id in sc.truth["sources"]
        assert source.files == sc.truth["sources"][source_id]["clips"]
        for rel in source.files:
            assert (sc.episode / rel).is_file()
    # mic mappings agree with the truth tracks
    mapped = {s.mic: s.id for s in config.speakers if s.mic}
    assert mapped == ({} if sc.truth["needs_answers"] else sc.truth["tracks"])
    manual = {i: s.offset_seconds for i, s in config.sources.items() if s.offset_seconds}
    assert manual == sc.truth["manual_offsets"]
    if sc.truth["needs_answers"] is False:
        assert sc.truth["expected"]["video_mode"] in {"SINGLE", "WIDE_ONLY", "PARTIAL", "DEDICATED"}


def test_vfr_and_cfr_flags(make_scenario) -> None:
    vfr = make_scenario("vfr_clip")
    info = probe(vfr.episode / "cam_guest.mp4")["streams"][0]
    assert info["r_frame_rate"] != info["avg_frame_rate"]
    assert vfr.truth["expected"]["warnings"] == ["VFR_COPY"]

    cfr = make_scenario("cfr_rounded_rates")
    info = probe(cfr.episode / "cam_guest.mp4")["streams"][0]
    assert info["r_frame_rate"] == "30000/1001"
    assert info["avg_frame_rate"] != info["r_frame_rate"]  # container rounding
    assert abs(Fraction(info["avg_frame_rate"]) / Fraction(30000, 1001) - 1) < 1e-3
    assert cfr.truth["expected"]["warnings"] == []
    assert not cfr.truth["clips"]["cam_guest.mp4"]["vfr"]


def test_rotated_phone_effective_size(make_scenario) -> None:
    sc = make_scenario("rotated_phone")
    clip = sc.truth["clips"]["cam_guest.mp4"]
    assert (clip["coded_width"], clip["coded_height"]) == (320, 180)
    assert (clip["width"], clip["height"]) == (180, 320)
    assert clip["rotation"] in (90, -90)


def test_scenarios_are_deterministic_in_audio(make_scenario, tmp_path: Path) -> None:
    sc = make_scenario("cam2_mics_spk2")
    spec = make_fixtures.SCENARIOS["cam2_mics_spk2"]
    again = tmp_path / "again"
    make_fixtures.generate(spec, again)
    for wav in ("mic_host.wav", "mic_guest.wav"):
        assert (again / "episode" / wav).read_bytes() == (sc.episode / wav).read_bytes()
    assert json.loads((again / "ground_truth.json").read_text()) == sc.truth


def test_mics_have_minus_20_db_bleed(make_scenario) -> None:
    sc = make_scenario("cam2_mics_spk2")
    host = decode_mono(sc.episode / "mic_host.wav")
    guest = decode_mono(sc.episode / "mic_guest.wav")
    off_host = seconds(sc.truth["clips"]["mic_host.wav"]["offset"])
    off_guest = seconds(sc.truth["clips"]["mic_guest.wav"]["offset"])
    # find a host-only interval of the schedule (no overlap) and compare the two mics there
    turns = [(t["speaker"], seconds(t["start"]), seconds(t["end"])) for t in sc.truth["schedule"]]
    for i, (who, a, b) in enumerate(turns):
        others = [t for j, t in enumerate(turns) if j != i]
        if who == "host" and all(o_b <= a or o_a >= b for _, o_a, o_b in others):
            a, b = a + Fraction(1, 2), b - Fraction(1, 2)
            rms_own = np.sqrt(
                np.mean(host[int((a - off_host) * SR) : int((b - off_host) * SR)] ** 2)
            )
            rms_bleed = np.sqrt(
                np.mean(guest[int((a - off_guest) * SR) : int((b - off_guest) * SR)] ** 2)
            )
            assert 20 * np.log10(rms_bleed / rms_own) == pytest.approx(-20, abs=7)
            return
    pytest.fail("no isolated host turn found")


def test_big_offset_is_right(make_scenario) -> None:
    sc = make_scenario("big_offset")
    wide = decode_mono(sc.episode / "cam_wide.mp4")
    guest = decode_mono(sc.episode / "cam_guest.mp4")
    truth = seconds(sc.truth["clips"]["cam_guest.mp4"]["offset"]) - seconds(
        sc.truth["clips"]["cam_wide.mp4"]["offset"]
    )
    assert truth == Fraction(17, 2)
    measured = lag_samples(wide, guest) / SR
    assert measured == pytest.approx(float(truth), abs=0.002)


def test_mic_offsets_are_right(make_scenario) -> None:
    sc = make_scenario("cam2_mics_spk2")
    clips = sc.truth["clips"]
    wide = decode_mono(sc.episode / "cam_wide.mp4")
    for mic in ("mic_host.wav", "mic_guest.wav"):
        data = decode_mono(sc.episode / mic)
        truth = seconds(clips[mic]["offset"]) - seconds(clips["cam_wide.mp4"]["offset"])
        assert lag_samples(wide, data) / SR == pytest.approx(float(truth), abs=0.002), mic
    # the two mics start at different times, and not on a frame boundary
    assert clips["mic_host.wav"]["offset"] != clips["mic_guest.wav"]["offset"]


def test_multichannel_channels_follow_tracks(make_scenario) -> None:
    sc = make_scenario("cam2_multichannel_spk2")
    wide = decode_mono(sc.episode / "cam_wide.mp4")
    truth = seconds(sc.truth["clips"]["mics.wav"]["offset"]) - seconds(
        sc.truth["clips"]["cam_wide.mp4"]["offset"]
    )
    assert sc.truth["tracks"] == {"mics.wav#1": "host", "mics.wav#2": "guest"}
    for channel in (0, 1):
        data = decode_mono(sc.episode / "mics.wav", channel)
        assert lag_samples(wide, data) / SR == pytest.approx(float(truth), abs=0.002)


def test_drift_is_right(make_scenario) -> None:
    sc = make_scenario("drift")
    clips = sc.truth["clips"]
    wide = decode_mono(sc.episode / "cam_wide.mp4")
    guest = decode_mono(sc.episode / "cam_guest.mp4")
    start = seconds(clips["cam_guest.mp4"]["offset"]) - seconds(clips["cam_wide.mp4"]["offset"])
    duration = seconds(clips["cam_guest.mp4"]["duration"])
    rho = Fraction(541, 540)
    window = 5 * SR
    measured = []
    for t0 in (0, int((duration - 6) * SR)):
        lag = lag_samples(wide, guest[t0 : t0 + window]) - t0  # apparent offset at this window
        measured.append(lag / SR)
        # the drift grows linearly inside a window, so allow half its growth (speech is uneven)
        predicted = float(start + (Fraction(t0, SR) + Fraction(5, 2)) * (rho - 1))
        assert measured[-1] == pytest.approx(predicted, abs=0.006)
    # extrapolated over the whole clip it is the 2 frames promised in the truth
    per_second = (measured[1] - measured[0]) / float(duration - 6)
    frames = per_second * float(duration) * 30
    assert frames == pytest.approx(sc.truth["expected"]["drift_frames"]["cam_guest"], abs=0.4)
    assert sc.truth["expected"]["drift_frames"] == {"cam_wide": 0, "cam_guest": pytest.approx(2.0)}


def test_each_device_hears_differently(make_scenario) -> None:
    sc = make_scenario("cam2_recorder_spk2")
    wide = decode_mono(sc.episode / "cam_wide.mp4")
    rec = decode_mono(sc.episode / "recorder.wav")
    n = min(len(wide), len(rec))
    assert not np.allclose(wide[:n], rec[:n], atol=1e-3)
    truth = seconds(sc.truth["clips"]["recorder.wav"]["offset"]) - seconds(
        sc.truth["clips"]["cam_wide.mp4"]["offset"]
    )
    assert lag_samples(wide, rec) / SR == pytest.approx(float(truth), abs=0.002)


def test_split_and_gap_truth(make_scenario) -> None:
    files = make_scenario("split_files").truth
    first, second = files["clips"]["C0001.MP4"], files["clips"]["C0002.MP4"]
    assert seconds(first["offset"]) + seconds(first["duration"]) == seconds(second["offset"])
    assert files["sources"]["cam_wide"]["clips"] == ["C0001.MP4", "C0002.MP4"]
    assert files["expected"]["warnings"] == []

    gap = make_scenario("split_gap").truth
    first, second = gap["clips"]["C0001.MP4"], gap["clips"]["C0002.MP4"]
    assert seconds(second["offset"]) - seconds(first["offset"]) - seconds(first["duration"]) == 3
    assert "COVERAGE_GAP" in gap["expected"]["warnings"]

    early = make_scenario("camera_stops_early").truth
    assert early["expected"]["coverage_gaps"][0]["source"] == "cam_guest"


def test_no_audio_cases(make_scenario) -> None:
    plain = make_scenario("camera_no_audio").truth
    assert plain["clips"]["cam_guest.mp4"]["has_audio"] is False
    assert plain["clips"]["cam_guest.mp4"]["timecode"] is None
    assert plain["expected"]["excluded"] == ["cam_guest"]
    assert "CAMERA_EXCLUDED" in plain["expected"]["warnings"]

    manual = make_scenario("camera_no_audio_manual")
    assert manual.truth["expected"]["excluded"] == []
    assert "CAMERA_EXCLUDED" not in manual.truth["expected"]["warnings"]
    seconds_in_toml = load_episode(manual.episode).sources["cam_guest"].offset_seconds
    assert seconds_in_toml == 3.5  # guest start (4.5 s) relative to the wide start (1.0 s)


def test_timecode_scenarios(make_scenario) -> None:
    ok = make_scenario("timecode_ok").truth
    wide, guest = ok["clips"]["cam_wide.mp4"], ok["clips"]["cam_guest.mp4"]
    assert (wide["timecode"], guest["timecode"]) == ("10:30:01:15", "10:30:04:00")
    assert ok["expected"]["sync_method"] == "timecode" and ok["expected"]["warnings"] == []

    wrong = make_scenario("timecode_wrong").truth
    assert wrong["expected"]["warnings"] == ["TIMECODE_MISMATCH"]
    assert wrong["expected"]["sync_method"] == "audio"
    assert wrong["clips"]["cam_wide.mp4"]["timecode"] == "00:00:00:00"


def test_stereo_cases(make_scenario) -> None:
    mono = make_scenario("stereo_dual_mono")
    assert mono.truth["clips"]["cam_wide.mp4"]["audio_channels"] == 2
    left, right = (
        decode_mono(mono.episode / "cam_wide.mp4", 0),
        decode_mono(mono.episode / "cam_wide.mp4", 1),
    )
    assert np.corrcoef(left, right)[0, 1] > 0.99
    assert not mono.truth["needs_answers"]

    split = make_scenario("stereo_two_mics")
    assert split.truth["needs_answers"] is True
    assert split.truth["expected"]["audio_mode"] == "MIX"
    left, right = (
        decode_mono(split.episode / "cam_wide.mp4", 0),
        decode_mono(split.episode / "cam_wide.mp4", 1),
    )
    assert abs(np.corrcoef(left, right)[0, 1]) < 0.5  # different speakers on L and R
    assert split.truth["stereo_channel_map"] == {
        "cam_wide.mp4#1": "host",
        "cam_wide.mp4#2": "guest",
    }


def test_expected_classification_of_the_grid(make_scenario) -> None:
    grid = {
        "cam1_mix_spk1": ("MIX", "SINGLE", "D"),
        "cam1_mix_spk2": ("MIX", "WIDE_ONLY", "C"),
        "cam2_mix_spk2": ("MIX", "PARTIAL", "B"),
        "cam3_mix_spk3": ("MIX", "PARTIAL", "B"),
        "cam2_dedicated_mix_spk2": ("MIX", "DEDICATED", "B"),
        "cam2_recorder_spk2": ("MIX", "PARTIAL", "B"),
        "cam1_recorder_spk3": ("MIX", "WIDE_ONLY", "C"),
        "cam2_mics_spk2": ("PER_MIC", "PARTIAL", "A"),
        "cam1_mics_spk2": ("PER_MIC", "WIDE_ONLY", "A"),
        "cam3_mics_spk3": ("PER_MIC", "PARTIAL", "A"),
        "cam2_multichannel_spk2": ("PER_MIC", "PARTIAL", "A"),
        "cam1_multichannel_spk3": ("PER_MIC", "WIDE_ONLY", "A"),
        "cam2_hybrid_spk3": ("HYBRID", "PARTIAL", "B"),
        "cam1_mic_spk1": ("PER_MIC", "SINGLE", "D"),
    }
    for name, (audio_mode, video_mode, label) in grid.items():
        exp = make_scenario(name).truth["expected"]
        assert (exp["audio_mode"], exp["video_mode"], exp["label"]) == (
            audio_mode,
            video_mode,
            label,
        ), name


def test_special_warnings(make_scenario) -> None:
    for name, warnings in {
        "drift": ["DRIFT"],
        "fps_mismatch": ["FPS_MISMATCH"],
        "lowres_wide": ["LOW_RES_WIDE_CROP"],
        "five_speakers": ["TOO_MANY_SPEAKERS"],
        "big_offset": [],
        "rotated_phone": [],
    }.items():
        assert make_scenario(name).truth["expected"]["warnings"] == warnings, name
    low = make_scenario("lowres_wide").truth["clips"]["cam_wide.mp4"]
    assert (low["width"], low["height"]) == (1920, 1080)
    assert float(seconds(low["duration"])) <= 8
    assert len(make_scenario("five_speakers").truth["speakers"]) == 5
