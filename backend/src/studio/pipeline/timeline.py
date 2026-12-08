"""The timeline behind the FCPXML, without the XML: what goes in each multicam angle and in the spine
of each project, on frames, plus the checks docs/FCPXML.md asks for (frame alignment, spine
continuity, coverage).

The XML itself is written from the reference files exported from Final Cut (docs/FCPXML.md), which
don't exist yet; nothing here depends on their attributes. Times:
- the multicam timeline is the reference timeline (zero = the start of audio.wav), like cuts.json;
- `AngleClip.start` is measured from the media's first frame: the writer adds the asset's own start,
  in whatever form the reference shows it;
- `SpineSegment.offset` is the position in the project, `start` the position on the multicam.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import pairwise
from math import floor
from typing import Literal, Protocol

from studio.models import ClipInfo, Source, Sync
from studio.timeutil import is_frame_aligned, parse_time, snap_to_frame


@dataclass(frozen=True)
class AngleClip:
    """One file in a multicam angle, on frames."""

    clip: str  # the key in sync.json, "<source>/<clip>"
    media: str  # absolute path, before paths.media_root_map
    offset: Fraction  # on the multicam timeline
    start: Fraction  # into the media
    duration: Fraction
    sync_error: Fraction  # the snapped offset minus the measured one; at most half a frame
    padded: Fraction = Fraction(
        0
    )  # added at the end to close a hole under a frame to the next file

    @property
    def end(self) -> Fraction:
        return self.offset + self.duration


@dataclass(frozen=True)
class SpineSegment:
    """One shot in a project's spine. `angle` None = a gap (no camera has image)."""

    angle: str | None
    offset: Fraction
    start: Fraction
    duration: Fraction
    review: bool = False

    @property
    def end(self) -> Fraction:
        return self.offset + self.duration


ProblemKind = Literal["alignment", "continuity", "coverage", "empty"]


@dataclass(frozen=True)
class Problem:
    kind: ProblemKind
    detail: str


class _CutLike(Protocol):
    @property
    def angle(self) -> str | None: ...
    @property
    def start(self) -> Fraction: ...
    @property
    def end(self) -> Fraction: ...
    @property
    def review(self) -> bool: ...


def plan_angle(
    source: Source,
    sync: Sync,
    clips: Mapping[str, ClipInfo],
    media_path: Callable[[str], str],
    fd: Fraction,
) -> list[AngleClip]:
    """The files of one camera on the multicam timeline, in order.

    Offsets from sync.json are exact measurements: each is snapped to the nearest frame. A file
    that starts before zero loses its head. Two files that overlap after snapping: the earlier one
    ends where the next starts. A hole of up to one frame between them is closed by the earlier one,
    so the angle doesn't flash black where the camera really recorded.
    """
    placed: list[AngleClip] = []
    for clip in source.clips:
        key = f"{source.id}/{clip}"
        measured = sync.offsets.get(key)
        info = clips.get(clip)
        if measured is None or info is None:
            continue
        exact = parse_time(measured)
        snapped = snap_to_frame(exact, fd)
        offset = max(snapped, Fraction(0))
        start = offset - snapped
        end = snap_to_frame(exact + parse_time(info.duration), fd)
        if end <= offset:
            continue
        placed.append(AngleClip(key, media_path(key), offset, start, end - offset, snapped - exact))
    placed.sort(key=lambda item: item.offset)
    return _join(placed, fd)


def _join(placed: Sequence[AngleClip], fd: Fraction) -> list[AngleClip]:
    joined: list[AngleClip] = []
    for item in placed:
        if joined:
            previous = joined[-1]
            if item.end <= previous.end:  # entirely inside the previous one: nothing to show
                continue
            if previous.end > item.offset:
                joined[-1] = replace(previous, duration=item.offset - previous.offset)
            elif Fraction(0) < item.offset - previous.end <= fd:
                gap = item.offset - previous.end
                joined[-1] = replace(previous, duration=previous.duration + gap, padded=gap)
            if joined[-1].duration <= 0:
                joined.pop()
        joined.append(item)
    return joined


def media_resolver(source_dir: str, work_dir: str, sync: Sync) -> Callable[[str], str]:
    """The CFR copy in work/<job>/ when there is one, else the original in the episode folder."""

    def resolve(key: str) -> str:
        if key in sync.cfr_copies:
            return f"{work_dir.rstrip('/')}/{sync.cfr_copies[key]}"
        _, clip = key.split("/", 1)
        return f"{source_dir.rstrip('/')}/{clip}"

    return resolve


def plan_spine(cuts: Sequence[_CutLike], fd: Fraction) -> list[SpineSegment]:
    """The project's spine from cuts.json or tight.json, one segment after another.

    The cuts are on the reference timeline; in the tight project they have gaps where something was
    cut, which the spine closes. Consecutive pieces on the same angle with nothing cut between them
    stay one segment. The cuts end where the sound ends, which is rarely on a frame: that last part
    of a frame is left out, since nothing in an FCPXML may end between frames.
    """
    spine: list[SpineSegment] = []
    position = Fraction(0)
    for cut in cuts:
        length = floor_to_frame(cut.end, fd) - cut.start
        if length <= 0:
            continue
        previous = spine[-1] if spine else None
        if (
            previous is not None
            and previous.angle == cut.angle
            and previous.start + previous.duration == cut.start
        ):
            spine[-1] = replace(
                previous, duration=previous.duration + length, review=previous.review or cut.review
            )
        else:
            spine.append(SpineSegment(cut.angle, position, cut.start, length, cut.review))
        position += length
    return spine


def floor_to_frame(value: Fraction, fd: Fraction) -> Fraction:
    """The last frame boundary at or before `value`."""
    return floor(value / fd) * fd


def check_angles(angles: Mapping[str, Sequence[AngleClip]], fd: Fraction) -> list[Problem]:
    problems: list[Problem] = []
    for angle, items in angles.items():
        for item in items:
            for name in ("offset", "start", "duration"):
                value = getattr(item, name)
                if not is_frame_aligned(value, fd):
                    problems.append(
                        Problem("alignment", f"{angle}: {item.clip} {name}={value} off frame")
                    )
            if item.duration <= 0:
                problems.append(Problem("empty", f"{angle}: {item.clip} has no duration"))
        for first, second in pairwise(items):
            if first.end > second.offset:
                problems.append(
                    Problem("continuity", f"{angle}: {first.clip} overlaps {second.clip}")
                )
    return problems


def check_spine(
    spine: Sequence[SpineSegment],
    angles: Mapping[str, Sequence[AngleClip]],
    fd: Fraction,
    duration: Fraction,
) -> list[Problem]:
    """Frame alignment, a contiguous spine as long as the project, no shot on an angle without
    image."""
    problems: list[Problem] = []
    position = Fraction(0)
    for index, segment in enumerate(spine):
        for name in ("offset", "start", "duration"):
            value = getattr(segment, name)
            if not is_frame_aligned(value, fd):
                problems.append(Problem("alignment", f"segment {index}: {name}={value} off frame"))
        if segment.duration <= 0:
            problems.append(Problem("empty", f"segment {index} has no duration"))
        if segment.offset != position:
            problems.append(
                Problem("continuity", f"segment {index} starts at {segment.offset}, not {position}")
            )
        position = segment.offset + segment.duration
        if segment.angle is not None and not _covered(
            angles.get(segment.angle, ()), segment.start, segment.start + segment.duration
        ):
            problems.append(
                Problem(
                    "coverage",
                    f"segment {index}: {segment.angle} has no image in "
                    f"{segment.start}–{segment.start + segment.duration}",
                )
            )
    if position != duration:
        problems.append(Problem("continuity", f"the spine ends at {position}, not {duration}"))
    return problems


def _covered(items: Sequence[AngleClip], start: Fraction, end: Fraction) -> bool:
    """[start, end) lies inside the angle's files, joined end to start."""
    position = start
    for item in sorted(items, key=lambda clip: clip.offset):
        if item.offset > position:
            break
        position = max(position, item.end)
        if position >= end:
            return True
    return position >= end
