"""The sync math: pure functions over samples and timecodes (docs/SETUP_DETECTION.md §4).

Aligning has two stages. The envelope of the whole clip finds roughly where it belongs, and it
stays reliable across different microphones, gains and rooms. Short windows of the waveform then
fix the exact sample near both ends of the clip, which also measures the drift between them.

A match is accepted on either kind of evidence: an envelope peak that stands out on its own, which
needs a long enough clip, or a strong waveform correlation, which a short clip can still reach.
Either way, a match whose two ends imply more drift than any real clock has is rejected.
"""

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from fractions import Fraction
from math import floor

import numpy as np
from scipy.signal import correlate, correlation_lags

ENVELOPE_RATE = 100
MIN_ENVELOPE_OVERLAP_SECONDS = 2.0
MIN_ENVELOPE_OVERLAP_RATIO = 0.25
# A peak is enough on its own when it stands this far above the spread of all the other lags.
STRONG_ENVELOPE_PEAK = 7.0
STRONG_ENVELOPE_CORRELATION = 0.25
ROUGH_CANDIDATES = 5
ROUGH_CANDIDATE_SPACING_SECONDS = 1.0
LOG_FLOOR_RATIO = 1e-2

FINE_WINDOW_SECONDS = 2.0
FINE_SEARCH_SECONDS = 0.5
FINE_REGION_SECONDS = 60.0
FINE_CANDIDATES = 5
MIN_FINE_CORRELATION = 0.1
MIN_FINE_PEAK = 6.0
# A waveform correlation this strong confirms a weak envelope peak.
CONFIRMING_FINE_CORRELATION = 0.3
# Below this distance between the two measurements, a drift value would be mostly noise.
MIN_DRIFT_BASELINE_SECONDS = 5.0
# Real clocks drift by tens of parts per million; a match whose ends disagree by more than this is a
# false one (ep02: a file that didn't overlap the reference "matched" with 0.7 % drift).
MAX_DRIFT_RATIO = Fraction(5, 1000)

TIMECODE_PATTERN = re.compile(r"^(\d{1,2}):(\d{2}):(\d{2})([:;.,])(\d{2,3})$")
DROP_FRAME_SEPARATORS = {";", ",", "."}


@dataclass(frozen=True)
class _FinePoint:
    """One exact measurement: at this position in the clip, the offset was `local` samples."""

    position: int
    local: int
    strength: float


@dataclass(frozen=True)
class ClipAlignment:
    """Where a clip's first sample falls on the reference, and how much it moves along the clip."""

    offset: Fraction
    drift_seconds: Fraction | None  # the offset's change over the clip; None if not measurable


def align_clip(clip: np.ndarray, reference: np.ndarray, rate: int) -> ClipAlignment | None:
    """Align a mono clip against the mono reference. None if the audio doesn't match."""
    for rough, strong in _rough_candidates(clip, reference, rate):
        points = [
            point
            for region in _regions(len(clip), rough, len(reference), rate)
            if (point := _first_fine_point(clip, reference, rate, rough, region)) is not None
        ]
        if strong or any(point.strength >= CONFIRMING_FINE_CORRELATION for point in points):
            alignment = _alignment_from_points(points, rough, len(clip), rate)
            if _plausible_drift(alignment, len(clip), rate):
                return alignment
    return None


def _plausible_drift(alignment: ClipAlignment, clip_length: int, rate: int) -> bool:
    if alignment.drift_seconds is None or clip_length == 0:
        return True
    return abs(alignment.drift_seconds) <= MAX_DRIFT_RATIO * Fraction(clip_length, rate)


def drift_in_frames(drift_seconds: Fraction | None, fps: Fraction) -> float | None:
    return None if drift_seconds is None else float(drift_seconds * fps)


def parse_timecode(timecode: str, fps: Fraction) -> Fraction:
    """A camera timecode as elapsed real time since 00:00:00:00, drop-frame included."""
    match = TIMECODE_PATTERN.match(timecode)
    if match is None:
        raise ValueError(f"Invalid timecode: {timecode!r}")
    hours, minutes, seconds, separator, frames = match.groups()
    nominal = round(fps)
    if int(frames) >= nominal:
        raise ValueError(f"Invalid timecode for {nominal} fps: {timecode!r}")
    total_minutes = int(hours) * 60 + int(minutes)
    count = (total_minutes * 60 + int(seconds)) * nominal + int(frames)
    if separator in DROP_FRAME_SEPARATORS:
        count -= (nominal // 15) * (total_minutes - total_minutes // 10)
    return count / fps


def timecode_offset(
    timecode: str, anchor: str, fps: Fraction, anchor_fps: Fraction, max_seconds: float
) -> Fraction | None:
    """Offset between two timecodes, or None if it is too large to be the same recording."""
    difference = parse_timecode(timecode, fps) - parse_timecode(anchor, anchor_fps)
    return difference if abs(difference) <= Fraction(max_seconds) else None


def coverage_gaps(
    spans: Iterable[tuple[Fraction, Fraction]], timeline_end: Fraction, *, min_gap: Fraction
) -> list[tuple[Fraction, Fraction]]:
    """The holes of at least `min_gap` in [0, timeline_end] that no span covers."""
    gaps = []
    covered_until = Fraction(0)
    for start, end in sorted(spans):
        if start - covered_until >= min_gap:
            gaps.append((covered_until, start))
        covered_until = max(covered_until, end)
    if timeline_end - covered_until >= min_gap:
        gaps.append((covered_until, timeline_end))
    return gaps


def _alignment_from_points(
    points: Sequence[_FinePoint], rough: int, clip_length: int, rate: int
) -> ClipAlignment:
    if not points:
        return ClipAlignment(Fraction(rough, rate), None)
    first, last = points[0], points[-1]
    if (last.position - first.position) / rate < MIN_DRIFT_BASELINE_SECONDS:
        return ClipAlignment(Fraction(first.local, rate), None)
    slope = Fraction(last.local - first.local, last.position - first.position)
    offset = _nearest_sample(first.local - slope * first.position, rate)
    return ClipAlignment(offset, slope * clip_length / rate)


def _rough_candidates(clip: np.ndarray, reference: np.ndarray, rate: int) -> list[tuple[int, bool]]:
    """The likely positions in samples from the envelopes, best first, each with "strong"."""
    hop = rate // ENVELOPE_RATE
    clip_envelope = _log_envelope(clip, hop)
    reference_envelope = _log_envelope(reference, hop)
    if clip_envelope is None or reference_envelope is None:
        return []
    shorter = min(len(clip_envelope), len(reference_envelope))
    min_overlap = min(
        shorter,
        max(
            int(MIN_ENVELOPE_OVERLAP_SECONDS * ENVELOPE_RATE),
            int(shorter * MIN_ENVELOPE_OVERLAP_RATIO),
        ),
    )
    lags, correlations, overlaps = _normalized_correlation(
        clip_envelope, reference_envelope, min_overlap
    )
    if len(lags) == 0:
        return []
    # Comparable across overlaps: unrelated signals correlate about 1/sqrt(overlap) by chance.
    scores = correlations * np.sqrt(overlaps)
    spacing = ROUGH_CANDIDATE_SPACING_SECONDS * ENVELOPE_RATE
    candidates: list[tuple[int, bool]] = []
    chosen: list[int] = []
    for index in np.argsort(scores)[::-1]:
        lag = int(lags[index])
        if any(abs(lag - other) < spacing for other in chosen):
            continue
        strong = not candidates and (
            correlations[index] >= STRONG_ENVELOPE_CORRELATION
            and _peak_height(scores, int(index)) >= STRONG_ENVELOPE_PEAK
        )
        chosen.append(lag)
        candidates.append((lag * hop, bool(strong)))
        if len(candidates) == ROUGH_CANDIDATES:
            break
    return candidates


def _log_envelope(signal: np.ndarray, hop: int) -> np.ndarray | None:
    """Mean-removed log energy per hop, floored so that a noise floor adds no pattern."""
    count = len(signal) // hop
    if count == 0:
        return None
    frames = np.abs(signal[: count * hop]).reshape(count, hop).mean(axis=1)
    loud = float(np.percentile(frames, 95))
    if loud <= 0:
        return None
    envelope = np.log(np.maximum(frames, loud * LOG_FLOOR_RATIO))
    envelope -= envelope.mean()
    return envelope if float(envelope.std()) > 0 else None


def _normalized_correlation(
    needle: np.ndarray, haystack: np.ndarray, min_overlap: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """For each lag with enough overlap: the lag, the correlation and the overlap, in samples.

    A lag is where needle[0] falls in the haystack. Each lag is normalized over its own overlap,
    so that a clip extending past the reference isn't penalized.
    """
    raw = correlate(haystack, needle, mode="full", method="fft")
    lags = correlation_lags(len(haystack), len(needle), mode="full")
    needle_start = np.maximum(0, -lags)
    needle_end = np.minimum(len(needle), len(haystack) - lags)
    overlaps = needle_end - needle_start
    keep = overlaps >= max(min_overlap, 1)
    lags, needle_start, needle_end, overlaps, raw = (
        lags[keep],
        needle_start[keep],
        needle_end[keep],
        overlaps[keep],
        raw[keep],
    )
    needle_energy = _energy_between(needle, needle_start, needle_end)
    haystack_energy = _energy_between(haystack, needle_start + lags, needle_end + lags)
    denominator = np.sqrt(needle_energy * haystack_energy)
    correlations = np.divide(raw, denominator, out=np.zeros_like(raw), where=denominator > 0)
    return lags, correlations, overlaps


def _energy_between(signal: np.ndarray, starts: np.ndarray, ends: np.ndarray) -> np.ndarray:
    cumulative = np.concatenate(([0.0], np.cumsum(np.square(signal, dtype=np.float64))))
    return np.maximum(cumulative[ends] - cumulative[starts], 0.0)


def _peak_height(scores: np.ndarray, best: int) -> float:
    """How many robust standard deviations the peak stands above the typical lag."""
    median = float(np.median(scores))
    spread = 1.4826 * float(np.median(np.abs(scores - median)))
    if spread <= 0:
        return float("inf")
    return (float(scores[best]) - median) / spread


def _regions(
    clip_length: int, rough: int, reference_length: int, rate: int
) -> Sequence[tuple[int, int]]:
    """The start and the end of the part of the clip that the reference also covers."""
    first = max(0, -rough)
    last = min(clip_length, reference_length - rough)
    span = last - first
    if span <= 0:
        return []
    size = min(int(FINE_REGION_SECONDS * rate), max(span // 2, 1))
    return [(first, first + size), (last - size, last)]


def _first_fine_point(
    clip: np.ndarray, reference: np.ndarray, rate: int, rough: int, region: tuple[int, int]
) -> _FinePoint | None:
    for start, end in _loudest_windows(clip, rate, region):
        found = _fine_offset(clip[start:end], reference, rate, rough + start)
        if found is not None:
            position, strength = found
            return _FinePoint((start + end) // 2, position - start, strength)
    return None


def _loudest_windows(
    clip: np.ndarray, rate: int, region: tuple[int, int]
) -> Iterator[tuple[int, int]]:
    """Non-overlapping windows in the region, from the loudest one down."""
    region_start, region_end = region
    window = min(int(FINE_WINDOW_SECONDS * rate), region_end - region_start)
    if window <= 0:
        return
    step = max(window // 2, 1)
    starts = list(range(region_start, region_end - window + 1, step))
    energies = [float(np.mean(np.square(clip[start : start + window]))) for start in starts]
    taken: list[int] = []
    for index in np.argsort(energies)[::-1]:
        start = starts[int(index)]
        if energies[int(index)] <= 0:
            return
        if any(abs(start - other) < window for other in taken):
            continue
        taken.append(start)
        yield start, start + window
        if len(taken) == FINE_CANDIDATES:
            return


def _fine_offset(
    window: np.ndarray, reference: np.ndarray, rate: int, expected: int
) -> tuple[int, float] | None:
    """The window's exact position in the reference around `expected`, and its correlation."""
    search = int(FINE_SEARCH_SECONDS * rate)
    low = max(0, expected - search)
    high = min(len(reference), expected + len(window) + search)
    if high - low < len(window):
        return None
    needle = window.astype(np.float64) - float(np.mean(window))
    haystack = reference[low:high].astype(np.float64) - float(np.mean(reference[low:high]))
    lags, correlations, _ = _normalized_correlation(needle, haystack, len(needle))
    if len(lags) == 0:
        return None
    # Polarity depends on the microphone, so a negative peak counts as much as a positive one.
    strengths = np.abs(correlations)
    best = int(np.argmax(strengths))
    if strengths[best] < MIN_FINE_CORRELATION or _peak_height(strengths, best) < MIN_FINE_PEAK:
        return None
    return low + int(lags[best]), float(strengths[best])


def _nearest_sample(value: Fraction, rate: int) -> Fraction:
    return Fraction(floor(value + Fraction(1, 2)), rate)
