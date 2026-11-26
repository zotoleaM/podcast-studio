"""plan_tight and plan_markers (docs/EDIT_RULES.md §4, §5) on hand-written words and cuts."""

import random
from collections.abc import Sequence
from fractions import Fraction
from itertools import pairwise

import pytest

from studio.models import SpeakerTurn
from studio.pipeline.edit_rules import (
    Coverage,
    Cut,
    Marker,
    SpokenWord,
    TightPlan,
    TightRules,
    plan_markers,
    plan_tight,
)

F = Fraction
FD = F(1, 25)
FILLERS = ("ăă", "ăăm", "îî", "mm", "hmm")


def rules(**overrides: object) -> TightRules:
    fields = {
        "max_pause": F(6, 10),
        "padding": F(12, 100),
        "remove_fillers": False,
        "filler_pause": F(3, 10),
        "min_shot": F(2),
        "fillers": FILLERS,
    }
    return TightRules(**(fields | overrides))  # type: ignore[arg-type]


def say(*items: tuple[str, float, float] | tuple[str, float, float, bool]) -> list[SpokenWord]:
    result = []
    for item in items:
        text, start, end = item[0], F(str(item[1])), F(str(item[2]))
        timed = item[3] if len(item) > 3 else True  # type: ignore[misc]
        result.append(SpokenWord(text, start, end, bool(timed)))
    return result


def one_shot(end: float, angle: str = "wide") -> list[Cut]:
    return [Cut(angle, F(0), F(str(end)), "speaker")]


def full(angles: Sequence[str], end: float) -> Coverage:
    return Coverage({angle: [(F(0), F(str(end)))] for angle in angles})


def tight(
    cuts: Sequence[Cut],
    words: Sequence[SpokenWord],
    turns: Sequence[SpeakerTurn] = (),
    coverage: Coverage | None = None,
    **overrides: object,
) -> TightPlan:
    angles = sorted({cut.angle for cut in cuts if cut.angle})
    return plan_tight(
        cuts, words, turns, rules(**overrides), coverage or full(angles, float(cuts[-1].end)), FD
    )


def spans(plan: TightPlan) -> list[tuple[Fraction, Fraction]]:
    return [(cut.start, cut.end) for cut in plan.cuts]


def assert_sound(plan: TightPlan, cuts: Sequence[Cut], words: Sequence[SpokenWord]) -> None:
    """What every tight plan must keep: §4 and the cases to test."""
    end = cuts[-1].end
    removed = sum((b - a for a, b in plan.removed), F(0))
    assert plan.duration == end - removed
    for a, b in plan.removed:
        assert (a / FD).denominator == 1 and ((b / FD).denominator == 1 or b == end)
        for word in words:  # never in the middle of a word, nor over one
            assert b <= word.start or a >= word.end, (a, b, word)
    for piece in plan.cuts:
        assert any(c.start <= piece.start and piece.end <= c.end for c in cuts)
    assert all(a.end <= b.start for a, b in pairwise(plan.cuts))


# --- pauses ---


def test_a_long_pause_goes_and_keeps_the_padding_on_both_sides() -> None:
    words = say(("bună", 0, 1), ("ziua", 3, 4))
    plan = tight(one_shot(4), words)
    assert plan.removed == [(F(28, 25), F(72, 25))]  # 1.12 → 2.88, on frames
    assert spans(plan) == [(F(0), F(28, 25)), (F(72, 25), F(4))]
    assert_sound(plan, one_shot(4), words)


def test_a_pause_up_to_max_pause_stays() -> None:
    words = say(("a", 0, 1), ("b", 1.6, 2))
    assert tight(one_shot(2), words).removed == []


def test_the_cut_never_reaches_into_a_word_when_snapping_to_frames() -> None:
    words = say(("a", 0, 1.001), ("b", 2.999, 4))
    plan = tight(one_shot(4), words)
    ((start, stop),) = plan.removed
    assert start >= F("1.121") and stop <= F("2.879")
    assert_sound(plan, one_shot(4), words)


def test_silence_before_the_first_and_after_the_last_word_goes_without_padding() -> None:
    words = say(("a", 2, 3))
    plan = tight(one_shot(6), words)
    assert plan.removed == [(F(0), F(47, 25)), (F(78, 25), F(6))]
    assert plan.duration == F(3, 25) * 2 + 1  # the word plus the padding on each side


def test_an_empty_transcript_cuts_nothing() -> None:
    plan = tight(one_shot(10), [])
    assert plan.removed == [] and spans(plan) == [(F(0), F(10))]


# --- words with a guessed time ---


@pytest.mark.parametrize("which", ["before", "after"])
def test_a_pause_next_to_a_guessed_word_stays_and_is_marked(which: str) -> None:
    words = say(("a", 0, 1, which != "before"), ("b", 3, 4, which != "after"))
    plan = tight(one_shot(4), words)
    assert plan.removed == []
    assert plan.unsure == [(F(1), F(3))]


def test_a_guessed_word_elsewhere_doesnt_stop_other_cuts() -> None:
    words = say(("a", 0, 1, False), ("b", 1.1, 1.5), ("c", 4, 5))
    plan = tight(one_shot(5), words)
    assert plan.removed == [(F(41, 25), F(97, 25))]
    assert plan.unsure == []


# --- microphones ---


def test_a_microphone_that_hears_someone_keeps_that_moment() -> None:
    words = say(("a", 0, 1), ("b", 5, 6))
    laugh = [SpeakerTurn(speaker="guest", start=F(2), end=F("2.5"), source="mic")]
    plan = tight(one_shot(6), words, laugh)
    assert plan.removed == [(F(28, 25), F(47, 25)), (F(66, 25), F(122, 25))]
    assert_sound(plan, one_shot(6), words)


def test_diarization_turns_dont_stop_a_cut() -> None:
    words = say(("a", 0, 1), ("b", 5, 6))
    turn = [SpeakerTurn(speaker="host", start=F(0), end=F(6), source="diarization")]
    assert tight(one_shot(6), words, turn).removed == tight(one_shot(6), words).removed


# --- fillers ---


def test_fillers_stay_unless_asked() -> None:
    words = say(("deci", 0, 1), ("ăă", 1.4, 1.7), ("bine", 2.1, 3))
    assert tight(one_shot(3), words).removed == []


def test_an_isolated_filler_goes_with_the_pauses_around_it() -> None:
    words = say(("deci", 0, 1), ("Ăăă,", 1.4, 1.7), ("bine", 2.1, 3))
    plan = tight(one_shot(3), words, remove_fillers=True)
    assert plan.removed == [(F(28, 25), F(49, 25))]  # 1.12 → 1.96
    assert_sound(plan, one_shot(3), [w for w in words if w.text != "Ăăă,"])


@pytest.mark.parametrize(
    "words",
    [
        say(("deci", 0, 1), ("ăă", 1.1, 1.4), ("bine", 1.8, 3)),  # glued before
        say(("deci", 0, 1), ("ăă", 1.4, 1.7), ("bine", 1.8, 3)),  # glued after
        say(("deci", 0, 1), ("ăă", 1.4, 1.7, False), ("bine", 2.1, 3)),  # guessed time
        say(("deci", 0, 1, False), ("ăă", 1.4, 1.7), ("bine", 2.1, 3)),  # guessed neighbor
    ],
)
def test_a_filler_that_isnt_isolated_or_is_unsure_stays(words: list[SpokenWord]) -> None:
    assert tight(one_shot(3), words, remove_fillers=True).removed == []


# --- angles and min_shot ---


def test_angles_come_from_the_main_cuts() -> None:
    cuts = [Cut("host", F(0), F(5), "speaker"), Cut("guest", F(5), F(10), "speaker")]
    words = say(("a", 0, 1), ("b", 2, 4.5), ("c", 5.5, 6.5), ("d", 8, 10))
    plan = tight(cuts, words)
    assert [(c.angle, c.start, c.end) for c in plan.cuts] == [
        ("host", F(0), F(28, 25)),
        ("host", F(47, 25), F(116, 25)),  # the pause over the cut at 5 s goes too
        ("guest", F(134, 25), F(166, 25)),
        ("guest", F(197, 25), F(10)),
    ]
    assert_sound(plan, cuts, words)


def test_a_shot_left_too_short_goes_to_its_longer_neighbor() -> None:
    cuts = [
        Cut("host", F(0), F(5), "speaker"),
        Cut("guest", F(5), F(8), "speaker"),
        Cut("host", F(8), F(14), "speaker"),
    ]
    # most of the guest's three seconds is silence: one second of it is left
    words = say(("a", 0, 5), ("b", 5, 5.5), ("c", 7.5, 14))
    plan = tight(cuts, words)
    assert {cut.angle for cut in plan.cuts} == {"host"}
    assert_sound(plan, cuts, words)


def test_a_short_shot_keeps_its_angle_where_the_neighbor_has_no_image() -> None:
    cuts = [Cut("host", F(0), F(5), "speaker"), Cut("guest", F(5), F(8), "speaker")]
    words = say(("a", 0, 5), ("b", 5, 5.5), ("c", 7.6, 8))
    coverage = Coverage({"host": [(F(0), F(5))], "guest": [(F(0), F(8))]})
    plan = tight(cuts, words, coverage=coverage)
    assert [cut.angle for cut in plan.cuts] == ["host", "guest", "guest"]


@pytest.mark.parametrize("seed", range(8))
def test_random_talk_keeps_every_rule(seed: int) -> None:
    rng = random.Random(seed)
    angles = ["wide", "host", "guest"]
    cuts: list[Cut] = []
    clock = F(0)
    while clock < 120:
        length = F(rng.randint(50, 300), 25)
        cuts.append(Cut(rng.choice(angles), clock, clock + length, "speaker"))
        clock += length
    end = cuts[-1].end
    merged: list[Cut] = []
    for cut in cuts:  # plan_cuts never gives two shots of one angle in a row
        if merged and merged[-1].angle == cut.angle:
            merged[-1] = Cut(cut.angle, merged[-1].start, cut.end, "speaker")
        else:
            merged.append(cut)
    words: list[SpokenWord] = []
    t = F(rng.randint(0, 30), 10)
    while True:
        t += F(rng.choice([0, 0, 1, 2, 5, 9, 30]), 10)
        length = F(rng.randint(1, 8), 10)
        if t + length > end:
            break
        text = rng.choice(["da", "nu", "deci", "ăă", "bine", "acum"])
        words.append(SpokenWord(text, t, t + length, rng.random() > 0.05))
        t += length
    for remove_fillers in (False, True):
        plan = tight(merged, words, remove_fillers=remove_fillers)
        kept = [w for w in words if not (remove_fillers and w.text == "ăă")]
        assert_sound(plan, merged, kept if remove_fillers else words)
        if not remove_fillers:
            assert_sound(plan, merged, words)


# --- markers ---


def markers(
    cuts: Sequence[Cut],
    words: Sequence[SpokenWord],
    unsure: Sequence[tuple[Fraction, Fraction]] = (),
) -> list[Marker]:
    return plan_markers(
        cuts,
        words,
        unsure,
        fillers=FILLERS,
        marker_words=["deci", "practic", "gen"],
        long_pause=F(2),
        fd=FD,
    )


def test_low_confidence_shots_get_a_check_marker() -> None:
    cuts = [
        Cut("wide", F(0), F(5), "low_confidence", review=True),
        Cut("host", F(5), F(9), "speaker"),
    ]
    assert [(m.kind, m.start) for m in markers(cuts, [])] == [("check", F(0))]


def test_unsure_pauses_get_a_check_marker_as_long_as_the_pause() -> None:
    (marker,) = markers(one_shot(10), [], [(F(1), F(3))])
    assert (marker.kind, marker.start, marker.duration) == ("check", F(1), F(2))


def test_every_filler_and_marker_word_is_marked() -> None:
    words = say(("Deci,", 0, 0.5), ("ăăă", 0.6, 0.9), ("practic", 1, 1.4), ("bine", 1.5, 2))
    found = [(m.kind, m.start, m.note) for m in markers(one_shot(3), words)]
    assert found == [
        ("filler", F(0), "Deci"),
        ("filler", F(3, 5), "ăăă"),
        ("filler", F(1), "practic"),
    ]


def test_marker_words_with_cedilla_still_match() -> None:
    words = say(("şi", 0, 0.5))
    found = plan_markers(
        one_shot(1), words, [], fillers=(), marker_words=["și"], long_pause=F(2), fd=FD
    )
    assert [m.note for m in found] == ["și"]


def test_long_pauses_between_words_are_marked_with_their_length() -> None:
    words = say(("a", 3, 4), ("b", 6.5, 7), ("c", 8, 9))
    found = [(m.kind, m.start, m.duration, m.note) for m in markers(one_shot(20), words)]
    # not the silence before the first word or after the last one
    # 2.5 s is 62.5 frames: half a frame goes up
    assert found == [("pause", F(4), F(63, 25), "Pauză 2,5 s")]


def test_markers_are_on_frames_and_in_order() -> None:
    words = say(("deci", 0.013, 0.5), ("x", 0.6, 1), ("gen", 3.51, 4))
    found = markers([Cut("wide", F(0), F(5), "low_confidence", review=True)], words)
    assert [m.kind for m in found] == ["check", "filler", "pause", "filler"]
    assert all((m.start / FD).denominator == 1 for m in found)
    assert all((m.duration / FD).denominator == 1 and m.duration >= FD for m in found)
    assert [m.start for m in found] == sorted(m.start for m in found)


# --- fillers: someone else's microphone, the language, and the neighbors of a pause ---


def test_a_filler_stays_if_someone_else_is_heard_around_it() -> None:
    """The guest laughs while the host says „ăă”: that moment stays, as it does for any pause."""
    words = say(("deci", 0, 1), ("ăă", 1.4, 1.7), ("bine", 2.1, 3))
    turns = [
        SpeakerTurn(speaker="host", start=F("1.4"), end=F("1.7"), source="mic"),
        SpeakerTurn(speaker="guest", start=F("1.8"), end=F("2.0"), source="mic"),
    ]
    assert tight(one_shot(3), words, turns, remove_fillers=True).removed == []


def test_the_filler_speakers_own_microphone_doesnt_keep_it() -> None:
    words = say(("deci", 0, 1), ("ăă", 1.4, 1.7), ("bine", 2.1, 3))
    own = [SpeakerTurn(speaker="host", start=F("1.4"), end=F("1.7"), source="mic")]
    plan = tight(one_shot(3), words, own, remove_fillers=True)
    assert plan.removed == [(F(28, 25), F(49, 25))]


def test_an_english_filler_goes_with_the_english_list() -> None:
    words = say(("so", 0, 1), ("um,", 1.4, 1.7), ("yes", 2.1, 3))
    assert tight(one_shot(3), words, remove_fillers=True).removed == []  # the Romanian list
    english = tight(one_shot(3), words, remove_fillers=True, fillers=("uh", "um"))
    assert english.removed == [(F(28, 25), F(49, 25))]


def test_the_neighbor_before_a_pause_is_the_word_that_ends_last() -> None:
    """Overlapping speech: the word that starts last before the pause isn't the one ending last."""
    words = say(("lung", 0, 2, False), ("scurt", 0.5, 1), ("după", 4, 5))
    plan = tight(one_shot(5), words)
    assert plan.removed == []  # the long word ends the talk before the pause, and it is guessed
    assert plan.unsure == [(F(2), F(4))]
