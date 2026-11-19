"""captioner: pure functions on hand-written words, then the step on the job's files.

The speakers come from every strategy in the setup matrix (docs/SETUP_DETECTION.md §8): separate
microphones, diarization, hybrid, and nobody known.
"""

import json
import random
from collections.abc import Sequence
from fractions import Fraction
from itertools import pairwise
from pathlib import Path

import pytest

from studio.approvals import Approvals
from studio.config import EpisodeConfig, StudioConfig
from studio.events import EventBus
from studio.fsutil import write_model
from studio.models import (
    CaptionsFile,
    SpeakersFile,
    SpeakerStrategy,
    SpeakerTurn,
    Transcript,
    TranscriptSegment,
    TranscriptWord,
)
from studio.orchestrator import JobFailed, run_single_step
from studio.pipeline.base import JobContext
from studio.pipeline.captions import (
    SRT_PATH,
    CaptionsStep,
    Replacement,
    Word,
    apply_glossary,
    apply_replacements,
    assign_speakers,
    group_cards,
    normalize_diacritics,
    remove_fillers,
    srt_time,
    timeline_words,
    to_srt,
)
from studio.presets import SubtitlePreset, load_preset, presets_dir

REPO_ROOT = Path(__file__).resolve().parents[2]
PRESETS = presets_dir(REPO_ROOT)
F = Fraction


def words(*items: tuple[str, float, float] | str, speaker: str | None = None) -> list[Word]:
    """Words from (text, start, end), or just text: then 0.5 s each, one after the other."""
    result = []
    clock = F(0)
    for item in items:
        if isinstance(item, str):
            text, start, end = item, clock, clock + F(1, 2)
        else:
            text, start, end = item[0], F(str(item[1])), F(str(item[2]))
        result.append(Word(text, start, end, speaker))
        clock = end
    return result


def texts(items: Sequence[Word]) -> list[str]:
    return [item.text for item in items]


def preset(**overrides: object) -> SubtitlePreset:
    fields = {
        "name": "test",
        "font": "Inter",
        "font_size": 60,
        "text_color": "#FFFFFF",
        "active_color": "#FFD400",
        "outline_color": "#000000",
        "words_per_card": 3,
        "max_chars_per_line": 20,
        "max_lines": 2,
    }
    return SubtitlePreset.model_validate(fields | overrides)


def turn(speaker: str, start: float, end: float, source: str = "mic") -> SpeakerTurn:
    return SpeakerTurn(speaker=speaker, start=F(str(start)), end=F(str(end)), source=source)


# --- diacritics ---


def test_cedilla_becomes_comma_below() -> None:
    assert normalize_diacritics("şi ţară, Ştefan, Ţepeş") == "și țară, Ștefan, Țepeș"


def test_correct_diacritics_stay_as_they_are() -> None:
    assert normalize_diacritics("ăâîșțĂÂÎȘȚ") == "ăâîșțĂÂÎȘȚ"


# --- fillers ---


def test_fillers_are_removed_even_stretched_or_with_punctuation() -> None:
    fillers = ["ăă", "ăăm", "îî", "mm", "hmm"]
    kept = remove_fillers(
        words("Ăăă,", "deci", "mmm", "mama", "ăla", "îîî", "hm", "Hmmm."), fillers
    )
    assert texts(kept) == ["deci", "mama", "ăla", "hm."]


def test_the_punctuation_of_a_filler_goes_to_the_word_before() -> None:
    fillers = ["ăă"]
    assert texts(remove_fillers(words("deci", "ăă,", "bine"), fillers)) == ["deci,", "bine"]
    assert texts(remove_fillers(words("gata.", "Ăă,", "acum"), fillers)) == ["gata.", "acum"]
    assert texts(remove_fillers(words("deci", "ăă", "bine"), fillers)) == ["deci", "bine"]


def test_a_card_still_ends_where_a_filler_had_punctuation() -> None:
    spoken = remove_fillers(words("deci", "ăă,", "bine", "așa"), ["ăă"])
    cards, _ = group_cards(spoken, preset(), F(3, 10))
    assert [c.lines for c in cards] == [["deci,"], ["bine așa"]]


def test_no_fillers_means_nothing_removed() -> None:
    assert texts(remove_fillers(words("ăă", "da"), [])) == ["ăă", "da"]


# --- glossary ---


def test_glossary_joins_the_words_a_term_was_heard_as() -> None:
    result = apply_glossary(words(("zo", 1, 1.2), ("med,", 1.3, 1.6), ("da", 2, 2.2)), ["Zomed"])
    assert texts(result) == ["Zomed,", "da"]
    assert (result[0].start, result[0].end) == (F(1), F(16, 10))


def test_glossary_fixes_the_case_of_a_close_spelling() -> None:
    assert texts(apply_glossary(words("zommed", "„zomed”"), ["Zomed"])) == ["Zomed", "„Zomed”"]


def test_short_terms_must_match_exactly() -> None:
    assert texts(apply_glossary(words("lsac", "las", "lsak"), ["LSAC"])) == ["LSAC", "las", "lsak"]


def test_a_term_of_two_words_stays_one_unit() -> None:
    result = apply_glossary(words("în", "final", "cut", "pro"), ["Final Cut"])
    assert texts(result) == ["în", "Final Cut", "pro"]


def test_glossary_does_not_swallow_a_neighbouring_word() -> None:
    assert texts(apply_glossary(words("zomed", "e", "bun"), ["Zomed"])) == ["Zomed", "e", "bun"]


def test_glossary_never_joins_over_punctuation() -> None:
    assert texts(apply_glossary(words("zo.", "med"), ["Zomed"])) == ["zo.", "med"]


def test_glossary_compares_without_diacritics() -> None:
    assert texts(apply_glossary(words("stefan"), ["Ştefan"])) == ["Ștefan"]


def test_ordinary_words_are_not_mistaken_for_terms() -> None:
    sentence = words("finalul", "e", "cu", "medicii", "și", "zona")
    assert texts(apply_glossary(sentence, ["Final Cut", "Zomed"])) == texts(sentence)


def test_an_empty_glossary_changes_nothing() -> None:
    sentence = words("zo", "med")
    assert apply_glossary(sentence, []) == sentence
    assert apply_glossary(sentence, ["  "]) == sentence


# --- LLM proofreading ---


def test_replacements_change_the_text_and_never_the_times() -> None:
    before = words("sa", "mergem", "acasa")
    after, refused = apply_replacements(
        before, [Replacement(index=0, nou="Să"), Replacement(index=2, nou="acasă.")]
    )
    assert refused == []
    assert texts(after) == ["Să", "mergem", "acasă."]
    assert [(w.start, w.end) for w in after] == [(w.start, w.end) for w in before]


@pytest.mark.parametrize(
    "replacement",
    [
        Replacement(index=3, nou="x"),
        Replacement(index=-1, nou="x"),
        Replacement(index=0, nou="   "),
        Replacement(index=0, nou="nu știu"),  # one word would become two
    ],
)
def test_replacements_that_change_the_words_are_refused(replacement: Replacement) -> None:
    before = words("nuștiu", "ce", "zic")
    after, refused = apply_replacements(before, [replacement])
    assert after == before
    assert len(refused) == 1


def test_a_term_of_two_words_must_stay_two_words() -> None:
    before = [Word("Final Cut", F(0), F(1))]
    after, refused = apply_replacements(before, [Replacement(index=0, nou="FinalCut")])
    assert after == before and len(refused) == 1
    after, refused = apply_replacements(before, [Replacement(index=0, nou="Final Cut,")])
    assert texts(after) == ["Final Cut,"] and refused == []


def test_a_word_corrected_twice_keeps_the_first_correction() -> None:
    after, refused = apply_replacements(
        words("sa"), [Replacement(index=0, nou="să"), Replacement(index=0, nou="ca")]
    )
    assert texts(after) == ["să"] and len(refused) == 1


def test_replacements_get_the_diacritics_normalized() -> None:
    after, _ = apply_replacements(words("si"), [Replacement(index=0, nou="şi")])
    assert texts(after) == ["și"]


# --- word times from transcript.json ---


def raw(*items: tuple[str, float, float]) -> Transcript:
    return transcript(*items)


def test_words_keep_their_times_when_they_are_clean() -> None:
    result, fixed = timeline_words(raw(("şi", 0, 0.5), ("apoi", 0.5, 1)))
    assert [(w.text, w.start, w.end) for w in result] == [
        ("și", F(0), F(1, 2)),
        ("apoi", F(1, 2), F(1)),
    ]
    assert fixed == 0


def test_an_overlapping_word_starts_where_the_previous_ends() -> None:
    result, fixed = timeline_words(raw(("a", 0, 0.5), ("b", 0.4, 0.9)))
    assert [(w.start, w.end) for w in result] == [(F(0), F(1, 2)), (F(1, 2), F(9, 10))]
    assert fixed == 1


def test_a_word_without_duration_joins_the_previous_one() -> None:
    result, fixed = timeline_words(raw(("da", 0, 0.3), ("da", 0.3, 0.3), ("nu", 0.5, 0.8)))
    assert texts(result) == ["da da", "nu"]
    assert result[0].end == F(3, 10)
    assert fixed == 1


def test_a_first_word_without_duration_gets_a_millisecond() -> None:
    result, fixed = timeline_words(raw(("da", 1, 1), ("nu", 1.5, 1.8)))
    assert [(w.start, w.end) for w in result] == [(F(1), F(1001, 1000)), (F(3, 2), F(9, 5))]
    assert fixed == 1


def test_words_are_put_in_order_across_segments() -> None:
    late = TranscriptSegment(
        start=F(2), end=F(3), text="b", words=[TranscriptWord(text="b", start=F(2), end=F(3))]
    )
    early = TranscriptSegment(
        start=F(0), end=F(1), text="a", words=[TranscriptWord(text="a", start=F(0), end=F(1))]
    )
    result, _ = timeline_words(Transcript(language="ro", model="test", segments=[late, early]))
    assert texts(result) == ["a", "b"]


def test_words_of_only_spaces_are_left_out() -> None:
    result, _ = timeline_words(raw((" ", 0, 0.5), ("a", 0.5, 1)))
    assert texts(result) == ["a"]


# --- speakers ---


def test_each_word_goes_to_the_turn_it_overlaps_most() -> None:
    sentence = words(("a", 0, 1), ("b", 1, 2), ("c", 2.8, 3.4))
    turns = [turn("host", 0, 1.4), turn("guest", 1.4, 4)]
    result = assign_speakers(sentence, turns)
    assert [w.speaker for w in result] == ["host", "guest", "guest"]


def test_a_short_yes_inside_a_long_turn_belongs_to_whoever_interrupted() -> None:
    sentence = words(("mult", 1, 2), ("da", 5, 5.3), ("text", 7, 8))
    turns = [turn("host", 0, 10), turn("guest", 4.9, 5.4)]
    assert [w.speaker for w in assign_speakers(sentence, turns)] == ["host", "guest", "host"]


def test_a_word_just_outside_the_turns_goes_to_the_nearest_one() -> None:
    sentence = words(("a", 2.2, 2.5), ("b", 10, 10.5))
    turns = [turn("host", 0, 2), turn("guest", 2.9, 4)]
    assert [w.speaker for w in assign_speakers(sentence, turns)] == ["host", None]


def test_without_turns_nobody_speaks() -> None:
    assert [w.speaker for w in assign_speakers(words("a", "b"), [])] == [None, None]


# --- cards ---


def test_a_card_holds_at_most_words_per_card() -> None:
    cards, _ = group_cards(words("a", "b", "c", "d", "e"), preset(words_per_card=2), F(3, 10))
    assert [c.lines for c in cards] == [["a b"], ["c d"], ["e"]]


def test_a_pause_starts_a_new_card() -> None:
    sentence = words(("a", 0, 0.5), ("b", 0.6, 1), ("c", 1.4, 2))
    cards, _ = group_cards(sentence, preset(), F(3, 10))
    assert [c.lines for c in cards] == [["a b"], ["c"]]


def test_punctuation_ends_a_card() -> None:
    cards, _ = group_cards(words("da,", "sigur.”", "Hai", "acum"), preset(), F(3, 10))
    assert [c.lines for c in cards] == [["da,"], ["sigur.”"], ["Hai acum"]]


def test_a_card_never_crosses_a_change_of_speaker() -> None:
    sentence = words("a", "b") + [Word("c", F(1), F(3, 2), "guest")]
    sentence = [Word(w.text, w.start, w.end, w.speaker or "host") for w in sentence]
    cards, _ = group_cards(sentence, preset(), F(3, 10))
    assert [(c.speaker, c.lines) for c in cards] == [("host", ["a b"]), ("guest", ["c"])]


def test_words_wrap_to_a_second_line_and_then_to_a_new_card() -> None:
    sentence = words("unu", "doisprezece", "trei", "patrusprezece")
    cards, _ = group_cards(sentence, preset(words_per_card=4, max_chars_per_line=13), F(3, 10))
    assert [c.lines for c in cards] == [["unu", "doisprezece"], ["trei", "patrusprezece"]]
    assert [w.line for w in cards[0].words] == [0, 1]


def test_a_word_too_long_for_a_line_gets_a_card_of_its_own() -> None:
    sentence = words("da", "neîndemânatic", "nu")
    cards, too_long = group_cards(sentence, preset(max_chars_per_line=8), F(3, 10))
    assert [c.lines for c in cards] == [["da"], ["neîndemânatic"], ["nu"]]
    assert too_long == ["neîndemânatic"]


def test_cards_last_from_their_first_word_to_their_last() -> None:
    cards, _ = group_cards(words(("a", 1, 1.2), ("b", 1.3, 1.9)), preset(), F(3, 10))
    assert (cards[0].start, cards[0].end) == (F(1), F(19, 10))


@pytest.mark.parametrize("name", ["bold-pop", "clean", "karaoke"])
@pytest.mark.parametrize("seed", range(5))
def test_random_speech_keeps_every_rule(name: str, seed: int) -> None:
    style = load_preset(name, PRESETS)
    rng = random.Random(seed)
    vocabulary = [
        "da",
        "nu",
        "deci,",
        "practic",
        "neapărat",
        "foarte",
        "bine.",
        "ce?",
        "și",
        "LSAC",
    ]
    vocabulary.append("antiinflamatoriilor")  # longer than some presets' lines
    sentence: list[Word] = []
    clock = F(0)
    speaker = "host"
    for _ in range(300):
        clock += F(rng.choice([0, 0, 1, 2, 5]), 10)  # sometimes a pause
        length = F(rng.randint(1, 6), 10)
        if rng.random() < 0.1:
            speaker = "guest" if speaker == "host" else "host"
        sentence.append(Word(rng.choice(vocabulary), clock, clock + length, speaker))
        clock += length
    cards, too_long = group_cards(sentence, style, F(3, 10))

    on_cards = [(w.text, w.start, w.end) for card in cards for w in card.words]
    assert on_cards == [(w.text, w.start, w.end) for w in sentence]
    for card in cards:
        assert len(card.words) <= style.words_per_card
        assert len(card.lines) <= style.max_lines
        assert all(len(line) <= style.max_chars_per_line or line in too_long for line in card.lines)
        speakers = {w.speaker for w in sentence if card.start <= w.start < card.end}
        assert speakers == {card.speaker}
    assert all(a.end <= b.start for a, b in pairwise(cards))


# --- SRT ---


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (F(0), "00:00:00,000"),
        (F(1, 3), "00:00:00,333"),
        (F(2, 3), "00:00:00,667"),
        (F(1, 2000), "00:00:00,001"),  # exactly half a millisecond goes up
        (F(3723, 1) + F(1, 4), "01:02:03,250"),
    ],
)
def test_srt_times(value: Fraction, expected: str) -> None:
    assert srt_time(value) == expected


def test_srt_numbers_the_cards_and_keeps_their_lines() -> None:
    cards, _ = group_cards(
        words(("Bună", 1, 1.5), ("ziua,", 1.5, 2), ("dragii", 2.1, 2.5), ("mei", 2.5, 3)),
        preset(words_per_card=2, max_chars_per_line=6),
        F(3, 10),
    )
    assert to_srt(cards) == (
        "1\n00:00:01,000 --> 00:00:02,000\nBună\nziua,\n"
        "\n"
        "2\n00:00:02,100 --> 00:00:03,000\ndragii\nmei\n"
    )


def test_no_cards_make_an_empty_srt() -> None:
    assert to_srt([]) == ""


# --- the step ---


class FakeProofreader:
    def __init__(self, replacements: list[Replacement]) -> None:
        self.replacements = replacements
        self.seen: list[list[str]] = []

    def __call__(self, words: Sequence[str]) -> list[Replacement]:
        self.seen.append(list(words))
        return self.replacements


def transcript(*items: tuple[str, float, float], model: str | None = "test") -> Transcript:
    spoken = [TranscriptWord(text=t, start=F(str(s)), end=F(str(e))) for t, s, e in items]
    if not spoken:
        return Transcript(language="ro", model=model)
    segment = TranscriptSegment(
        start=spoken[0].start,
        end=spoken[-1].end,
        text=" ".join(w.text for w in spoken),
        words=spoken,
    )
    return Transcript(language="ro", model=model, segments=[segment])


DIALOGUE = (
    ("Bună", 0, 0.4),
    ("ziua,", 0.4, 0.9),
    ("ăă", 1.0, 1.3),
    ("zo", 1.4, 1.6),
    ("med", 1.6, 1.9),
    ("e", 1.9, 2.0),
    ("aici.", 2.0, 2.5),
    ("Da,", 3.0, 3.3),
    ("ştiu.", 3.3, 3.8),
)
# Who says what, as each strategy would have found it.
STRATEGY_TURNS: dict[SpeakerStrategy, list[SpeakerTurn]] = {
    "mics": [turn("host", 0, 2.7), turn("guest", 2.9, 4)],
    "diarization": [turn("host", 0, 2.6, "diarization"), turn("guest", 2.8, 4, "diarization")],
    "hybrid": [turn("host", 0, 2.7), turn("guest", 2.8, 4, "diarization")],
    "none": [],
}


class Job:
    def __init__(self, ctx: JobContext) -> None:
        self.ctx = ctx

    @property
    def captions(self) -> CaptionsFile:
        return CaptionsFile.model_validate_json(self._read("captions.json"))

    @property
    def srt(self) -> str:
        return self._read(SRT_PATH)

    @property
    def report(self) -> str:
        return self._read("out/report.md")

    def messages(self, type_: str) -> list[str]:
        lines = self._read("events.jsonl").splitlines()
        return [e["message"] for e in map(json.loads, lines) if e["type"] == type_]

    def _read(self, name: str) -> str:
        return (self.ctx.work_dir / name).read_text(encoding="utf-8")


def run_step(
    work_dir: Path,
    spoken: Transcript,
    turns: list[SpeakerTurn],
    strategy: SpeakerStrategy = "mics",
    *,
    episode: EpisodeConfig | None = None,
    config: StudioConfig | None = None,
    proofreader: FakeProofreader | None = None,
    presets: Path = PRESETS,
) -> Job:
    write_model(work_dir / "transcript.json", spoken)
    write_model(
        work_dir / "speakers.json",
        SpeakersFile(strategy=strategy, duration=F(10), turns=turns),
    )
    bus = EventBus.for_file("ep", work_dir / "events.jsonl")
    config = config or StudioConfig()
    ctx = JobContext(
        job_id="ep",
        work_dir=work_dir,
        source=work_dir,
        episode=episode or EpisodeConfig(glossary=["Zomed"]),
        config=config,
        emit=bus.emit,
        ask=Approvals(work_dir, bus, config, yes=True).ask,
    )
    step = CaptionsStep(proofreader=proofreader, presets=presets)
    run_single_step(ctx, [step], "captions", force=True)
    return Job(ctx)


@pytest.mark.parametrize("strategy", list(STRATEGY_TURNS))
def test_every_strategy_gives_cards_with_every_word_but_the_fillers(
    tmp_path: Path, strategy: SpeakerStrategy, read_valid_events
) -> None:
    job = run_step(tmp_path, transcript(*DIALOGUE), STRATEGY_TURNS[strategy], strategy)
    cards = job.captions.cards
    shown = [w.text for card in cards for w in card.words]
    assert shown == ["Bună", "ziua,", "Zomed", "e", "aici.", "Da,", "știu."]
    read_valid_events(tmp_path / "events.jsonl")
    if strategy == "none":
        assert {card.speaker for card in cards} == {None}
        assert any("cine vorbește" in m for m in job.messages("warning"))
        assert "cine vorbește" in job.report
    else:
        assert [card.speaker for card in cards] == ["host", "host", "guest", "guest"]
        assert job.messages("warning") == []


def test_the_step_writes_the_srt_and_names_the_preset(tmp_path: Path) -> None:
    job = run_step(tmp_path, transcript(*DIALOGUE), STRATEGY_TURNS["mics"])
    assert job.captions.preset == StudioConfig().subtitles.default_preset
    assert job.srt.startswith("1\n00:00:00,000 --> 00:00:00,900\n")
    assert "știu." in job.srt and "ăă" not in job.srt


def test_the_episode_preset_wins(tmp_path: Path) -> None:
    episode = EpisodeConfig(subtitle_preset="clean")
    job = run_step(tmp_path, transcript(*DIALOGUE), STRATEGY_TURNS["mics"], episode=episode)
    assert job.captions.preset == "clean"


def test_an_unknown_preset_falls_back_to_the_default_with_a_warning(tmp_path: Path) -> None:
    episode = EpisodeConfig(subtitle_preset="nu-exista")
    job = run_step(tmp_path, transcript(*DIALOGUE), STRATEGY_TURNS["mics"], episode=episode)
    assert job.captions.preset == "bold-pop"
    assert any("nu-exista" in m for m in job.messages("warning"))


def test_proofreading_asked_for_but_not_available_is_a_warning(tmp_path: Path) -> None:
    config = StudioConfig()
    config.subtitles.llm_proofread = True
    job = run_step(tmp_path, transcript(*DIALOGUE), STRATEGY_TURNS["mics"], config=config)
    assert any("Corectura cu LLM" in m for m in job.messages("warning"))
    assert "Corectura cu LLM" in job.report


def test_proofreading_applies_only_the_corrections_that_keep_the_words(tmp_path: Path) -> None:
    config = StudioConfig()
    config.subtitles.llm_proofread = True
    proofreader = FakeProofreader(
        [Replacement(index=5, nou="este"), Replacement(index=0, nou="Bună ziua")]
    )
    spoken = transcript(*DIALOGUE)
    job = run_step(tmp_path, spoken, STRATEGY_TURNS["mics"], config=config, proofreader=proofreader)
    # It sees the words after the glossary, with the fillers still in, the times never.
    assert proofreader.seen == [["Bună", "ziua,", "ăă", "Zomed", "e", "aici.", "Da,", "știu."]]
    shown = [w.text for card in job.captions.cards for w in card.words]
    assert shown == ["Bună", "ziua,", "Zomed", "e", "este", "Da,", "știu."]  # index 5 was "aici."
    assert job.messages("warning") == []
    assert any("1 corecturi respinse" in m for m in job.messages("log"))


def test_an_empty_transcript_gives_empty_captions_and_a_warning(tmp_path: Path) -> None:
    job = run_step(tmp_path, transcript(), STRATEGY_TURNS["mics"])
    assert job.captions.cards == []
    assert job.srt == ""
    assert any("n-are cuvinte" in m for m in job.messages("warning"))


def test_no_transcript_at_all_is_not_warned_twice(tmp_path: Path) -> None:
    # transcribe already warned why there is no transcript (no model, no `ml` extra)
    job = run_step(tmp_path, transcript(model=None), STRATEGY_TURNS["mics"])
    assert job.captions.cards == []
    assert job.messages("warning") == []
    assert any("Nu există transcript" in m for m in job.messages("log"))


def test_overlapping_and_instant_words_are_fixed_in_the_step(tmp_path: Path) -> None:
    spoken = transcript(("Bună", 0, 0.5), ("ziua", 0.4, 0.9), ("da", 0.9, 0.9), ("acum", 1, 1.4))
    job = run_step(tmp_path, spoken, STRATEGY_TURNS["mics"])
    words = [w for card in job.captions.cards for w in card.words]
    assert [w.text for w in words] == ["Bună", "ziua da", "acum"]
    assert any("2 cuvinte" in m for m in job.messages("log"))


def test_a_word_too_long_is_reported(tmp_path: Path) -> None:
    spoken = transcript(("Antiinflamatoriilor-suprarealist", 0, 1), ("da", 1, 1.5))
    job = run_step(tmp_path, spoken, STRATEGY_TURNS["mics"])
    assert any("Prea lungi" in m for m in job.messages("warning"))


def test_a_broken_preset_file_stops_the_step_instead_of_falling_back(tmp_path: Path) -> None:
    presets = tmp_path / "presets"
    presets.mkdir()
    for name in ("bold-pop", "clean"):
        (presets / f"{name}.toml").write_text((PRESETS / f"{name}.toml").read_text("utf-8"))
    (presets / "clean.toml").write_text('name = "clean"\nfont_size = "big"\n', "utf-8")
    work = tmp_path / "work"
    with pytest.raises(JobFailed):
        run_step(
            work,
            transcript(*DIALOGUE),
            STRATEGY_TURNS["mics"],
            episode=EpisodeConfig(subtitle_preset="clean"),
            presets=presets,
        )
    assert not (work / "captions.json").exists()


def test_a_missing_default_preset_stops_the_step(tmp_path: Path) -> None:
    empty = tmp_path / "presets"
    empty.mkdir()
    with pytest.raises(JobFailed):
        run_step(tmp_path / "work", transcript(*DIALOGUE), STRATEGY_TURNS["mics"], presets=empty)
