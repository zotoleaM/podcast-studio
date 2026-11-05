"""The cuts of the main project (docs/EDIT_RULES.md section 1). Pure functions, rational times.

plan_cuts runs in passes, one per group of rules:
  intents     what each moment asks for: rules 2-6, without knowing the cameras
  angles      which camera can give it: rules 1 and 5
  min shot    rule 7
  variation   rule 8
  lead-in     rule 9
  snap        rule 10

When rules collide, showing a camera without image is the one thing never done: coverage wins over
min_shot and lead-in, and min_shot wins over lead-in.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from fractions import Fraction
from itertools import pairwise
from math import floor
from typing import Literal

from studio.config import EditConfig
from studio.models import ConfidenceInterval, SpeakerTurn
from studio.timeutil import snap_to_frame

EditRules = EditConfig
AngleRole = Literal["wide", "single", "two-shot"]
CutReason = Literal["speaker", "silence", "overlap", "low_confidence", "variation", "no_coverage"]
Interval = tuple[Fraction, Fraction]


@dataclass(frozen=True)
class AngleInfo:
    """A real camera or a virtual crop from a wide."""

    id: str
    role: AngleRole
    speakers: tuple[str, ...]
    virtual: bool = False


@dataclass(frozen=True)
class Coverage:
    """Where each angle has image. An angle that isn't listed has no image anywhere."""

    intervals: Mapping[str, Sequence[Interval]]

    @classmethod
    def full(cls, angles: Sequence[AngleInfo], duration: Fraction) -> "Coverage":
        return cls({angle.id: [(Fraction(0), duration)] for angle in angles})

    def covers(self, angle: str | None, start: Fraction, end: Fraction) -> bool:
        if angle is None:
            return False
        return any(a <= start and end <= b for a, b in self.intervals.get(angle, ()))

    def boundaries(self) -> set[Fraction]:
        return {time for spans in self.intervals.values() for span in spans for time in span}


@dataclass(frozen=True)
class ConfidenceMap:
    """Confidence per interval. Time outside the intervals is trusted."""

    intervals: Sequence[ConfidenceInterval] = ()

    def low(self, threshold: float) -> list[Interval]:
        return [(i.start, i.end) for i in self.intervals if i.confidence < threshold]


@dataclass(frozen=True)
class Cut:
    """One shot. `angle` is None only where no camera has image at all."""

    angle: str | None
    start: Fraction
    end: Fraction
    reason: CutReason
    review: bool = False  # the „verifică” marker: confidence was low somewhere in this shot

    @property
    def duration(self) -> Fraction:
        return self.end - self.start


@dataclass(frozen=True)
class _Intent:
    """What an interval asks for: a speaker, or everyone in `speakers`, or a general shot."""

    start: Fraction
    end: Fraction
    reason: CutReason
    speakers: frozenset[str] = field(default_factory=frozenset)
    review: bool = False


def plan_cuts(
    speakers: list[SpeakerTurn],
    angles: list[AngleInfo],
    coverage: Coverage,
    confidence: ConfidenceMap,
    duration: Fraction,
    fd: Fraction,
    rules: EditRules,
) -> list[Cut]:
    """Shots covering [0, duration) without gaps; the end is duration, rounded down to a frame."""
    end = floor(duration / fd) * fd
    if end <= 0:
        return []
    # Snapping moves a boundary by at most half a frame at each end of a shot.
    min_shot = _fraction(rules.min_shot) + fd

    turns = significant_turns(speakers, end, rules)
    intents = plan_intents(turns, confidence.low(rules.confidence_min), end, rules)
    cuts = _assign_angles(intents, angles, coverage)
    cuts = _enforce_min_shot(cuts, coverage, min_shot)
    cuts = _add_variation(cuts, angles, coverage, turns, min_shot, rules)
    cuts = _apply_lead_in(cuts, coverage, {t.start for t in turns}, min_shot, rules)
    return _snap(cuts, coverage, fd, end)


# --- rules 2-6: what each moment asks for ---


def significant_turns(
    speakers: Sequence[SpeakerTurn], end: Fraction, rules: EditRules
) -> list[SpeakerTurn]:
    """Rule 6: without the interventions under min_turn, inside [0, end).

    Pieces of one sentence are joined first, across a pause in which nobody else speaks, so that
    a diarization broken into fragments doesn't look like a series of short reactions.
    """
    clipped = [
        turn.model_copy(update={"start": max(turn.start, Fraction(0)), "end": min(turn.end, end)})
        for turn in speakers
        if turn.start < end and turn.end > 0
    ]
    clipped.sort(key=lambda turn: (turn.start, turn.end, turn.speaker))
    pause = _fraction(rules.silence_to_wide)
    joined: list[SpeakerTurn] = []
    for turn in clipped:
        same = next((t for t in reversed(joined) if t.speaker == turn.speaker), None)
        if (
            same is not None
            and turn.start - same.end <= pause
            and not _someone_else_speaks(clipped, turn.speaker, same.end, turn.start)
        ):
            joined[joined.index(same)] = same.model_copy(update={"end": max(same.end, turn.end)})
            continue
        joined.append(turn)
    min_turn = _fraction(rules.min_turn)
    return [turn for turn in joined if turn.end - turn.start >= min_turn]


def plan_intents(
    turns: Sequence[SpeakerTurn],
    low_confidence: Sequence[Interval],
    end: Fraction,
    rules: EditRules,
) -> list[_Intent]:
    """Rules 2-5: a covering of [0, end) with what each interval asks for."""
    times = {Fraction(0), end}
    for turn in turns:
        times |= {turn.start, turn.end}
    for start, stop in low_confidence:
        times |= {max(start, Fraction(0)), min(stop, end)}
    ordered = sorted(time for time in times if 0 <= time <= end)

    runs: list[tuple[Fraction, Fraction, frozenset[str], bool]] = []
    for start, stop in pairwise(ordered):
        active = frozenset(t.speaker for t in turns if t.start <= start and stop <= t.end)
        low = any(a <= start and stop <= b for a, b in low_confidence)
        if runs and runs[-1][2] == active and runs[-1][3] == low:
            runs[-1] = (runs[-1][0], stop, active, low)
        else:
            runs.append((start, stop, active, low))

    silence_limit = _fraction(rules.silence_to_wide)
    overlap_limit = _fraction(rules.overlap_to_wide)
    intents: list[_Intent] = []
    for index, (start, stop, active, low) in enumerate(runs):
        length = stop - start
        previous = intents[-1] if intents else None
        if low:
            intents.append(_Intent(start, stop, "low_confidence", active, review=True))
        elif len(active) >= 2 and length > overlap_limit:
            intents.append(_Intent(start, stop, "overlap", active))
        elif len(active) >= 2:
            on_camera = _on_camera(previous)
            chosen = on_camera if on_camera in active else _next_of(runs, index, active)
            intents.append(_Intent(start, stop, "speaker", frozenset({chosen})))
        elif len(active) == 1:
            intents.append(_Intent(start, stop, "speaker", active))
        elif length > silence_limit or (previous is None and index == len(runs) - 1):
            intents.append(_Intent(start, stop, "silence"))
        elif previous is not None:
            # Rule 2 asks for WIDE only after silence_to_wide, so a short pause stays on the shot.
            intents.append(replace(previous, start=start, end=stop, review=False))
        else:
            intents.append(_opening(runs, start, stop))
    return intents


def _on_camera(intent: _Intent | None) -> str | None:
    if intent is not None and intent.reason == "speaker" and len(intent.speakers) == 1:
        return next(iter(intent.speakers))
    return None


def _next_of(
    runs: Sequence[tuple[Fraction, Fraction, frozenset[str], bool]],
    index: int,
    active: frozenset[str],
) -> str:
    """A short overlap with nobody of it on camera: whoever goes on talking gets the shot."""
    for _, _, later, _ in runs[index + 1 :]:
        continuing = later & active
        if len(continuing) == 1:
            return next(iter(continuing))
        if later:
            break
    return min(active)


def _opening(
    runs: Sequence[tuple[Fraction, Fraction, frozenset[str], bool]],
    start: Fraction,
    stop: Fraction,
) -> _Intent:
    """A short pause at the very start has no shot to stay on: it takes the first line's."""
    following = next((run for run in runs if run[2]), None)
    if following is None or following[3] or len(following[2]) != 1:
        return _Intent(start, stop, "silence")
    return _Intent(start, stop, "speaker", following[2])


def _someone_else_speaks(
    turns: Sequence[SpeakerTurn], speaker: str, start: Fraction, end: Fraction
) -> bool:
    return any(t.speaker != speaker and t.start < end and t.end > start for t in turns)


# --- rules 1 and 5: which camera ---


def _assign_angles(
    intents: Sequence[_Intent], angles: Sequence[AngleInfo], coverage: Coverage
) -> list[Cut]:
    cuts: list[Cut] = []
    boundaries = sorted(coverage.boundaries())
    for intent in intents:
        inside = [time for time in boundaries if intent.start < time < intent.end]
        points = [intent.start, *inside, intent.end]
        for start, stop in pairwise(points):
            previous = cuts[-1].angle if cuts else None
            angle = _best_angle(intent, angles, coverage, start, stop, previous)
            reason: CutReason = intent.reason if angle is not None else "no_coverage"
            cuts.append(Cut(angle, start, stop, reason, intent.review))
    return _merge_same_angle(cuts)


def _best_angle(
    intent: _Intent,
    angles: Sequence[AngleInfo],
    coverage: Coverage,
    start: Fraction,
    end: Fraction,
    previous: str | None,
) -> str | None:
    ranked = [
        (_rank(angle, intent, previous), angle.id != previous, index, angle.id)
        for index, angle in enumerate(angles)
        if coverage.covers(angle.id, start, end)
    ]
    return min(ranked)[3] if ranked else None


def _rank(angle: AngleInfo, intent: _Intent, previous: str | None) -> int:
    """Lower is better. Real before virtual at the same framing."""
    virtual = int(angle.virtual)
    shows = set(angle.speakers)
    if intent.reason == "speaker":
        speaker = next(iter(intent.speakers))
        if speaker in shows:
            if angle.role == "single":
                return 0 + virtual
            if angle.role == "two-shot":
                return 2 + virtual
        return (4 + virtual) if angle.role == "wide" else 6
    if intent.reason == "overlap" and angle.role == "two-shot" and intent.speakers <= shows:
        return 0 + virtual
    if angle.role == "wide":
        return 2 + virtual
    if angle.role == "two-shot":
        return 4 + virtual
    return 6 if angle.id == previous else 7


# --- rule 7 ---


def _enforce_min_shot(cuts: Sequence[Cut], coverage: Coverage, min_shot: Fraction) -> list[Cut]:
    """The shortest shot under the limit goes to its longer neighbor that has image there."""
    result = _merge_same_angle(cuts)
    while True:
        candidates = [
            (cut.duration, index)
            for index, cut in enumerate(result)
            if cut.duration < min_shot and _receiver(result, index, coverage) is not None
        ]
        if not candidates:
            return result
        _, index = min(candidates)
        receiver = _receiver(result, index, coverage)
        assert receiver is not None
        short, kept = result[index], result[receiver]
        merged = replace(
            kept,
            start=min(short.start, kept.start),
            end=max(short.end, kept.end),
            review=kept.review or short.review,
        )
        first = min(index, receiver)
        result[first : first + 2] = [merged]
        result = _merge_same_angle(result)


def _receiver(cuts: Sequence[Cut], index: int, coverage: Coverage) -> int | None:
    short = cuts[index]
    neighbors = [i for i in (index - 1, index + 1) if 0 <= i < len(cuts)]
    able = [i for i in neighbors if coverage.covers(cuts[i].angle, short.start, short.end)]
    return max(able, key=lambda i: (cuts[i].duration, -i), default=None)


# --- rule 8 ---


def _add_variation(
    cuts: Sequence[Cut],
    angles: Sequence[AngleInfo],
    coverage: Coverage,
    turns: Sequence[SpeakerTurn],
    min_shot: Fraction,
    rules: EditRules,
) -> list[Cut]:
    """Break long close-ups; one person alone alternates the two shots at the same interval."""
    max_closeup = _fraction(rules.max_closeup)
    alone = len({turn.speaker for turn in turns}) == 1
    length = max_closeup if alone else max(_fraction(rules.wide_insert), min_shot)
    roles = {angle.id: angle.role for angle in angles}
    result: list[Cut] = []
    for cut in cuts:
        if cut.angle is None or roles.get(cut.angle) != "single":
            result.append(cut)
            continue
        piece_start, position = cut.start, cut.start
        while cut.end - position > max_closeup:
            start = position + max_closeup
            stop = start + length
            if cut.end - stop < min_shot:
                # The last turn of an alternation runs to the end; a short insert has no room.
                if not alone or cut.end - start < min_shot:
                    break
                stop = cut.end
            other = _variation_angle(cut.angle, angles, coverage, start, stop, alone)
            position = stop if other else start
            if other is None:
                continue
            result.append(replace(cut, start=piece_start, end=start))
            result.append(replace(cut, angle=other, start=start, end=stop, reason="variation"))
            piece_start = stop
        if piece_start < cut.end:
            result.append(replace(cut, start=piece_start))
    return result


def _variation_angle(
    current: str,
    angles: Sequence[AngleInfo],
    coverage: Coverage,
    start: Fraction,
    end: Fraction,
    alone: bool,
) -> str | None:
    available = [a for a in angles if a.id != current and coverage.covers(a.id, start, end)]
    wides = [a for a in available if a.role == "wide"]
    wides.sort(key=lambda a: a.virtual)
    if wides:
        return wides[0].id
    return available[0].id if alone and available else None


# --- rule 9 ---


def _apply_lead_in(
    cuts: Sequence[Cut],
    coverage: Coverage,
    line_starts: set[Fraction],
    min_shot: Fraction,
    rules: EditRules,
) -> list[Cut]:
    """A switch onto a line comes early, unless the shot before would get too short."""
    lead_in = _fraction(rules.lead_in)
    result = list(cuts)
    for index in range(1, len(result)):
        before, cut = result[index - 1], result[index]
        moved = cut.start - lead_in
        if (
            lead_in > 0
            and cut.reason == "speaker"
            and cut.start in line_starts
            and moved - before.start >= min_shot
            and coverage.covers(cut.angle, moved, cut.start)
        ):
            result[index - 1] = replace(before, end=moved)
            result[index] = replace(cut, start=moved)
    return result


# --- rule 10 ---


def _snap(cuts: Sequence[Cut], coverage: Coverage, fd: Fraction, end: Fraction) -> list[Cut]:
    result: list[Cut] = []
    start = Fraction(0)
    for index, cut in enumerate(cuts):
        following = cuts[index + 1] if index + 1 < len(cuts) else None
        stop = end if following is None else _snap_boundary(cut, following, start, coverage, fd)
        if stop > start:
            result.append(replace(cut, start=start, end=stop))
            start = stop
    return _merge_same_angle(result)


def _snap_boundary(
    cut: Cut, following: Cut, start: Fraction, coverage: Coverage, fd: Fraction
) -> Fraction:
    """The nearest frame boundary at which both shots still have image."""
    boundary = cut.end
    nearest = snap_to_frame(boundary, fd)
    below = floor(boundary / fd) * fd
    for candidate in (nearest, below, below + fd):
        if candidate > start and (
            (cut.angle is None or coverage.covers(cut.angle, start, candidate))
            and (following.angle is None or coverage.covers(following.angle, candidate, boundary))
        ):
            return candidate
    return nearest


def _merge_same_angle(cuts: Sequence[Cut]) -> list[Cut]:
    """Join consecutive shots on one angle. The longer part names the reason."""
    merged: list[Cut] = []
    for cut in cuts:
        if merged and merged[-1].angle == cut.angle:
            last = merged[-1]
            reason = last.reason if last.duration >= cut.duration else cut.reason
            merged[-1] = Cut(
                last.angle, last.start, cut.end, reason, review=last.review or cut.review
            )
        else:
            merged.append(cut)
    return merged


def _fraction(value: float) -> Fraction:
    """A config number as the rational it is written as: 0.15 is 3/20, not its nearest float."""
    return Fraction(str(value))
