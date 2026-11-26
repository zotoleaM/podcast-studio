"""The cuts of the main project (docs/EDIT_RULES.md section 1), of the tight project (section 4) and
the markers (section 5). Pure functions, rational times.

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

from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from fractions import Fraction
from itertools import pairwise
from math import floor
from typing import Literal

from studio.config import EditConfig
from studio.models import ConfidenceInterval, CutReason, MarkerKind, SpeakerTurn
from studio.text import FillerMatcher, core, normalize_diacritics
from studio.timeutil import snap_to_frame

EditRules = EditConfig
AngleRole = Literal["wide", "single", "two-shot"]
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


# --- the tight project: jump-cut (section 4) ---


@dataclass(frozen=True)
class SpokenWord:
    """A transcript word. `timed` is False where its time was interpolated, not aligned."""

    text: str
    start: Fraction
    end: Fraction
    timed: bool = True


@dataclass(frozen=True)
class TightRules:
    max_pause: Fraction
    padding: Fraction
    remove_fillers: bool
    filler_pause: Fraction  # a filler is isolated with a pause longer than this on both sides
    min_shot: Fraction
    fillers: tuple[str, ...] = ()


@dataclass(frozen=True)
class TightPlan:
    """The pieces of the tight project on the reference timeline, in order, with a gap wherever
    something was cut; what was cut; and the pauses left in because a word next to them has a
    guessed time (they get a „verifică” marker)."""

    cuts: list[Cut]
    removed: list[Interval]
    unsure: list[Interval]

    @property
    def duration(self) -> Fraction:
        return sum((cut.duration for cut in self.cuts), Fraction(0))


def plan_tight(
    cuts: Sequence[Cut],
    words: Sequence[SpokenWord],
    turns: Sequence[SpeakerTurn],
    rules: TightRules,
    coverage: Coverage,
    fd: Fraction,
) -> TightPlan:
    """The main cuts without the long pauses (and, if asked, without the isolated fillers).

    A pause is where nobody's word is and no separate microphone hears anyone: a laugh or an
    untranscribed „mhm” on a microphone keeps its moment. Turns from diarization don't count, they
    span the real pauses too. Each pause keeps `padding` at both ends, the cut falls on frames and
    never inside a word. The angles come from `cuts`; then min_shot is applied again.
    """
    if not cuts:
        return TightPlan([], [], [])
    if not words:  # without a transcript nothing tells a pause from talk
        return TightPlan(list(cuts), [], [])
    end = cuts[-1].end
    ordered = sorted(words, key=lambda word: (word.start, word.end))
    mic_turns = [turn for turn in turns if turn.source == "mic"]
    mics = [(turn.start, turn.end) for turn in mic_turns]
    candidates, unsure = _pauses(ordered, mics, end, rules)
    if rules.remove_fillers:
        candidates += _isolated_fillers(ordered, mic_turns, end, rules)
    removed = _on_frames_inward(_union(candidates), fd, end)
    pieces = _without(cuts, removed)
    return TightPlan(_tight_min_shot(pieces, coverage, rules.min_shot), removed, unsure)


def _pauses(
    words: Sequence[SpokenWord], mics: Sequence[Interval], end: Fraction, rules: TightRules
) -> tuple[list[Interval], list[Interval]]:
    sound = _union([(word.start, word.end) for word in words] + list(mics))
    silences = _gaps(sound, Fraction(0), end)
    # The neighbors of each pause by binary search, not a pass over every word: an episode of a
    # few hours has tens of thousands of words and thousands of pauses.
    starts = [word.start for word in words]  # `words` is sorted by start
    by_end = sorted(words, key=lambda word: word.end)
    ends = [word.end for word in by_end]
    candidates: list[Interval] = []
    unsure: list[Interval] = []
    for start, stop in silences:
        if stop - start <= rules.max_pause:
            continue
        last_before = bisect_right(ends, start)  # the word ending last, at or before the pause
        first_after = bisect_left(starts, stop)  # the first word starting at or after it
        neighbors = ([by_end[last_before - 1]] if last_before else []) + (
            [words[first_after]] if first_after < len(words) else []
        )
        if any(not word.timed for word in neighbors):
            unsure.append((start, stop))
            continue
        lead = rules.padding if start > 0 else Fraction(0)
        tail = rules.padding if stop < end else Fraction(0)
        candidates.append((start + lead, stop - tail))
    return candidates, unsure


def _isolated_fillers(
    words: Sequence[SpokenWord], mic_turns: Sequence[SpeakerTurn], end: Fraction, rules: TightRules
) -> list[Interval]:
    """An „ăă” with a pause before and after it goes, together with the pauses around it.

    Not if somebody else's microphone hears anything around it (a laugh, an „mhm”): that moment
    stays, as it does for any pause. The filler's own microphone doesn't keep it.
    """
    is_filler = FillerMatcher(rules.fillers)
    removed: list[Interval] = []
    for index, word in enumerate(words):
        before = words[index - 1] if index > 0 else None
        after = words[index + 1] if index + 1 < len(words) else None
        if not is_filler(word.text) or not all(w.timed for w in (word, before, after) if w):
            continue
        left = before.end if before else Fraction(0)
        right = after.start if after else end
        if _someone_else_heard(word, mic_turns, left, right):
            continue
        if word.start - left > rules.filler_pause and right - word.end > rules.filler_pause:
            lead = rules.padding if before else Fraction(0)
            tail = rules.padding if after else Fraction(0)
            removed.append((left + lead, right - tail))
    return removed


def _someone_else_heard(
    word: SpokenWord, mic_turns: Sequence[SpeakerTurn], left: Fraction, right: Fraction
) -> bool:
    """True if a microphone other than the filler speaker's hears anything in (left, right).

    The speaker is the one whose microphone hears the filler longest; with no microphone on it,
    every microphone counts as somebody else's.
    """
    owner = max(
        (turn for turn in mic_turns if _overlap(turn, word.start, word.end) > 0),
        key=lambda turn: _overlap(turn, word.start, word.end),
        default=None,
    )
    return any(
        _overlap(turn, left, right) > 0
        for turn in mic_turns
        if owner is None or turn.speaker != owner.speaker
    )


def _overlap(turn: SpeakerTurn, start: Fraction, end: Fraction) -> Fraction:
    return min(turn.end, end) - max(turn.start, start)


def _union(intervals: Sequence[Interval]) -> list[Interval]:
    merged: list[Interval] = []
    for start, stop in sorted(i for i in intervals if i[1] > i[0]):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], stop))
        else:
            merged.append((start, stop))
    return merged


def _gaps(spans: Sequence[Interval], start: Fraction, end: Fraction) -> list[Interval]:
    gaps: list[Interval] = []
    position = start
    for span_start, span_end in spans:
        if span_start > position:
            gaps.append((position, min(span_start, end)))
        position = max(position, span_end)
    if position < end:
        gaps.append((position, end))
    return [gap for gap in gaps if gap[1] > gap[0]]


def _on_frames_inward(intervals: Sequence[Interval], fd: Fraction, end: Fraction) -> list[Interval]:
    """Shrink each cut to whole frames, so it never reaches into what is kept."""
    result: list[Interval] = []
    for start, stop in intervals:
        first = -floor(-start / fd) * fd
        last = stop if stop >= end else floor(stop / fd) * fd
        if last - first >= fd:
            result.append((first, min(last, end)))
    return result


def _without(cuts: Sequence[Cut], removed: Sequence[Interval]) -> list[Cut]:
    pieces: list[Cut] = []
    for cut in cuts:
        position = cut.start
        for start, stop in removed:
            if stop <= position or start >= cut.end:
                continue
            if start > position:
                pieces.append(replace(cut, start=position, end=start))
            position = max(position, stop)
        if position < cut.end:
            pieces.append(replace(cut, start=position, end=cut.end))
    return pieces


def _tight_min_shot(pieces: Sequence[Cut], coverage: Coverage, min_shot: Fraction) -> list[Cut]:
    """A camera shown for less than min_shot of the tight project goes to a neighbor that has
    image over all of it, the longer one first. Pieces of one angle on both sides of a jump count
    as one shot."""
    result = list(pieces)
    while True:
        runs = _runs(result)
        candidates = []
        for index, (first, last) in enumerate(runs):
            length = sum((cut.duration for cut in result[first : last + 1]), Fraction(0))
            receiver = _run_receiver(result, runs, index, coverage)
            if length < min_shot and receiver is not None:
                candidates.append((length, index, receiver))
        if not candidates:
            return result
        _, index, receiver = min(candidates)
        first, last = runs[index]
        giver = result[runs[receiver][0]]
        for position in range(first, last + 1):
            result[position] = replace(result[position], angle=giver.angle, reason=giver.reason)


def _runs(pieces: Sequence[Cut]) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    for index, piece in enumerate(pieces):
        if runs and pieces[runs[-1][0]].angle == piece.angle:
            runs[-1] = (runs[-1][0], index)
        else:
            runs.append((index, index))
    return runs


def _run_receiver(
    pieces: Sequence[Cut], runs: Sequence[tuple[int, int]], index: int, coverage: Coverage
) -> int | None:
    first, last = runs[index]
    able = []
    for neighbor in (index - 1, index + 1):
        if not 0 <= neighbor < len(runs):
            continue
        angle = pieces[runs[neighbor][0]].angle
        if angle is not None and all(
            coverage.covers(angle, piece.start, piece.end) for piece in pieces[first : last + 1]
        ):
            a, b = runs[neighbor]
            able.append((sum((p.duration for p in pieces[a : b + 1]), Fraction(0)), -neighbor))
    return -max(able)[1] if able else None


# --- markers (section 5) ---


@dataclass(frozen=True)
class Marker:
    kind: MarkerKind
    start: Fraction
    duration: Fraction
    note: str


def plan_markers(
    cuts: Sequence[Cut],
    words: Sequence[SpokenWord],
    unsure: Sequence[Interval],
    *,
    fillers: Sequence[str],
    marker_words: Sequence[str],
    long_pause: Fraction,
    fd: Fraction,
) -> list[Marker]:
    """„verifică” where confidence was low or a pause sits next to a guessed time; „filler” on
    every filler and every marker word; „pauză” on every silence between words over
    `long_pause`. On the reference timeline, on frames; the silence before the first word and
    after the last one isn't a pause in the talk."""
    markers = [
        Marker("check", snap_to_frame(cut.start, fd), fd, "Încredere scăzută")
        for cut in cuts
        if cut.review
    ]
    markers += [
        Marker("check", snap_to_frame(start, fd), _frames(stop - start, fd), "Timp ghicit, nu tai")
        for start, stop in unsure
    ]
    is_filler = FillerMatcher(fillers)
    marked = {core(normalize_diacritics(word)).lower() for word in marker_words if word.strip()}
    ordered = sorted(words, key=lambda word: (word.start, word.end))
    for word in ordered:
        plain = core(normalize_diacritics(word.text))
        if is_filler(word.text) or plain.lower() in marked:
            markers.append(Marker("filler", snap_to_frame(word.start, fd), fd, plain))
    spans = _union([(word.start, word.end) for word in ordered])
    for (_, start), (stop, _) in pairwise(spans):
        if stop - start > long_pause:
            note = f"Pauză {float(stop - start):.1f} s".replace(".", ",")
            markers.append(
                Marker("pause", snap_to_frame(start, fd), _frames(stop - start, fd), note)
            )
    order = {"check": 0, "pause": 1, "filler": 2}
    return sorted(markers, key=lambda marker: (marker.start, order[marker.kind]))


def _frames(length: Fraction, fd: Fraction) -> Fraction:
    return max(fd, snap_to_frame(length, fd))
