"""Rational time helpers. Final times are always Fractions, never floats."""

from fractions import Fraction
from math import floor


def parse_time(text: str) -> Fraction:
    """Parse an "N/Ds" or "Ns" time, as used in FCPXML and sync.json."""
    if not text.endswith("s"):
        raise ValueError(f"Invalid time: {text!r}")
    try:
        return Fraction(text[:-1])
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError(f"Invalid time: {text!r}") from exc


def format_time(value: Fraction | int) -> str:
    """Format a time as "N/Ds", or "Ns" when it is a whole number of seconds."""
    if not isinstance(value, Fraction | int):
        raise TypeError(f"Final times must be rational, got {type(value).__name__}")
    value = Fraction(value)
    if value.denominator == 1:
        return f"{value.numerator}s"
    return f"{value.numerator}/{value.denominator}s"


def format_clock(seconds: Fraction) -> str:
    """A time for people to read, "MM:SS": for messages only, never for a result."""
    whole = int(seconds)
    return f"{whole // 60:02d}:{whole % 60:02d}"


def format_span(start: Fraction, end: Fraction) -> str:
    """An interval for people to read. Under a clock's resolution, it says how long it is."""
    first, last = format_clock(start), format_clock(end)
    return f"{first} ({float(end - start):.1f} s)" if first == last else f"{first}–{last}"


def snap_to_frame(value: Fraction | float, frame_duration: Fraction) -> Fraction:
    """Return the frame boundary nearest to `value`; a time exactly between two goes up."""
    _check_frame_duration(frame_duration)
    return floor(Fraction(value) / frame_duration + Fraction(1, 2)) * frame_duration


def is_frame_aligned(value: Fraction | int, frame_duration: Fraction) -> bool:
    """True if `value` is an integer multiple of `frame_duration`."""
    _check_frame_duration(frame_duration)
    return (Fraction(value) / frame_duration).denominator == 1


def _check_frame_duration(frame_duration: Fraction) -> None:
    if frame_duration <= 0:
        raise ValueError(f"Frame duration must be positive, got {frame_duration}")
