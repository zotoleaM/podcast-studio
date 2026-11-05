"""plan_cuts: the rules and the cases in docs/EDIT_RULES.md, on synthetic lists of turns."""

import random
from fractions import Fraction
from itertools import pairwise

import pytest

from studio.config import EditConfig
from studio.models import ConfidenceInterval, SpeakerTurn
from studio.pipeline.edit_rules import (
    AngleInfo,
    ConfidenceMap,
    Coverage,
    Cut,
    plan_cuts,
    significant_turns,
)
from studio.timeutil import is_frame_aligned

FPS30 = Fraction(1, 30)
NTSC = Fraction(1001, 30000)
RULES = EditConfig()
NO_LEAD = EditConfig(lead_in=0)

WIDE = AngleInfo("wide", "wide", ("host", "guest"))
HOST = AngleInfo("cam_host", "single", ("host",))
GUEST = AngleInfo("cam_guest", "single", ("guest",))
TWO = AngleInfo("two", "two-shot", ("host", "guest"))
V_HOST = AngleInfo("v_host", "single", ("host",), virtual=True)
V_GUEST = AngleInfo("v_guest", "single", ("guest",), virtual=True)
STANDARD = [WIDE, HOST, GUEST]


def t(value: float | str) -> Fraction:
    return Fraction(str(value))


def turn(speaker: str, start: float, end: float) -> SpeakerTurn:
    return SpeakerTurn(speaker=speaker, start=t(start), end=t(end), source="diarization")


def plan(
    turns: list[SpeakerTurn],
    duration: float,
    angles: list[AngleInfo] | None = None,
    coverage: Coverage | None = None,
    confidence: ConfidenceMap | None = None,
    rules: EditConfig = NO_LEAD,
    fd: Fraction = FPS30,
) -> list[Cut]:
    angles = STANDARD if angles is None else angles
    total = t(duration)
    return plan_cuts(
        turns,
        angles,
        coverage or Coverage.full(angles, total),
        confidence or ConfidenceMap(),
        total,
        fd,
        rules,
    )


def angle_at(cuts: list[Cut], time: float) -> str | None:
    return next(c.angle for c in cuts if c.start <= t(time) < c.end)


def angles_of(cuts: list[Cut]) -> list[str | None]:
    return [c.angle for c in cuts]


def assert_valid(cuts: list[Cut], duration: Fraction, fd: Fraction = FPS30) -> None:
    """The invariants of any result: exact covering, frame alignment, no repeated angle."""
    assert cuts[0].start == 0
    assert cuts[-1].end == int(duration / fd) * fd
    for earlier, later in pairwise(cuts):
        assert earlier.end == later.start
        assert earlier.angle != later.angle
    for cut in cuts:
        assert cut.end > cut.start
        assert isinstance(cut.start, Fraction)
        assert isinstance(cut.end, Fraction)
        assert is_frame_aligned(cut.start, fd)
        assert is_frame_aligned(cut.end, fd)


# --- rule 5: the active speaker ---


def test_each_speaker_gets_their_camera() -> None:
    cuts = plan([turn("host", 0, 10), turn("guest", 10, 20)], 20)
    assert angles_of(cuts) == ["cam_host", "cam_guest"]
    assert cuts[0].end == 10
    assert_valid(cuts, t(20))


def test_a_dedicated_camera_is_preferred_to_a_virtual_angle() -> None:
    angles = [WIDE, V_HOST, HOST]
    assert angle_at(plan([turn("host", 0, 10)], 10, angles), 5) == "cam_host"


def test_a_speaker_nobody_films_gets_the_wide() -> None:
    assert angle_at(plan([turn("stranger", 0, 10)], 10), 5) == "wide"


# --- rule 2: gaps ---


def test_a_long_pause_goes_to_wide() -> None:
    cuts = plan([turn("host", 0, 10), turn("host", 15, 25)], 25)
    assert angles_of(cuts) == ["cam_host", "wide", "cam_host"]
    assert (cuts[1].start, cuts[1].end) == (10, 15)
    assert cuts[1].reason == "silence"


def test_a_pause_of_exactly_the_limit_stays_on_the_shot() -> None:
    cuts = plan([turn("host", 0, 10), turn("guest", 11.5, 20)], 20)
    assert angles_of(cuts) == ["cam_host", "cam_guest"]


def test_a_pause_just_over_the_limit_that_is_long_enough_goes_to_wide() -> None:
    cuts = plan([turn("host", 0, 10), turn("guest", 12.5, 20)], 20)
    assert angles_of(cuts) == ["cam_host", "wide", "cam_guest"]


def test_no_speech_at_all_is_one_wide_shot() -> None:
    cuts = plan([], 30)
    assert angles_of(cuts) == ["wide"]
    assert cuts[0].reason == "silence"
    assert_valid(cuts, t(30))


def test_a_long_opening_and_closing_silence_are_wide() -> None:
    cuts = plan([turn("host", 5, 15)], 20)
    assert angles_of(cuts) == ["wide", "cam_host", "wide"]


def test_a_short_opening_silence_takes_the_first_speakers_shot() -> None:
    cuts = plan([turn("guest", 0.5, 10)], 10)
    assert angles_of(cuts) == ["cam_guest"]
    assert cuts[0].start == 0


def test_without_a_wide_a_long_pause_stays_on_the_shot() -> None:
    cuts = plan([turn("host", 0, 10), turn("host", 15, 25)], 25, [HOST, GUEST])
    assert angles_of(cuts) == ["cam_host"]


# --- rule 3: overlaps ---


def test_a_long_overlap_goes_to_wide() -> None:
    cuts = plan([turn("host", 0, 10), turn("guest", 7, 20)], 20)
    assert angles_of(cuts) == ["cam_host", "wide", "cam_guest"]
    assert (cuts[1].start, cuts[1].end) == (7, 10)
    assert cuts[1].reason == "overlap"


def test_the_overlap_limit_is_exact() -> None:
    """A low min_shot, so that a shot this short can exist at all."""
    rules = EditConfig(lead_in=0, min_shot=0.5)
    at_limit = plan([turn("host", 0, 10), turn("guest", 9.2, 20)], 20, rules=rules)
    assert angles_of(at_limit) == ["cam_host", "cam_guest"]
    over = plan([turn("host", 0, 10), turn("guest", 9, 20)], 20, rules=rules)
    assert angles_of(over) == ["cam_host", "wide", "cam_guest"]


def test_a_long_overlap_prefers_a_two_shot() -> None:
    cuts = plan([turn("host", 0, 10), turn("guest", 7, 20)], 20, [WIDE, TWO, HOST, GUEST])
    assert angles_of(cuts) == ["cam_host", "two", "cam_guest"]


def test_a_two_shot_of_other_people_is_not_used_for_an_overlap() -> None:
    other = AngleInfo("other", "two-shot", ("guest", "guest2"))
    cuts = plan([turn("host", 0, 10), turn("guest", 7, 20)], 20, [other, WIDE, HOST, GUEST])
    assert angle_at(cuts, 8) == "wide"


def test_a_short_overlap_stays_on_who_was_speaking() -> None:
    cuts = plan([turn("host", 0, 10), turn("guest", 9.5, 20)], 20)
    assert angles_of(cuts) == ["cam_host", "cam_guest"]
    assert cuts[0].end == 10


def test_a_short_overlap_at_the_start_goes_to_who_continues() -> None:
    cuts = plan([turn("host", 0, 1.5), turn("guest", 1, 20)], 20)
    assert angle_at(cuts, 1.2) == "cam_guest"


def test_without_a_wide_a_long_overlap_stays_on_the_shot() -> None:
    cuts = plan([turn("host", 0, 10), turn("guest", 7, 20)], 20, [HOST, GUEST])
    assert angle_at(cuts, 8) == "cam_host"
    assert angles_of(cuts) == ["cam_host", "cam_guest"]


# --- rule 4: low confidence ---


def low(start: float, end: float, value: float = 0.3) -> ConfidenceInterval:
    return ConfidenceInterval(start=t(start), end=t(end), confidence=value)


def test_low_confidence_goes_to_wide_with_a_review_flag() -> None:
    cuts = plan([turn("host", 0, 30)], 30, confidence=ConfidenceMap([low(10, 15)]))
    assert angles_of(cuts) == ["cam_host", "wide", "cam_host"]
    assert cuts[1].reason == "low_confidence"
    assert [c.review for c in cuts] == [False, True, False]


def test_confidence_at_the_threshold_is_enough() -> None:
    cuts = plan([turn("host", 0, 20)], 20, confidence=ConfidenceMap([low(10, 15, 0.5)]))
    assert angles_of(cuts) == ["cam_host"]
    assert not cuts[0].review


def test_a_short_low_confidence_interval_keeps_its_review_flag_when_merged() -> None:
    cuts = plan([turn("host", 0, 20)], 20, confidence=ConfidenceMap([low(10, 10.5)]))
    assert angles_of(cuts) == ["cam_host"]
    assert cuts[0].review


# --- rule 6: short reactions ---


def test_the_others_short_yes_does_not_change_the_camera() -> None:
    cuts = plan([turn("host", 0, 10), turn("guest", 10, 10.5), turn("host", 10.5, 20)], 20)
    assert angles_of(cuts) == ["cam_host"]


def test_a_short_yes_over_the_speaker_does_not_change_the_camera() -> None:
    cuts = plan([turn("host", 0, 20), turn("guest", 10, 10.9)], 20)
    assert angles_of(cuts) == ["cam_host"]


def test_a_turn_of_exactly_min_turn_counts_and_a_shorter_one_does_not() -> None:
    exact = turn("guest", 10, 11)
    under = turn("guest", 20, 20.9)
    speech = turn("host", 0, 30)
    assert significant_turns([speech, exact, under], t(30), RULES) == [speech, exact]


def test_a_sentence_broken_into_fragments_is_not_a_series_of_reactions() -> None:
    fragments = [turn("guest", 10 + i, 10.6 + i) for i in range(8)]
    cuts = plan([turn("host", 0, 9.9), *fragments], 20)
    assert angle_at(cuts, 13) == "cam_guest"


def test_two_separate_yes_during_someone_elses_speech_stay_reactions() -> None:
    cuts = plan([turn("host", 0, 20), turn("guest", 5, 5.4), turn("guest", 5.8, 6.2)], 20)
    assert angles_of(cuts) == ["cam_host"]


# --- rule 7: minimum shot duration ---


def test_rapid_alternation_gives_no_shot_under_two_seconds() -> None:
    turns = [turn("host" if i % 2 == 0 else "guest", i * 1.2, (i + 1) * 1.2) for i in range(50)]
    cuts = plan(turns, 60)
    assert_valid(cuts, t(60))
    assert min(c.duration for c in cuts) >= 2


def test_a_short_shot_goes_to_the_longer_neighbor() -> None:
    cuts = plan(
        [
            turn("host", 0, 10),
            turn("guest", 10, 11.5),
            turn("host", 13.5, 15),
            turn("guest", 15, 40),
        ],
        40,
    )
    assert_valid(cuts, t(40))
    assert min(c.duration for c in cuts) >= 2


def test_a_whole_project_shorter_than_min_shot_is_still_one_shot() -> None:
    cuts = plan([turn("host", 0, 1.5)], 1.5)
    assert angles_of(cuts) == ["cam_host"]
    assert cuts[0].end == t(1.5)


def test_a_shot_of_exactly_the_minimum_cannot_end_up_under_it_after_the_snap() -> None:
    """At 29.97 fps, 2 s is 59.94 frames: this start rounds up and this end rounds down."""
    start = Fraction(30052, 100) * NTSC
    end = start + 2
    assert (start / NTSC) % 1 >= Fraction(1, 2) > (end / NTSC) % 1
    turns = [
        SpeakerTurn(speaker="host", start=Fraction(0), end=start, source="mic"),
        SpeakerTurn(speaker="guest", start=start, end=end, source="mic"),
        SpeakerTurn(speaker="host", start=end, end=Fraction(30), source="mic"),
    ]
    cuts = plan(turns, 30, fd=NTSC)
    assert_valid(cuts, t(30), NTSC)
    assert min(c.duration for c in cuts) >= 2


# --- rule 8: variation ---


def test_a_long_close_up_gets_a_wide_insert() -> None:
    cuts = plan([turn("host", 0, 60), turn("guest", 60, 65)], 65)
    assert angles_of(cuts) == ["cam_host", "wide", "cam_host", "wide", "cam_host", "cam_guest"]
    assert (cuts[0].start, cuts[0].end) == (0, 25)
    assert (cuts[1].start, cuts[1].end) == (25, 28)
    assert cuts[1].reason == "variation"
    assert (cuts[2].start, cuts[2].end) == (28, 53)
    assert_valid(cuts, t(65))


def test_a_close_up_of_exactly_the_limit_gets_no_insert() -> None:
    cuts = plan([turn("host", 0, 25), turn("guest", 25, 35)], 35)
    assert angles_of(cuts) == ["cam_host", "cam_guest"]


def test_no_insert_if_too_little_would_remain_after_it() -> None:
    cuts = plan([turn("host", 0, 29), turn("guest", 29, 40)], 40)
    assert angles_of(cuts) == ["cam_host", "cam_guest"]


def test_without_a_wide_a_long_close_up_is_kept() -> None:
    cuts = plan([turn("host", 0, 60), turn("guest", 60, 70)], 70, [HOST, GUEST])
    assert angles_of(cuts) == ["cam_host", "cam_guest"]


def test_the_insert_needs_the_wide_to_have_image() -> None:
    coverage = Coverage(
        {"wide": [(t(40), t(100))], "cam_host": [(t(0), t(100))], "cam_guest": [(t(0), t(100))]}
    )
    cuts = plan([turn("host", 0, 90), turn("guest", 90, 100)], 100, coverage=coverage)
    assert_valid(cuts, t(100))
    wide = [c for c in cuts if c.angle == "wide"]
    assert wide and all(c.start >= 40 for c in wide)


def test_a_wide_is_never_broken_by_variation() -> None:
    cuts = plan([], 200)
    assert angles_of(cuts) == ["wide"]


# --- a single speaker ---


def test_a_single_speaker_on_one_camera_is_one_shot() -> None:
    cuts = plan([turn("host", 2, 100)], 120, [HOST])
    assert angles_of(cuts) == ["cam_host"]
    assert_valid(cuts, t(120))


def test_a_single_speaker_on_two_cameras_alternates_at_the_same_interval() -> None:
    cuts = plan([turn("host", 0, 100)], 100, [WIDE, HOST])
    assert angles_of(cuts) == ["cam_host", "wide", "cam_host", "wide"]
    assert [c.end for c in cuts] == [25, 50, 75, 100]
    assert cuts[1].reason == "variation"


def test_a_single_speaker_on_three_cameras_uses_the_wide_for_variation() -> None:
    second = AngleInfo("cam_host2", "single", ("host",))
    cuts = plan([turn("host", 0, 100)], 100, [HOST, second, WIDE])
    assert set(angles_of(cuts)) == {"cam_host", "wide"}
    assert_valid(cuts, t(100))


def test_a_single_speaker_on_two_close_cameras_alternates_between_them() -> None:
    second = AngleInfo("cam_host2", "single", ("host",))
    cuts = plan([turn("host", 0, 100)], 100, [HOST, second])
    assert angles_of(cuts) == ["cam_host", "cam_host2", "cam_host", "cam_host2"]


# --- rule 1: coverage ---


def test_a_stopped_camera_is_never_used_after_it_stops() -> None:
    """The speaker's camera stops at minute 3: the virtual angle takes over, or else the wide."""
    total = t(300)
    turns = [turn("guest", i * 40, (i + 1) * 40) for i in range(8)]
    for angles, expected in (
        ([WIDE, GUEST, V_GUEST], "v_guest"),
        ([WIDE, GUEST], "wide"),
    ):
        spans = {a.id: [(Fraction(0), total)] for a in angles}
        spans["cam_guest"] = [(Fraction(0), t(180))]
        cuts = plan(turns, 300, angles, Coverage(spans))
        assert_valid(cuts, total)
        late = [c for c in cuts if c.end > 180]
        assert all(c.angle != "cam_guest" for c in late)
        assert any(c.angle == expected for c in late)
        assert angle_at(cuts, 100) == "cam_guest"


def test_the_camera_is_used_again_after_a_gap() -> None:
    spans = {
        "wide": [(t(0), t(60))],
        "cam_host": [(t(0), t(20)), (t(30), t(60))],
        "cam_guest": [(t(0), t(60))],
    }
    cuts = plan(
        [turn("host", 0, 24), turn("guest", 24, 30), turn("host", 30, 60)],
        60,
        coverage=Coverage(spans),
    )
    assert angle_at(cuts, 19) == "cam_host"
    assert angle_at(cuts, 22) == "wide"
    assert angle_at(cuts, 27) == "cam_guest"
    assert angle_at(cuts, 40) == "cam_host"


def test_a_short_shot_is_not_merged_onto_a_camera_without_image() -> None:
    """Coverage wins over min_shot: the only shot with image stays, though under 2 s."""
    angles = [HOST, GUEST]
    spans = {"cam_host": [(t(0), t(10)), (t(11), t(20))], "cam_guest": [(t(10), t(11))]}
    cuts = plan([turn("host", 0, 20)], 20, angles, Coverage(spans))
    assert angles_of(cuts) == ["cam_host", "cam_guest", "cam_host"]
    assert cuts[1].duration == 1


def test_no_camera_with_image_is_a_cut_without_an_angle() -> None:
    spans = {"wide": [(t(0), t(10)), (t(20), t(30))]}
    cuts = plan([turn("host", 0, 30)], 30, [WIDE], Coverage(spans))
    assert angles_of(cuts) == ["wide", None, "wide"]
    assert cuts[1].reason == "no_coverage"
    assert (cuts[1].start, cuts[1].end) == (10, 20)
    assert_valid(cuts, t(30))


def test_an_angle_not_listed_in_coverage_has_no_image() -> None:
    cuts = plan([turn("host", 0, 10)], 10, [HOST], Coverage({}))
    assert angles_of(cuts) == [None]


def test_no_angles_at_all_still_covers_the_duration() -> None:
    cuts = plan([turn("host", 0, 10)], 10, [])
    assert angles_of(cuts) == [None]
    assert_valid(cuts, t(10))


def test_snapping_never_shows_a_camera_past_its_last_frame() -> None:
    """Nearest frame after 10.02 is 10.0333…; the camera has image only until 10.02."""
    spans = {"cam_host": [(t(0), t(10.02))], "wide": [(t(0), t(30))]}
    cuts = plan([turn("host", 0, 30)], 30, [HOST, WIDE], Coverage(spans))
    host = next(c for c in cuts if c.angle == "cam_host")
    assert host.end <= t(10.02)
    assert host.end == 10


# --- WIDE_ONLY ---


def test_wide_only_uses_only_virtual_angles_and_the_wide() -> None:
    angles = [WIDE, V_HOST, V_GUEST]
    cuts = plan([turn("host", 0, 10), turn("guest", 10, 20), turn("guest", 25, 40)], 40, angles)
    assert angles_of(cuts) == ["v_host", "v_guest", "wide", "v_guest"]
    assert_valid(cuts, t(40))


# --- rule 9: lead-in ---


def test_the_switch_comes_before_the_line() -> None:
    cuts = plan([turn("host", 0, 10), turn("guest", 10, 20)], 20, rules=RULES)
    assert abs(cuts[1].start - t(9.85)) <= FPS30 / 2
    assert cuts[1].start < 10
    assert_valid(cuts, t(20))


def test_no_lead_in_on_the_first_shot() -> None:
    cuts = plan([turn("host", 0, 10)], 10, rules=RULES)
    assert cuts[0].start == 0


def test_no_lead_in_going_to_a_wide() -> None:
    """Going to WIDE before a pause would cut off the end of the sentence."""
    cuts = plan([turn("host", 0, 10), turn("host", 15, 25)], 25, rules=RULES)
    assert cuts[0].end == 10


def test_lead_in_does_not_shorten_the_previous_shot_under_the_minimum() -> None:
    cuts = plan([turn("host", 0, 2.1), turn("guest", 2.1, 20)], 20, rules=RULES)
    assert cuts[0].duration >= 2


def test_lead_in_needs_the_next_camera_to_have_image() -> None:
    spans = {"cam_host": [(t(0), t(20))], "cam_guest": [(t(10), t(20))], "wide": [(t(0), t(20))]}
    cuts = plan(
        [turn("host", 0, 10), turn("guest", 10, 20)], 20, coverage=Coverage(spans), rules=RULES
    )
    assert angle_at(cuts, 9.9) == "cam_host"
    assert next(c for c in cuts if c.angle == "cam_guest").start == 10


# --- rule 10 ---


@pytest.mark.parametrize("fd", [FPS30, NTSC, Fraction(1, 25), Fraction(1001, 24000)])
def test_every_boundary_falls_on_a_frame(fd: Fraction) -> None:
    turns = [turn("host", 0, 12.345), turn("guest", 12.345, 33.21), turn("host", 34, 50.77)]
    cuts = plan(turns, 50.77, rules=RULES, fd=fd)
    assert_valid(cuts, t(50.77), fd)


def test_a_duration_between_frames_is_rounded_down() -> None:
    cuts = plan([turn("host", 0, 10.01)], 10.01)
    assert cuts[-1].end == 10


def test_turns_beyond_the_duration_are_clipped() -> None:
    cuts = plan([turn("host", 0, 100)], 10)
    assert cuts[-1].end == 10


def test_zero_duration_has_no_cuts() -> None:
    assert plan([], 0) == []


def test_times_stay_rational_with_a_config_of_floats() -> None:
    cuts = plan([turn("host", 0, 10), turn("guest", 10, 20)], 20, rules=RULES)
    assert all(isinstance(c.start, Fraction) for c in cuts)


# --- the setup matrix and random schedules ---


@pytest.mark.parametrize(
    ("angles", "speakers"),
    [
        ([HOST], ["host"]),
        ([WIDE, HOST], ["host"]),
        ([WIDE, HOST, AngleInfo("c3", "single", ("host",))], ["host"]),
        ([WIDE], ["host", "guest"]),
        ([WIDE, HOST, GUEST], ["host", "guest"]),
        ([HOST, GUEST], ["host", "guest"]),
        ([WIDE, V_HOST, V_GUEST], ["host", "guest"]),
        ([WIDE, GUEST, V_HOST], ["host", "guest"]),
        ([WIDE, TWO, HOST, GUEST], ["host", "guest"]),
        ([WIDE, HOST, GUEST, AngleInfo("c3", "single", ("guest2",))], ["host", "guest", "guest2"]),
    ],
)
@pytest.mark.parametrize("seed", range(6))
def test_any_schedule_on_any_setup_gives_a_valid_result(
    angles: list[AngleInfo], speakers: list[str], seed: int
) -> None:
    rng = random.Random(seed)
    turns: list[SpeakerTurn] = []
    time = 0.0
    while time < 280:
        length = round(rng.uniform(0.3, 40 if seed % 2 else 6), 2)
        turns.append(turn(rng.choice(speakers), round(time, 2), round(time + length, 2)))
        time += length + round(rng.uniform(-0.9, 3.5), 2)
        time = max(time, 0.0)
    total = t(300)
    spans: dict[str, list[tuple[Fraction, Fraction]]] = {
        a.id: [(Fraction(0), total)] for a in angles
    }
    if seed >= 3 and len(angles) > 1:
        spans[angles[-1].id] = [(t(10), t(rng.uniform(50, 250)).limit_denominator(100))]
    coverage = Coverage(spans)
    low_conf = ConfidenceMap([low(100, 104)]) if seed % 3 == 0 else ConfidenceMap()
    cuts = plan_cuts(turns, angles, coverage, low_conf, total, NTSC, RULES)
    assert_valid(cuts, total, NTSC)
    for cut in cuts:
        if cut.angle is not None:
            assert coverage.covers(cut.angle, cut.start, cut.end), cut
    # Only coverage may force a shot under 2 s, and with a full coverage nothing does.
    if seed < 3:
        assert min(c.duration for c in cuts) >= 2
