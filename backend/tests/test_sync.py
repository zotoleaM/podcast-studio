"""Sync math on synthetic signals: no files, no FFmpeg (the media matrix is in test_ingest.py)."""

from fractions import Fraction

import numpy as np
import pytest

from studio.pipeline.sync import (
    align_clip,
    coverage_gaps,
    drift_in_frames,
    parse_timecode,
    timecode_offset,
)

RATE = 8000
FRAME_30 = Fraction(1, 30)


def speech(seconds: float, *, seed: int) -> np.ndarray:
    """Non-periodic noise gated by a random syllable-like envelope, with pauses."""
    rng = np.random.default_rng(seed)
    count = int(seconds * RATE)
    noise = np.convolve(rng.standard_normal(count), np.ones(4) / 4, mode="same")
    gates = rng.random(int(seconds * 5) + 2) > 0.35
    envelope = np.repeat(gates, RATE // 5)[:count].astype(float)
    envelope = np.convolve(envelope, np.hanning(200) / 100, mode="same")
    return (noise * envelope[: len(noise)]).astype(np.float32)


def heard_by_device(scene: np.ndarray, *, seed: int, gain: float = 0.6) -> np.ndarray:
    """What another device records: its own gain, filter and noise floor."""
    rng = np.random.default_rng(seed)
    filtered = np.convolve(scene, [0.7, 0.2, 0.1], mode="same") * gain
    return (filtered + rng.standard_normal(len(scene)) * 0.01).astype(np.float32)


def stretched(signal: np.ndarray, ratio: float) -> np.ndarray:
    """The same signal played on a clock running `ratio` times faster (linear interpolation)."""
    positions = np.arange(0, len(signal) - 1, ratio)
    return np.interp(positions, np.arange(len(signal)), signal).astype(np.float32)


@pytest.fixture(scope="module")
def scene() -> np.ndarray:
    return speech(60, seed=1)


@pytest.mark.parametrize("seconds", [0, 2, 8.5, 30])
def test_finds_a_clip_starting_inside_the_reference(scene: np.ndarray, seconds: float) -> None:
    start = int(seconds * RATE)
    clip = heard_by_device(scene[start : start + 25 * RATE], seed=2)
    result = align_clip(clip, scene, RATE)
    assert result is not None
    assert abs(result.offset - Fraction(start, RATE)) < FRAME_30


def test_finds_a_clip_that_started_before_the_reference(scene: np.ndarray) -> None:
    """The reference misses the first 5 s of the clip, so the offset is negative."""
    clip = heard_by_device(scene[: 40 * RATE], seed=2)
    reference = scene[5 * RATE :]
    result = align_clip(clip, reference, RATE)
    assert result is not None
    assert abs(result.offset - Fraction(-5)) < FRAME_30


def test_offset_is_rational_in_samples(scene: np.ndarray) -> None:
    clip = heard_by_device(scene[RATE : 21 * RATE], seed=2)
    result = align_clip(clip, scene, RATE)
    assert result is not None
    assert isinstance(result.offset, Fraction)
    assert (result.offset * RATE).denominator == 1


def test_survives_inverted_polarity(scene: np.ndarray) -> None:
    clip = -heard_by_device(scene[3 * RATE : 28 * RATE], seed=2)
    result = align_clip(clip, scene, RATE)
    assert result is not None
    assert abs(result.offset - 3) < FRAME_30


def test_works_when_the_clip_hears_one_speaker_louder(scene: np.ndarray) -> None:
    """A lavalier: its own speaker loud, the other at -20 dB."""
    other = speech(60, seed=7)
    mix = scene + other
    mic = scene * 0.1 + other
    result = align_clip(heard_by_device(mic[4 * RATE : 34 * RATE], seed=2), mix, RATE)
    assert result is not None
    assert abs(result.offset - 4) < FRAME_30


def test_rejects_audio_from_somewhere_else(scene: np.ndarray) -> None:
    assert align_clip(speech(25, seed=99), scene, RATE) is None


def test_rejects_a_silent_clip(scene: np.ndarray) -> None:
    assert align_clip(np.zeros(20 * RATE, dtype=np.float32), scene, RATE) is None


def test_rejects_an_empty_clip(scene: np.ndarray) -> None:
    assert align_clip(np.zeros(0, dtype=np.float32), scene, RATE) is None


def test_no_drift_is_measured_as_about_zero(scene: np.ndarray) -> None:
    clip = heard_by_device(scene[2 * RATE : 42 * RATE], seed=2)
    result = align_clip(clip, scene, RATE)
    assert result is not None
    assert result.drift_seconds is not None
    assert abs(result.drift_seconds) < Fraction(1, 1000)


def test_measures_artificial_drift(scene: np.ndarray) -> None:
    """A clock 0.2 % fast: the clip runs 80 ms short over 40 s, and the start stays exact."""
    start = 3 * RATE
    clip = stretched(heard_by_device(scene[start : start + 40 * RATE], seed=2), 1.002)
    result = align_clip(clip, scene, RATE)
    assert result is not None
    assert result.drift_seconds is not None
    assert abs(float(result.drift_seconds) - 0.08) < 0.01
    assert abs(result.offset - 3) < FRAME_30


def test_a_short_clip_gives_an_offset_without_drift(scene: np.ndarray) -> None:
    clip = heard_by_device(scene[10 * RATE : 13 * RATE], seed=2)
    result = align_clip(clip, scene, RATE)
    assert result is not None
    assert result.drift_seconds is None
    assert abs(result.offset - 10) < FRAME_30


def test_drift_in_frames() -> None:
    assert drift_in_frames(Fraction(1, 15), Fraction(30)) == pytest.approx(2.0)
    assert drift_in_frames(None, Fraction(30)) is None


@pytest.mark.parametrize(
    ("timecode", "fps", "expected"),
    [
        ("00:00:00:00", Fraction(30), Fraction(0)),
        ("00:00:01:15", Fraction(30), Fraction(3, 2)),
        ("01:00:00:00", Fraction(25), Fraction(3600)),
        # non-drop at 29.97: the label counts 30 per second, real time runs slower
        ("00:00:01:00", Fraction(30000, 1001), Fraction(1001, 1000)),
        # drop-frame: frames 0 and 1 are skipped at each minute except every tenth
        ("00:01:00;02", Fraction(30000, 1001), Fraction(1800 * 1001, 30000)),
        ("00:10:00;00", Fraction(30000, 1001), Fraction(17982 * 1001, 30000)),
        ("01:00:00;00", Fraction(60000, 1001), Fraction(215784 * 1001, 60000)),
    ],
)
def test_parse_timecode(timecode: str, fps: Fraction, expected: Fraction) -> None:
    assert parse_timecode(timecode, fps) == expected


@pytest.mark.parametrize("bad", ["", "12:00", "aa:bb:cc:dd", "00:00:00:99"])
def test_parse_timecode_rejects_nonsense(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_timecode(bad, Fraction(30))


def test_timecode_offset_is_plausible_only_within_the_limit() -> None:
    fps = Fraction(30)
    assert timecode_offset("01:00:02:00", "01:00:00:00", fps, fps, 300) == 2
    assert timecode_offset("01:00:00:00", "01:00:02:00", fps, fps, 300) == -2
    assert timecode_offset("05:00:00:00", "01:00:00:00", fps, fps, 300) is None


def test_coverage_gaps_finds_every_hole() -> None:
    spans = [(Fraction(2), Fraction(10)), (Fraction(13), Fraction(20))]
    assert coverage_gaps(spans, Fraction(30), min_gap=Fraction(1)) == [
        (Fraction(0), Fraction(2)),
        (Fraction(10), Fraction(13)),
        (Fraction(20), Fraction(30)),
    ]


def test_coverage_gaps_ignores_a_hole_below_the_minimum() -> None:
    spans = [(Fraction(0), Fraction(10)), (Fraction(10, 1) + Fraction(1, 30), Fraction(20))]
    assert coverage_gaps(spans, Fraction(20), min_gap=Fraction(1, 2)) == []


def test_coverage_gaps_handles_overlaps_and_unsorted_spans() -> None:
    spans = [(Fraction(8), Fraction(20)), (Fraction(0), Fraction(10))]
    assert coverage_gaps(spans, Fraction(20), min_gap=Fraction(1, 2)) == []


def test_coverage_gaps_with_no_coverage_is_the_whole_timeline() -> None:
    assert coverage_gaps([], Fraction(20), min_gap=Fraction(1)) == [(Fraction(0), Fraction(20))]


def test_rejects_a_match_whose_ends_disagree_more_than_any_clock_drifts(
    scene: np.ndarray,
) -> None:
    """Ends 0.3 s apart over 40 s (0.75 %) can't be a clock: real ones drift by ~50 ppm."""
    first = scene[3 * RATE : 23 * RATE]
    second = scene[int(23.3 * RATE) : int(43.3 * RATE)]
    clip = heard_by_device(np.concatenate([first, second]), seed=2)
    assert align_clip(clip, scene, RATE) is None


def test_keeps_the_strongest_drift_a_clock_can_have(scene: np.ndarray) -> None:
    """0.1 s over 40 s (0.25 %): more than any real clock, still under the limit, so kept."""
    first = scene[3 * RATE : 23 * RATE]
    second = scene[int(23.1 * RATE) : int(43.1 * RATE)]
    clip = heard_by_device(np.concatenate([first, second]), seed=2)
    result = align_clip(clip, scene, RATE)
    assert result is not None
    assert result.drift_seconds is not None
    assert abs(result.offset - 3) < FRAME_30
