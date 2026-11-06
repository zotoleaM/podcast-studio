"""How good a camera's sound is, to choose the reference audio. Pure functions on samples.

The balance between speakers is estimated without knowing who speaks: on a camera next to one
speaker, the level of the speech jumps from second to second by the difference between the voices.
"""

import numpy as np

from studio.models import AudioMeasure, ReferenceScore

MEASURE_RATE = 16_000
FRAME_SECONDS = 0.05
FRAMES_PER_SECOND = 20
SILENCE_DB = -120.0
CLIP_LEVEL = 0.95  # of full scale; a lossy codec rounds a flat top down a little
ACTIVE_MARGIN_DB = 12.0  # a second above the noise floor by this much has speech in it

# What a measurement is worth, from 0 at `worst` to 1 at `best`.
SNR_WORST_DB, SNR_BEST_DB = 10.0, 40.0
CLIPPING_WORST_PERCENT, CLIPPING_BEST_PERCENT = 0.5, 0.0
BALANCE_WORST_DB, BALANCE_BEST_DB = 20.0, 8.0

WEIGHT_SNR = 0.35
WEIGHT_CLIPPING = 0.30
WEIGHT_BALANCE = 0.35


def measure_audio(samples: np.ndarray, rate: int = MEASURE_RATE) -> AudioMeasure:
    frame = round(rate * FRAME_SECONDS)
    count = len(samples) // frame
    if count == 0:
        return AudioMeasure(snr_db=0.0, clipping_percent=0.0, balance_db=None)
    frames = samples[: count * frame].reshape(count, frame)
    rms = np.sqrt(np.mean(np.square(frames, dtype=np.float64), axis=1))
    levels = 20 * np.log10(np.maximum(rms, 10 ** (SILENCE_DB / 20)))
    floor = float(np.percentile(levels, 10))
    speech = float(np.percentile(levels, 95))
    clipped = np.count_nonzero(np.abs(samples) >= CLIP_LEVEL)
    return AudioMeasure(
        snr_db=round(speech - floor, 2),
        clipping_percent=round(100 * clipped / len(samples), 4),
        balance_db=_balance_db(levels, floor),
    )


def score_reference(source: str, measure: AudioMeasure, coverage: float) -> ReferenceScore:
    """One number from the measurements. A track with no speech gets nothing for balance.

    Coverage multiplies: the sound is used for the whole episode, so where a camera wasn't recording
    there is nothing to hear, however good the rest is.
    """
    snr = _worth(measure.snr_db, SNR_WORST_DB, SNR_BEST_DB)
    clipping = _worth(measure.clipping_percent, CLIPPING_WORST_PERCENT, CLIPPING_BEST_PERCENT)
    balance = (
        0.0
        if measure.balance_db is None
        else _worth(measure.balance_db, BALANCE_WORST_DB, BALANCE_BEST_DB)
    )
    quality = WEIGHT_SNR * snr + WEIGHT_CLIPPING * clipping + WEIGHT_BALANCE * balance
    return ReferenceScore(
        source=source,
        score=round(quality * coverage, 3),
        snr_db=measure.snr_db,
        clipping_percent=measure.clipping_percent,
        balance_db=measure.balance_db,
        coverage=round(coverage, 3),
    )


def _balance_db(levels: np.ndarray, floor: float) -> float | None:
    """The spread of the speech level between seconds; None if nothing rises above the noise."""
    seconds = len(levels) // FRAMES_PER_SECOND
    if seconds == 0:
        return None
    per_second = levels[: seconds * FRAMES_PER_SECOND].reshape(seconds, FRAMES_PER_SECOND)
    # The loud part of each second, so that a pause inside it doesn't look like a quieter voice.
    loud = np.percentile(per_second, 90, axis=1)
    active = loud[loud > floor + ACTIVE_MARGIN_DB]
    if len(active) == 0:
        return None
    return round(float(np.percentile(active, 90) - np.percentile(active, 10)), 2)


def _worth(value: float, worst: float, best: float) -> float:
    return float(np.clip((value - worst) / (best - worst), 0.0, 1.0))
