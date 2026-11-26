"""The clipper without the LLM: sentences, the numbered transcript, and the rules for its picks."""

from fractions import Fraction

from studio.models import SpeakerTurn
from studio.pipeline.clipper import (
    ClipPick,
    ClipRules,
    Sentence,
    Word,
    numbered_transcript,
    split_sentences,
    validate_picks,
)

F = Fraction
RULES = ClipRules(min_seconds=F(20), max_seconds=F(60), max_count=8, sentence_pause=F(8, 10))


def words(*items: tuple[str, float, float]) -> list[Word]:
    return [Word(text, F(str(start)), F(str(end))) for text, start, end in items]


def turn(speaker: str, start: float, end: float) -> SpeakerTurn:
    return SpeakerTurn(speaker=speaker, start=F(str(start)), end=F(str(end)), source="diarization")


def timeline(*lengths: float) -> list[Sentence]:
    """Sentences one after another, each `length` seconds, 0.5 s apart."""
    result, position = [], F(0)
    for index, length in enumerate(lengths, start=1):
        end = position + F(str(length))
        result.append(Sentence(index, position, end, f"propoziția {index}", "host"))
        position = end + F(1, 2)
    return result


def pick(first: int, last: int, score: int = 5, **extra: object) -> ClipPick:
    return ClipPick(first=first, last=last, title=f"clip {first}", why="bun", score=score, **extra)


# --- sentences ---


def test_a_full_stop_ends_a_sentence_and_a_comma_does_not() -> None:
    found = split_sentences(
        words(("Bună", 0, 0.4), ("ziua,", 0.5, 0.9), ("Adrian.", 1, 1.5), ("Ce", 1.6, 1.8)),
        [],
        F(8, 10),
    )
    assert [s.text for s in found] == ["Bună ziua, Adrian.", "Ce"]
    assert (found[0].start, found[0].end) == (F(0), F(3, 2))


def test_a_long_silence_ends_a_sentence_without_punctuation() -> None:
    """Like ep03 in English: long stretches with no full stop."""
    found = split_sentences(
        words(("so", 0, 0.3), ("hello", 0.4, 0.8), ("my", 2, 2.2), ("friends", 2.3, 2.8)),
        [],
        F(8, 10),
    )
    assert [s.text for s in found] == ["so hello", "my friends"]


def test_a_change_of_speaker_ends_a_sentence() -> None:
    found = split_sentences(
        words(("Da", 0, 0.3), ("sigur", 0.35, 0.7)),
        [turn("host", 0, 0.32), turn("guest", 0.32, 1)],
        F(8, 10),
    )
    assert [(s.text, s.speaker) for s in found] == [("Da", "host"), ("sigur", "guest")]


def test_sentences_are_numbered_from_one_in_order() -> None:
    found = split_sentences(words(("b.", 2, 3), ("a.", 0, 1)), [], F(8, 10))
    assert [(s.index, s.text) for s in found] == [(1, "a."), (2, "b.")]


def test_the_numbered_transcript_has_number_time_and_name() -> None:
    sentences = [
        Sentence(1, F(0), F(2), "Bună ziua.", "speaker_1"),
        Sentence(2, F(61), F(63), "Mulțumesc.", None),
    ]
    text = numbered_transcript(sentences, {"speaker_1": "Gazda"})
    assert text.splitlines() == ["1 [00:00] Gazda: Bună ziua.", "2 [01:01] ?: Mulțumesc."]


# --- the picks ---


def test_a_good_pick_gets_the_times_of_its_sentences() -> None:
    sentences = timeline(10, 10, 10)
    clips, problems = validate_picks([pick(1, 3, punchline=2)], sentences, RULES)
    assert problems == []
    (clip,) = clips
    assert (clip.start, clip.end, clip.punchline, clip.extended) == (F(0), F(31), 2, False)


def test_a_window_a_little_short_grows_by_the_next_sentence() -> None:
    sentences = timeline(10, 5, 10)
    (clip,), _ = validate_picks([pick(1, 2)], sentences, RULES)
    assert (clip.first, clip.last, clip.extended) == (1, 3, True)
    assert clip.duration >= 20


def test_at_the_end_it_grows_by_the_sentence_before() -> None:
    sentences = timeline(10, 10, 5)
    (clip,), _ = validate_picks([pick(3, 3)], sentences, RULES)
    assert (clip.first, clip.last) == (1, 3)


def test_a_window_too_long_is_refused_not_cut() -> None:
    clips, problems = validate_picks([pick(1, 3)], timeline(30, 30, 30), RULES)
    assert clips == []
    assert "peste 60" in problems[0]


def test_a_window_that_cant_reach_the_minimum_is_refused() -> None:
    clips, problems = validate_picks([pick(1, 1)], timeline(5), RULES)
    assert clips == [] and "sub 20" in problems[0]


def test_sentences_that_dont_exist_are_refused() -> None:
    clips, problems = validate_picks([pick(2, 9), pick(3, 2)], timeline(25, 25, 25), RULES)
    assert clips == [] and len(problems) == 2
    assert all("nu există" in problem for problem in problems)


def test_the_better_score_keeps_its_place_when_two_overlap() -> None:
    sentences = timeline(25, 25, 25)
    clips, problems = validate_picks([pick(1, 2, score=4), pick(2, 3, score=9)], sentences, RULES)
    assert [(c.first, c.last) for c in clips] == [(2, 3)]
    assert "suprapune" in problems[0]


def test_at_most_max_count_clips_best_first_then_in_time_order() -> None:
    sentences = timeline(*([25] * 6))
    rules = ClipRules(F(20), F(60), max_count=2, sentence_pause=F(8, 10))
    picks = [pick(i, i, score=i) for i in range(1, 7)]
    clips, problems = validate_picks(picks, sentences, rules)
    assert [c.first for c in clips] == [5, 6]  # the two best, in time order
    assert len(problems) == 4


def test_a_punchline_outside_the_clip_is_dropped() -> None:
    (clip,), _ = validate_picks([pick(1, 1, punchline=3)], timeline(25, 25, 25), RULES)
    assert clip.punchline is None
