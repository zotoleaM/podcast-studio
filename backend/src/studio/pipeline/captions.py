"""The captioner agent: from transcript.json and speakers.json to captions.json and the .srt.

The pure functions come first, in the order the step applies them: diacritics, glossary, LLM
proofreading, fillers, speakers, cards, SRT. The times of the words never change. Only their text
does, and a glossary term may join a few words into one, from the start of the first to the end of
the last. The .ass files come later, per short, in ass.py.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from fractions import Fraction
from math import floor
from pathlib import Path
from typing import Protocol

from studio.config import find_root
from studio.fsutil import atomic_write_text, write_model
from studio.models import (
    AgentId,
    CaptionCard,
    CaptionsFile,
    CaptionWord,
    SpeakersFile,
    SpeakerTurn,
    StrictModel,
    Transcript,
)
from studio.pipeline.base import JobContext, Step
from studio.presets import SubtitlePreset, choose_preset_name, load_preset, presets_dir

SRT_PATH = "out/captions.srt"

DIACRITICS = str.maketrans({"ş": "ș", "ţ": "ț", "Ş": "Ș", "Ţ": "Ț"})
# A card ends after a word that ends with one of these (closing quotes aside).
BREAK_PUNCTUATION = ".,!?;:…"
CLOSING = "\"'”“»)]"
# Stripped from both ends of a word to compare it with a filler or a glossary term.
EDGES = "\"'„”“«»()[]-–—" + BREAK_PUNCTUATION

GLOSSARY_THRESHOLD = 0.85
GLOSSARY_EXACT_UP_TO = 4  # a term this short (in letters) must match exactly: "LSAC", not "las"
GLOSSARY_MAX_WINDOW = 3  # how many transcript words one term may be heard as: "zo med" → "Zomed"
MIN_WORD = Fraction(1, 1000)  # transcript times are to the millisecond
NEAREST_TURN = Fraction(1)  # a word just outside every turn still goes to the nearest one
WORDS_IN_A_MESSAGE = 3


@dataclass(frozen=True)
class Word:
    text: str
    start: Fraction
    end: Fraction
    speaker: str | None = None


class Replacement(StrictModel):
    """One correction from the LLM: the word at `index` gets the text `nou` ("new")."""

    index: int
    nou: str


class Proofreader(Protocol):
    """Gets the text of every word and returns only the corrections."""

    def __call__(self, words: Sequence[str]) -> list[Replacement]: ...


def load_proofreader() -> Proofreader | None:
    """No backend yet: the LLM proofreader comes with llm.py (milestone 3)."""
    return None


# --- text ---


def normalize_diacritics(text: str) -> str:
    """ş ţ with a cedilla → ș ț with a comma below, as Romanian is written."""
    return text.translate(DIACRITICS)


def ends_with_a_break(text: str) -> bool:
    """True for "bine," or "bine.”": punctuation at the end, closing quotes aside."""
    last = text.rstrip(CLOSING)[-1:]
    return bool(last) and last in BREAK_PUNCTUATION


def core(text: str) -> str:
    """The word without the punctuation and quotes around it."""
    return text.strip(EDGES)


def fold(text: str) -> str:
    """For comparing only: lowercase, no diacritics, no spaces."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch) and not ch.isspace())


def _filler_pattern(filler: str) -> re.Pattern[str]:
    # "ăă" also catches "ăăăă": every letter may be stretched.
    return re.compile("".join(f"{re.escape(ch)}+" for ch in filler.lower()))


def remove_fillers(words: Sequence[Word], fillers: Sequence[str]) -> list[Word]:
    """The fillers stay in the transcript (and get markers); they don't get subtitles.

    The punctuation after a filler ("deci ăă, bine") goes to the word before it, so the card still
    ends there; unless that word already ends with punctuation of its own.
    """
    patterns = [_filler_pattern(normalize_diacritics(filler)) for filler in fillers if filler]
    kept: list[Word] = []
    for word in words:
        if not any(pattern.fullmatch(core(word.text).lower()) for pattern in patterns):
            kept.append(word)
            continue
        marks = "".join(ch for ch in word.text.rstrip(CLOSING) if ch in BREAK_PUNCTUATION)
        if marks and kept and not ends_with_a_break(kept[-1].text):
            kept[-1] = replace(kept[-1], text=kept[-1].text + marks[-1])
    return kept


def apply_glossary(words: Sequence[Word], terms: Sequence[str]) -> list[Word]:
    """Replace what sounds like a glossary term, over 1 to GLOSSARY_MAX_WINDOW words."""
    prepared = [(term, fold(term)) for term in (normalize_diacritics(t.strip()) for t in terms)]
    prepared = [(term, key) for term, key in prepared if key]
    if not prepared:
        return list(words)
    result: list[Word] = []
    index = 0
    while index < len(words):
        match = _glossary_match(words, index, prepared)
        if match is None:
            result.append(words[index])
            index += 1
            continue
        size, term = match
        first, last = words[index], words[index + size - 1]
        lead = first.text[: len(first.text) - len(first.text.lstrip(EDGES))]
        trail = last.text[len(last.text.rstrip(EDGES)) :]
        result.append(Word(f"{lead}{term}{trail}", first.start, last.end, first.speaker))
        index += size
    return result


def _glossary_match(
    words: Sequence[Word], index: int, terms: Sequence[tuple[str, str]]
) -> tuple[int, str] | None:
    best: tuple[float, int, str] | None = None
    for size in range(1, min(GLOSSARY_MAX_WINDOW, len(words) - index) + 1):
        window = words[index : index + size]
        # Never join over punctuation: "zo. Med" are two things said.
        if any(ends_with_a_break(word.text) for word in window[:-1]):
            break
        heard = fold("".join(core(word.text) for word in window))
        if not heard:
            continue
        for term, key in terms:
            score = _similarity(heard, key)
            if score is not None and (best is None or score > best[0]):
                best = (score, size, term)
    return None if best is None else (best[1], best[2])


def _similarity(heard: str, key: str) -> float | None:
    if len(key) <= GLOSSARY_EXACT_UP_TO:
        return 1.0 if heard == key else None
    if abs(len(heard) - len(key)) > max(1, len(key) // 5):
        return None
    score = SequenceMatcher(None, heard, key).ratio()
    return score if score >= GLOSSARY_THRESHOLD else None


def apply_replacements(
    words: Sequence[Word], replacements: Sequence[Replacement]
) -> tuple[list[Word], list[str]]:
    """Apply the LLM's corrections that keep the words as they are: same count, same times.

    Returns the new words and why each refused correction was refused.
    """
    result = list(words)
    refused: list[str] = []
    seen: set[int] = set()
    for item in replacements:
        new = normalize_diacritics(item.nou.strip())
        if not 0 <= item.index < len(result):
            refused.append(f"index {item.index} is out of range")
        elif item.index in seen:
            refused.append(f"index {item.index} is corrected twice")
        elif not new:
            refused.append(f"index {item.index} would become empty")
        elif len(new.split()) != len(result[item.index].text.split()):
            refused.append(f"index {item.index} would change the number of words: {new!r}")
        else:
            seen.add(item.index)
            result[item.index] = replace(result[item.index], text=new)
    return result, refused


def timeline_words(transcript: Transcript) -> tuple[list[Word], int]:
    """The words in order, each lasting some time and none running into the next.

    transcript.json allows a word with no duration and small overlaps: alignment gives such times.
    A word that starts before the previous one ends starts where it ends; a word left with no
    duration joins the previous one ("da da"). Returns the words and how many had to be fixed.
    """
    spoken = sorted(
        (word for segment in transcript.segments for word in segment.words),
        key=lambda word: word.start,
    )
    result: list[Word] = []
    fixed = 0
    for item in spoken:
        text = normalize_diacritics(item.text.strip())
        if not text:
            continue
        start, end = item.start, item.end
        moved = bool(result) and start < result[-1].end
        if moved:
            start = result[-1].end
        if end <= start and result:
            last = result[-1]
            result[-1] = replace(last, text=f"{last.text} {text}")
            fixed += 1
            continue
        end = max(end, start + MIN_WORD)
        fixed += int(moved or end != item.end)
        result.append(Word(text, start, end))
    return result, fixed


# --- speakers ---


def assign_speakers(words: Sequence[Word], turns: Sequence[SpeakerTurn]) -> list[Word]:
    """Each word goes to the turn it overlaps most; a tie goes to the turn that started last.

    A short "da" ("yes") inside someone else's long turn is the interruption, so it wins the tie.
    A word outside every turn goes to the nearest one, up to NEAREST_TURN away; else to nobody.
    """
    ordered = sorted(turns, key=lambda turn: (turn.start, turn.end))
    active: list[SpeakerTurn] = []
    upcoming = 0
    result: list[Word] = []
    for word in words:
        while upcoming < len(ordered) and ordered[upcoming].start < word.end + NEAREST_TURN:
            active.append(ordered[upcoming])
            upcoming += 1
        active = [turn for turn in active if turn.end > word.start - NEAREST_TURN]
        result.append(replace(word, speaker=_speaker_of(word, active)))
    return result


def _speaker_of(word: Word, turns: Sequence[SpeakerTurn]) -> str | None:
    best: tuple[Fraction, Fraction, str] | None = None
    for turn in turns:
        overlap = min(word.end, turn.end) - max(word.start, turn.start)
        # Overlapping turns rank by overlap; the others by how close they are (a negative overlap).
        key = (overlap, turn.start, turn.speaker)
        if best is None or key[:2] > best[:2]:
            best = key
    return None if best is None else best[2]


# --- cards ---


def group_cards(
    words: Sequence[Word], preset: SubtitlePreset, pause_split: Fraction
) -> tuple[list[CaptionCard], list[str]]:
    """Group the words into cards and lines, by the preset's limits.

    A card ends at `words_per_card`, at a pause over `pause_split`, after punctuation, at a change
    of speaker, and before it would need more than `max_lines` lines of `max_chars_per_line`.
    Returns the cards and the words too long for a line, which get a card of their own anyway.
    """
    cards: list[CaptionCard] = []
    too_long: list[str] = []
    current: list[Word] = []

    def flush() -> None:
        lines = _layout(current, preset)
        if lines is None:  # only a lone word can get here
            too_long.append(current[0].text)
            lines = [0]
        cards.append(_card(current, lines))
        current.clear()

    for word in words:
        if current and (
            _ends_card(current, word, preset, pause_split)
            or (_layout([*current, word], preset) is None)
        ):
            flush()
        current.append(word)
    if current:
        flush()
    return cards, too_long


def _ends_card(
    current: Sequence[Word], word: Word, preset: SubtitlePreset, pause_split: Fraction
) -> bool:
    last = current[-1]
    return (
        len(current) >= preset.words_per_card
        or word.start - last.end > pause_split
        or ends_with_a_break(last.text)
        or word.speaker != last.speaker
    )


def _layout(words: Sequence[Word], preset: SubtitlePreset) -> list[int] | None:
    """The line of each word, filling each line in turn; None if the words don't fit."""
    lines: list[int] = []
    line, width = 0, 0
    for word in words:
        size = len(word.text)
        if size > preset.max_chars_per_line:
            return None
        if width and width + 1 + size > preset.max_chars_per_line:
            line, width = line + 1, 0
        width = size if not width else width + 1 + size
        lines.append(line)
    return lines if line < preset.max_lines else None


def _card(words: Sequence[Word], lines: Sequence[int]) -> CaptionCard:
    return CaptionCard(
        start=words[0].start,
        end=words[-1].end,
        speaker=words[0].speaker,
        words=[
            CaptionWord(text=word.text, start=word.start, end=word.end, line=line)
            for word, line in zip(words, lines, strict=True)
        ],
    )


# --- SRT ---


def srt_time(value: Fraction) -> str:
    milliseconds = floor(value * 1000 + Fraction(1, 2))
    seconds, ms = divmod(milliseconds, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{ms:03d}"


def to_srt(cards: Sequence[CaptionCard]) -> str:
    blocks = []
    for number, card in enumerate(cards, start=1):
        text = "\n".join(card.lines)
        blocks.append(f"{number}\n{srt_time(card.start)} --> {srt_time(card.end)}\n{text}\n")
    return "\n".join(blocks)


# --- the step ---


class CaptionsStep(Step):
    def __init__(
        self,
        requires: list[str] | None = None,
        proofreader: Proofreader | None = None,
        presets: Path | None = None,
    ) -> None:
        self.name = "captions"
        self.agent: AgentId = "captioner"
        self.requires = requires or ["transcript.json", "speakers.json"]
        self.produces = ["captions.json", SRT_PATH]
        self.proofreader = proofreader
        self.presets = presets

    def run(self, ctx: JobContext) -> None:
        transcript = Transcript.model_validate_json(_text(ctx, "transcript.json"))
        speakers = SpeakersFile.model_validate_json(_text(ctx, "speakers.json"))
        preset = self._preset(ctx)
        subtitles = ctx.config.subtitles

        words, fixed = timeline_words(transcript)
        if not words and transcript.model is None:
            # transcribe already said why, in a warning of its own
            ctx.emit(self.agent, "log", "Nu există transcript: subtitrările rămân goale.")
        elif not words:
            self._warn(ctx, "Transcriptul n-are cuvinte: subtitrările rămân goale.")
        if fixed:
            ctx.emit(
                self.agent, "log", f"{fixed} cuvinte cu timpi suprapuși sau fără durată, ajustați."
            )
        words = apply_glossary(words, ctx.episode.glossary)
        words = self._proofread(ctx, words, subtitles.llm_proofread)
        words = remove_fillers(words, subtitles.fillers)
        words = assign_speakers(words, speakers.turns)
        if words and not speakers.turns:
            self._warn(ctx, "Nu știu cine vorbește: subtitrările se despart doar la pauze.")
        cards, too_long = group_cards(words, preset, Fraction(str(subtitles.pause_split)))

        write_model(ctx.work_dir / "captions.json", CaptionsFile(preset=preset.name, cards=cards))
        atomic_write_text(ctx.work_dir / SRT_PATH, to_srt(cards))

        if too_long:
            shown = ", ".join(too_long[:WORDS_IN_A_MESSAGE])
            more = "…" if len(too_long) > WORDS_IN_A_MESSAGE else ""
            self._warn(ctx, f"Prea lungi pentru un rând: {shown}{more}")
        nobody = sum(1 for word in words if word.speaker is None)
        if nobody and speakers.turns:
            ctx.emit(
                self.agent, "log", f"{nobody} cuvinte n-au vorbitor: stau pe carduri separate."
            )
        ctx.emit(
            self.agent,
            "log",
            f"Subtitrări: {len(cards)} carduri, presetarea {preset.name}",
            artifact="captions.json",
        )

    def fingerprint(self, ctx: JobContext) -> str:
        """The preset (its file too, if edited), the subtitle settings, the glossary and whether
        an LLM can proofread: change one and the captions are made again."""
        name = choose_preset_name(ctx.config, ctx.episode)
        path = self._directory() / f"{name}.toml"
        preset = path.read_text(encoding="utf-8") if path.is_file() else "missing"
        proofreader = "llm" if (self.proofreader or load_proofreader()) else "no llm"
        settings = ctx.config.subtitles.model_dump_json()
        return "\n".join([name, preset, settings, proofreader, *ctx.episode.glossary])

    def _directory(self) -> Path:
        return self.presets or presets_dir(find_root())

    def _preset(self, ctx: JobContext) -> SubtitlePreset:
        """The chosen preset. Only a missing one falls back to the default; a broken file is a
        configuration error, as is a missing default."""
        directory = self._directory()
        name = choose_preset_name(ctx.config, ctx.episode)
        default = ctx.config.subtitles.default_preset
        if name == default or (directory / f"{name}.toml").is_file():
            return load_preset(name, directory)
        self._warn(ctx, f"Presetarea {name} nu există: folosesc {default}.")
        return load_preset(default, directory)

    def _proofread(self, ctx: JobContext, words: list[Word], wanted: bool) -> list[Word]:
        if not wanted or not words:
            return words
        proofreader = self.proofreader or load_proofreader()
        if proofreader is None:
            self._warn(
                ctx, "Corectura cu LLM nu e încă disponibilă: subtitrările rămân necorectate."
            )
            return words
        corrected, refused = apply_replacements(words, proofreader([word.text for word in words]))
        changed = sum(1 for old, new in zip(words, corrected, strict=True) if old.text != new.text)
        message = f"Corectură LLM: {changed} cuvinte schimbate"
        if refused:
            message += f", {len(refused)} corecturi respinse (schimbau cuvintele)"
        ctx.emit(self.agent, "log", message)
        return corrected

    def _warn(self, ctx: JobContext, message: str) -> None:
        ctx.emit(self.agent, "warning", message)


def _text(ctx: JobContext, name: str) -> str:
    return (ctx.work_dir / name).read_text(encoding="utf-8")
