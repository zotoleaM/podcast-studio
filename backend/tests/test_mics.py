"""mics.py: bleed filtering on small synthetic signals, then on real fixture files."""

from collections.abc import Callable
from fractions import Fraction

import numpy as np
import pytest
from conftest import Scenario

from studio import media
from studio.config import MicsConfig
from studio.pipeline.mics import (
    SILENCE_DB,
    MicParams,
    active_windows,
    detect_turns,
    empty_timeline,
    place_on_timeline,
    window_levels,
    windows_to_intervals,
)
from studio.timeutil import parse_time

RATE = 16000
PARAMS = MicParams.from_config(MicsConfig())
WINDOW = PARAMS.window


def track(seconds: int, voiced: list[tuple[float, float]], *, gain_db: float = -18) -> np.ndarray:
    """Levels per window: a −60 dB noise floor, with a voice over the given intervals."""
    levels = np.full(int(seconds / float(WINDOW)), -60.0, dtype=np.float32)
    for start, end in voiced:
        levels[int(start / float(WINDOW)) : int(end / float(WINDOW))] = gain_db
    return levels


def intervals(turns, speaker: str) -> list[tuple[Fraction, Fraction]]:
    return [(turn.start, turn.end) for turn in turns if turn.speaker == speaker]


def s(value: float) -> Fraction:
    return Fraction(str(value))


def test_default_window_is_exactly_50_ms() -> None:
    assert WINDOW == Fraction(1, 20)


def test_window_levels_measures_rms_in_db() -> None:
    samples = np.full(RATE, 0.1, dtype=np.float32)
    levels = window_levels(samples, RATE, WINDOW)
    assert len(levels) == 20
    assert levels == pytest.approx(-20.0, abs=0.01)


def test_digital_silence_has_a_floor_instead_of_minus_infinity() -> None:
    assert window_levels(np.zeros(RATE, dtype=np.float32), RATE, WINDOW) == pytest.approx(
        SILENCE_DB
    )


def test_a_window_with_missing_samples_is_nan() -> None:
    samples = np.full(RATE, 0.1, dtype=np.float32)
    samples[:100] = np.nan
    levels = window_levels(samples, RATE, WINDOW)
    assert np.isnan(levels[0])
    assert not np.isnan(levels[1:]).any()


def test_a_track_shorter_than_a_window_has_no_levels() -> None:
    assert len(window_levels(np.zeros(10, dtype=np.float32), RATE, WINDOW)) == 0


def test_only_one_speaker_is_active_when_the_other_track_is_bleed() -> None:
    levels = {
        "host": track(20, [(2, 8)]),
        "guest": track(20, [(2, 8)], gain_db=-38),  # the host's voice at −20 dB
    }
    turns = detect_turns(levels, PARAMS)
    assert intervals(turns, "host") == [(s(2), s(8))]
    assert intervals(turns, "guest") == []


def test_alternating_speakers_with_bleed_both_ways() -> None:
    host = track(20, [(1, 5), (10, 14)])
    guest = track(20, [(5, 10), (14, 18)])
    host[int(5 / float(WINDOW)) : int(10 / float(WINDOW))] = -38
    host[int(14 / float(WINDOW)) : int(18 / float(WINDOW))] = -38
    guest[int(1 / float(WINDOW)) : int(5 / float(WINDOW))] = -38
    guest[int(10 / float(WINDOW)) : int(14 / float(WINDOW))] = -38
    turns = detect_turns({"host": host, "guest": guest}, PARAMS)
    assert intervals(turns, "host") == [(s(1), s(5)), (s(10), s(14))]
    assert intervals(turns, "guest") == [(s(5), s(10)), (s(14), s(18))]


def test_two_tracks_at_similar_levels_are_a_real_overlap() -> None:
    levels = {
        "host": track(20, [(2, 8)]),
        "guest": track(20, [(6, 12)], gain_db=-20),
    }
    active = active_windows(levels, PARAMS)
    both = active["host"] & active["guest"]
    assert both.sum() == int(2 / float(WINDOW))
    turns = detect_turns(levels, PARAMS)
    assert intervals(turns, "host") == [(s(2), s(8))]
    assert intervals(turns, "guest") == [(s(6), s(12))]


def test_a_voice_more_than_the_margin_below_the_loudest_counts_as_bleed() -> None:
    """The documented limit of the bleed margin: a much quieter second voice is lost."""
    levels = {"host": track(20, [(2, 8)]), "guest": track(20, [(2, 8)], gain_db=-25)}
    assert intervals(detect_turns(levels, PARAMS), "guest") == []


def test_the_voice_of_someone_without_a_microphone_is_not_taken_for_the_owner() -> None:
    """In HYBRID that voice is the loudest thing on the track, so only its level gives it away."""
    host = track(30, [(2, 10)])
    guest = track(30, [(10, 18)])
    for levels in (host, guest):
        levels[int(20 / float(WINDOW)) : int(28 / float(WINDOW))] = -38
    turns = detect_turns({"host": host, "guest": guest}, PARAMS)
    assert intervals(turns, "host") == [(s(2), s(10))]
    assert intervals(turns, "guest") == [(s(10), s(18))]


def test_a_single_track_needs_only_to_be_above_its_noise() -> None:
    turns = detect_turns({"host": track(20, [(2, 8)])}, PARAMS)
    assert intervals(turns, "host") == [(s(2), s(8))]


def test_a_level_under_the_activity_threshold_is_not_speech() -> None:
    assert detect_turns({"host": track(20, [(2, 8)], gain_db=-55)}, PARAMS) == []


def test_a_pause_shorter_than_hold_does_not_end_the_turn() -> None:
    turns = detect_turns({"host": track(20, [(2, 4), (4.25, 6)])}, PARAMS)
    assert intervals(turns, "host") == [(s(2), s(6))]


def test_a_pause_longer_than_hold_ends_the_turn() -> None:
    turns = detect_turns({"host": track(20, [(2, 4), (4.5, 6)])}, PARAMS)
    assert intervals(turns, "host") == [(s(2), s(4)), (s(4.5), s(6))]


def test_a_click_shorter_than_min_turn_is_not_a_turn() -> None:
    turns = detect_turns({"host": track(20, [(2, 2.1), (8, 12)])}, PARAMS)
    assert intervals(turns, "host") == [(s(8), s(12))]


def test_a_short_answer_stays_a_turn_for_the_editor_to_judge() -> None:
    """edit.min_turn is applied by plan_cuts: `studio tune` needs short turns in speakers.json."""
    levels = {"host": track(20, [(2, 8), (8.5, 14)]), "guest": track(20, [(8, 8.5)])}
    assert intervals(detect_turns(levels, PARAMS), "guest") == [(s(8), s(8.5))]


def test_a_track_that_starts_later_keeps_its_own_noise_estimate() -> None:
    """Missing data must not count as silence, or the threshold would fall to the noise floor."""
    guest = track(40, [(25, 30)])
    guest[: int(20 / float(WINDOW))] = np.nan
    turns = detect_turns({"guest": guest}, PARAMS)
    assert intervals(turns, "guest") == [(s(25), s(30))]


def test_a_track_with_no_data_has_no_turns() -> None:
    levels = {"host": track(10, [(2, 8)]), "guest": np.full(200, np.nan, dtype=np.float32)}
    turns = detect_turns(levels, PARAMS)
    assert intervals(turns, "guest") == []
    assert intervals(turns, "host") == [(s(2), s(8))]


def test_a_voice_at_the_very_edges_of_the_track_is_kept() -> None:
    active = np.array([True, True, False, False, False, False, False, False, False, True, True])
    assert windows_to_intervals(active, WINDOW, Fraction(0), Fraction(0)) == [
        (Fraction(0), s(0.1)),
        (s(0.45), s(0.55)),
    ]


def test_no_tracks_means_no_turns() -> None:
    assert detect_turns({}, PARAMS) == []


def test_turns_are_in_time_order_and_marked_as_coming_from_the_microphones() -> None:
    turns = detect_turns({"host": track(20, [(5, 9)]), "guest": track(20, [(1, 4)])}, PARAMS)
    assert [turn.speaker for turn in turns] == ["guest", "host"]
    assert {turn.source for turn in turns} == {"mic"}


def test_placing_samples_handles_a_late_and_an_early_start() -> None:
    samples = np.ones(RATE, dtype=np.float32)
    late = empty_timeline(Fraction(2), RATE)
    place_on_timeline(late, samples, Fraction(1, 2), RATE)
    assert np.isnan(late[: RATE // 2]).all()
    assert (late[RATE // 2 : RATE // 2 + RATE] == 1).all()
    assert np.isnan(late[RATE // 2 + RATE :]).all()

    early = empty_timeline(Fraction(2), RATE)
    place_on_timeline(early, samples, Fraction(-1, 2), RATE)
    assert (early[: RATE // 2] == 1).all()
    assert np.isnan(early[RATE // 2 :]).all()


def test_placing_samples_beyond_the_end_changes_nothing() -> None:
    timeline = empty_timeline(Fraction(1), RATE)
    place_on_timeline(timeline, np.ones(RATE, dtype=np.float32), Fraction(5), RATE)
    assert np.isnan(timeline).all()


# --- real files with −20 dB bleed from the matrix ---


def agreement(
    turns, truth: list[dict], speaker: str, shift: Fraction, span: tuple[Fraction, Fraction]
) -> float:
    """Share of 50 ms windows where detection and the schedule agree about this speaker."""
    first, last = (int(value / WINDOW) for value in span)
    detected = np.zeros(last, dtype=bool)
    expected = np.zeros(last, dtype=bool)
    for turn in turns:
        if turn.speaker == speaker:
            detected[int(turn.start / WINDOW) : int(turn.end / WINDOW)] = True
    for item in truth:
        if item["speaker"] == speaker:
            start = (parse_time(item["start"]) - shift) / WINDOW
            end = (parse_time(item["end"]) - shift) / WINDOW
            expected[max(int(start), 0) : max(int(end), 0)] = True
    return float(np.mean(detected[first:last] == expected[first:last]))


def levels_of(scenario: Scenario, files: dict[str, str]) -> tuple[dict, Fraction, Fraction]:
    """Levels per mic on a timeline whose zero is the latest mic start, so that all have data."""
    starts = {
        speaker: parse_time(scenario.truth["clips"][path.partition("#")[0]]["offset"])
        for speaker, path in files.items()
    }
    zero = max(starts.values())
    levels: dict[str, np.ndarray] = {}
    for speaker, track_name in files.items():
        path, _, channel = track_name.partition("#")
        full = scenario.episode / path
        samples = (
            media.decode_channel(full, int(channel), RATE)
            if channel
            else media.decode_audio(full, RATE)
        )
        samples = samples[round((zero - starts[speaker]) * RATE) :]
        levels[speaker] = window_levels(samples, RATE, WINDOW)
    length = min(len(values) for values in levels.values())
    return (
        {speaker: values[:length] for speaker, values in levels.items()},
        zero,
        length * WINDOW,
    )


@pytest.mark.parametrize("name", ["cam1_mics_spk2", "cam3_mics_spk3", "cam1_multichannel_spk3"])
def test_mics_with_bleed_match_the_schedule(
    name: str, make_scenario: Callable[[str], Scenario]
) -> None:
    scenario = make_scenario(name)
    files = {speaker: track for track, speaker in scenario.truth["tracks"].items()}
    levels, zero, span = levels_of(scenario, files)
    turns = detect_turns(levels, PARAMS)
    assert {turn.speaker for turn in turns} == set(scenario.truth["speakers"])
    for speaker in scenario.truth["speakers"]:
        score = agreement(turns, scenario.truth["schedule"], speaker, zero, (Fraction(0), span))
        assert score >= 0.95, f"{speaker}: {score:.3f}"


def test_hybrid_mics_do_not_pick_up_the_speaker_without_a_microphone(
    make_scenario: Callable[[str], Scenario],
) -> None:
    scenario = make_scenario("cam2_hybrid_spk3")
    files = {speaker: track for track, speaker in scenario.truth["tracks"].items()}
    assert "guest2" not in files
    levels, zero, span = levels_of(scenario, files)
    turns = detect_turns(levels, PARAMS)
    for speaker in files:
        score = agreement(turns, scenario.truth["schedule"], speaker, zero, (Fraction(0), span))
        assert score >= 0.95, f"{speaker}: {score:.3f}"


def test_a_lone_mic_detects_its_speaker(make_scenario: Callable[[str], Scenario]) -> None:
    scenario = make_scenario("cam1_mic_spk1")
    files = {speaker: track for track, speaker in scenario.truth["tracks"].items()}
    levels, zero, span = levels_of(scenario, files)
    turns = detect_turns(levels, PARAMS)
    score = agreement(turns, scenario.truth["schedule"], "host", zero, (Fraction(0), span))
    assert score >= 0.95, f"{score:.3f}"
