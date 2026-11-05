"""Who speaks, from one audio track per speaker (docs/SETUP_DETECTION.md section 3). Pure functions.

Levels are in dB per window, with NaN where a track has no data (it started later or stopped
earlier), so a track's silence before it was recording doesn't count as its background noise.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction

import numpy as np

from studio.config import MicsConfig
from studio.models import SpeakerTurn

SILENCE_DB = -120.0
NOISE_PERCENTILE = 10
OWN_VOICE_PERCENTILE = 95


@dataclass(frozen=True)
class MicParams:
    activity_db: float
    bleed_margin_db: float
    own_voice_margin_db: float
    window: Fraction
    hold: Fraction
    min_turn: Fraction

    @classmethod
    def from_config(cls, config: MicsConfig) -> "MicParams":
        return cls(
            activity_db=config.activity_db,
            bleed_margin_db=config.bleed_margin_db,
            own_voice_margin_db=config.own_voice_margin_db,
            window=Fraction(config.window_ms, 1000),
            hold=Fraction(config.hold_ms, 1000),
            min_turn=Fraction(config.min_turn_ms, 1000),
        )


def empty_timeline(duration: Fraction, rate: int) -> np.ndarray:
    """A track with no data yet, as long as the reference timeline."""
    return np.full(round(duration * rate), np.nan, dtype=np.float32)


def place_on_timeline(
    timeline: np.ndarray, samples: np.ndarray, offset: Fraction, rate: int
) -> None:
    """Copy `samples` to their position; what falls outside the timeline is left out."""
    start = round(offset * rate)
    skip = max(0, -start)
    start = max(0, start)
    count = min(len(samples) - skip, len(timeline) - start)
    if count > 0:
        timeline[start : start + count] = samples[skip : skip + count]


def window_levels(samples: np.ndarray, rate: int, window: Fraction) -> np.ndarray:
    """RMS in dB per window, at least SILENCE_DB. A window with any missing sample is NaN."""
    size = round(window * rate)
    count = len(samples) // size if size else 0
    if count == 0:
        return np.zeros(0, dtype=np.float32)
    frames = samples[: count * size].reshape(count, size).astype(np.float64)
    rms = np.sqrt(np.mean(np.square(frames), axis=1))
    floor = 10 ** (SILENCE_DB / 20)
    with np.errstate(invalid="ignore"):
        return (20 * np.log10(np.where(rms < floor, floor, rms))).astype(np.float32)


def active_windows(levels: Mapping[str, np.ndarray], params: MicParams) -> dict[str, np.ndarray]:
    """Per speaker, the windows in which that speaker's own voice is on their track.

    A track is active when it is all of these:
    - above its own noise by `activity_db`;
    - at most `bleed_margin_db` below the loudest track, so a neighbor's voice is left out while
      two people at similar levels both count, which is a real overlap;
    - at most `own_voice_margin_db` below its owner's usual level, so the voice of someone without
      a microphone, the loudest thing on this track, isn't taken for its owner.
    """
    if not levels:
        return {}
    speakers = list(levels)
    stack = np.vstack([levels[speaker] for speaker in speakers]).astype(np.float64)
    has_data = ~np.isnan(stack)
    filled = np.where(has_data, stack, SILENCE_DB)
    loudest = filled.max(axis=0)

    result: dict[str, np.ndarray] = {}
    for index, speaker in enumerate(speakers):
        track = filled[index]
        real = track[has_data[index]]
        if len(real) == 0:
            result[speaker] = np.zeros(len(track), dtype=bool)
            continue
        above_noise = track > np.percentile(real, NOISE_PERCENTILE) + params.activity_db
        if not above_noise.any():
            result[speaker] = above_noise
            continue
        own_voice = np.percentile(track[above_noise], OWN_VOICE_PERCENTILE)
        result[speaker] = (
            above_noise
            & (track >= loudest - params.bleed_margin_db)
            & (track >= own_voice - params.own_voice_margin_db)
        )
    return result


def windows_to_intervals(
    active: np.ndarray, window: Fraction, hold: Fraction, min_length: Fraction
) -> list[tuple[Fraction, Fraction]]:
    """Runs of active windows, joined over gaps up to `hold`, without those under `min_length`."""
    changes = np.flatnonzero(np.diff(np.concatenate(([False], active, [False])).astype(np.int8)))
    runs = [
        (int(start) * window, int(end) * window)
        for start, end in zip(changes[::2], changes[1::2], strict=True)
    ]
    joined: list[tuple[Fraction, Fraction]] = []
    for start, end in runs:
        if joined and start - joined[-1][1] <= hold:
            joined[-1] = (joined[-1][0], end)
        else:
            joined.append((start, end))
    return [(start, end) for start, end in joined if end - start >= min_length]


def detect_turns(levels: Mapping[str, np.ndarray], params: MicParams) -> list[SpeakerTurn]:
    """The turns of all tracks in time order. Two at once are a real overlap."""
    turns = [
        SpeakerTurn(speaker=speaker, start=start, end=end, source="mic")
        for speaker, active in active_windows(levels, params).items()
        for start, end in windows_to_intervals(active, params.window, params.hold, params.min_turn)
    ]
    return sorted(turns, key=lambda turn: (turn.start, turn.speaker))
