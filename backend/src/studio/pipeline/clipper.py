"""The clipper agent, the part without the LLM: sentences, the text the LLM reads, and the rules
its picks must keep (docs/SPEC.md, docs/ROADMAP.md milestone 3).

The LLM judges which moments make a short. It never gives times: it names the first and the last
sentence by their number in a numbered transcript, and the code turns that into times on the
reference timeline, on word boundaries. A pick that breaks a rule is fixed when that is safe (a
window a little short grows by a neighboring sentence) and refused with its reason otherwise.

Pure functions. The step that asks the LLM comes with the API key.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction

from pydantic import BaseModel, Field

from studio.models import SpeakerTurn
from studio.text import CLOSING
from studio.timeutil import format_clock

# A sentence ends after one of these, closing quotes aside. A comma doesn't end it.
SENTENCE_END = ".!?…"


@dataclass(frozen=True)
class Word:
    text: str
    start: Fraction
    end: Fraction


@dataclass(frozen=True)
class Sentence:
    index: int  # what the LLM refers to; from 1, in order
    start: Fraction
    end: Fraction
    text: str
    speaker: str | None  # who speaks most of it; None when nobody knows

    @property
    def duration(self) -> Fraction:
        return self.end - self.start


@dataclass(frozen=True)
class ClipRules:
    min_seconds: Fraction
    max_seconds: Fraction
    max_count: int
    sentence_pause: Fraction  # a silence this long ends a sentence, even without a full stop


class ClipPick(BaseModel):
    """One short as the LLM proposes it: by sentence numbers, never by times."""

    first: int = Field(ge=1, description="Numărul primei propoziții din clip.")
    last: int = Field(ge=1, description="Numărul ultimei propoziții din clip.")
    title: str = Field(description="Titlu scurt de lucru, în limba episodului.")
    why: str = Field(description="De ce merge ca short, într-o propoziție.")
    punchline: int | None = Field(
        default=None, description="Numărul propoziției cu momentul cel mai puternic, dacă există."
    )
    score: int = Field(ge=1, le=10, description="Cât de bun e ca short, de la 1 la 10.")


class ClipPicks(BaseModel):
    clips: list[ClipPick]


@dataclass(frozen=True)
class Clip:
    first: int
    last: int
    start: Fraction
    end: Fraction
    title: str
    why: str
    punchline: int | None
    score: int
    extended: bool = False  # it was a little short and got a neighboring sentence

    @property
    def duration(self) -> Fraction:
        return self.end - self.start


def split_sentences(
    words: Sequence[Word],
    turns: Sequence[SpeakerTurn],
    sentence_pause: Fraction,
) -> list[Sentence]:
    """The transcript in sentences: they end at a full stop, at a long silence, or where the
    speaker changes, so a sentence is always one person's."""
    ordered = sorted((w for w in words if w.text.strip()), key=lambda w: (w.start, w.end))
    speakers = [_speaker_of(word, turns) for word in ordered]
    sentences: list[Sentence] = []
    current: list[int] = []
    for index, word in enumerate(ordered):
        current.append(index)
        following = ordered[index + 1] if index + 1 < len(ordered) else None
        if (
            following is None
            or _ends_a_sentence(word.text)
            or following.start - word.end >= sentence_pause
            or speakers[index + 1] != speakers[index]
        ):
            sentences.append(
                _sentence(len(sentences) + 1, [ordered[i] for i in current], speakers[index])
            )
            current = []
    return sentences


def numbered_transcript(sentences: Sequence[Sentence], names: Mapping[str, str]) -> str:
    """What the LLM reads: one sentence per line, with its number, its time and who says it."""
    lines = []
    for sentence in sentences:
        who = names.get(sentence.speaker, sentence.speaker) if sentence.speaker else "?"
        lines.append(f"{sentence.index} [{format_clock(sentence.start)}] {who}: {sentence.text}")
    return "\n".join(lines)


def validate_picks(
    picks: Sequence[ClipPick], sentences: Sequence[Sentence], rules: ClipRules
) -> tuple[list[Clip], list[str]]:
    """The picks that keep the rules, best first and at most `max_count`, and why the others went.

    A window under min_seconds grows by the next sentence, or the one before, while it still fits
    under max_seconds; one over max_seconds is refused, since cutting it is a judgment. Two clips
    never overlap: the better score keeps its place.
    """
    by_index = {sentence.index: sentence for sentence in sentences}
    accepted: list[Clip] = []
    problems: list[str] = []
    for pick in sorted(picks, key=lambda p: -p.score):
        label = f"„{pick.title}” ({pick.first}–{pick.last})"
        if pick.first not in by_index or pick.last not in by_index or pick.first > pick.last:
            problems.append(f"{label}: propoziții care nu există")
            continue
        first, last = _grown(pick.first, pick.last, by_index, rules)
        start, end = by_index[first].start, by_index[last].end
        if end - start > rules.max_seconds:
            problems.append(f"{label}: {float(end - start):.0f} s, peste {rules.max_seconds} s")
            continue
        if end - start < rules.min_seconds:
            problems.append(f"{label}: {float(end - start):.0f} s, sub {rules.min_seconds} s")
            continue
        if any(start < clip.end and clip.start < end for clip in accepted):
            problems.append(f"{label}: se suprapune cu un clip mai bine notat")
            continue
        if len(accepted) == rules.max_count:
            problems.append(f"{label}: peste cele {rules.max_count} clipuri")
            continue
        punchline = pick.punchline if pick.punchline and first <= pick.punchline <= last else None
        accepted.append(
            Clip(
                first=first,
                last=last,
                start=start,
                end=end,
                title=pick.title.strip(),
                why=pick.why.strip(),
                punchline=punchline,
                score=pick.score,
                extended=(first, last) != (pick.first, pick.last),
            )
        )
    return sorted(accepted, key=lambda clip: clip.start), problems


def _grown(
    first: int, last: int, by_index: Mapping[int, Sentence], rules: ClipRules
) -> tuple[int, int]:
    """Add whole sentences, the next one first, until the window reaches min_seconds."""

    def length(a: int, b: int) -> Fraction:
        return by_index[b].end - by_index[a].start

    while length(first, last) < rules.min_seconds:
        if last + 1 in by_index and length(first, last + 1) <= rules.max_seconds:
            last += 1
        elif first - 1 in by_index and length(first - 1, last) <= rules.max_seconds:
            first -= 1
        else:
            break
    return first, last


def _ends_a_sentence(text: str) -> bool:
    last = text.rstrip(CLOSING)[-1:]
    return bool(last) and last in SENTENCE_END


def _speaker_of(word: Word, turns: Sequence[SpeakerTurn]) -> str | None:
    best: tuple[Fraction, str] | None = None
    for turn in turns:
        overlap = min(word.end, turn.end) - max(word.start, turn.start)
        if overlap > 0 and (best is None or overlap > best[0]):
            best = (overlap, turn.speaker)
    return best[1] if best else None


def _sentence(index: int, words: Sequence[Word], speaker: str | None) -> Sentence:
    return Sentence(
        index=index,
        start=words[0].start,
        end=words[-1].end,
        text=" ".join(word.text.strip() for word in words),
        speaker=speaker,
    )
