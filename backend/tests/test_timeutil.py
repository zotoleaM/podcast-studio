from fractions import Fraction

import pytest

from studio.timeutil import (
    format_clock,
    format_span,
    format_time,
    is_frame_aligned,
    parse_time,
    snap_to_frame,
)

NTSC_30 = Fraction(1001, 30000)
PAL_25 = Fraction(1, 25)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0s", Fraction(0)),
        ("5s", Fraction(5)),
        ("1001/30000s", NTSC_30),
        ("1234/30000s", Fraction(1234, 30000)),
        ("-1/25s", Fraction(-1, 25)),
    ],
)
def test_parse_time(text: str, expected: Fraction) -> None:
    assert parse_time(text) == expected


@pytest.mark.parametrize("text", ["", "s", "5", "abc", "1/0s", "1/2/3s"])
def test_parse_time_rejects_invalid_text(text: str) -> None:
    with pytest.raises(ValueError):
        parse_time(text)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Fraction(0), "0s"),
        (Fraction(5), "5s"),
        (7, "7s"),
        (NTSC_30, "1001/30000s"),
        (Fraction(-1, 25), "-1/25s"),
    ],
)
def test_format_time(value: Fraction | int, expected: str) -> None:
    assert format_time(value) == expected


def test_format_time_refuses_float_because_final_times_must_be_rational() -> None:
    with pytest.raises(TypeError):
        format_time(1.5)  # type: ignore[arg-type]


def test_format_and_parse_are_inverse() -> None:
    value = 1234 * NTSC_30
    assert parse_time(format_time(value)) == value


@pytest.mark.parametrize("frame", [NTSC_30, PAL_25])
@pytest.mark.parametrize("value", [0, 1, 0.1, 12.3456, Fraction(1, 3), 3599.99])
def test_snap_to_frame_is_aligned_and_at_most_half_a_frame_away(
    value: float | Fraction, frame: Fraction
) -> None:
    snapped = snap_to_frame(value, frame)
    assert isinstance(snapped, Fraction)
    assert is_frame_aligned(snapped, frame)
    assert abs(snapped - Fraction(value)) <= frame / 2


def test_snap_to_frame_goes_to_the_nearest_frame() -> None:
    assert snap_to_frame(Fraction(1, 100), PAL_25) == 0
    assert snap_to_frame(Fraction(3, 100), PAL_25) == PAL_25


def test_snap_to_frame_rounds_a_tie_up() -> None:
    assert snap_to_frame(PAL_25 / 2, PAL_25) == PAL_25
    assert snap_to_frame(PAL_25 * 3 / 2, PAL_25) == 2 * PAL_25


def test_snap_to_frame_handles_negative_offsets() -> None:
    assert snap_to_frame(Fraction(-3, 100), PAL_25) == -PAL_25


def test_snap_to_frame_leaves_aligned_times_unchanged() -> None:
    assert snap_to_frame(4321 * NTSC_30, NTSC_30) == 4321 * NTSC_30


def test_is_frame_aligned_detects_a_misaligned_time() -> None:
    assert not is_frame_aligned(Fraction(1, 100), PAL_25)


@pytest.mark.parametrize("frame", [Fraction(0), Fraction(-1, 25)])
def test_non_positive_frame_duration_is_rejected(frame: Fraction) -> None:
    with pytest.raises(ValueError):
        snap_to_frame(1, frame)
    with pytest.raises(ValueError):
        is_frame_aligned(1, frame)


def test_format_clock_is_for_reading() -> None:
    assert format_clock(Fraction(125, 2)) == "01:02"
    assert format_clock(Fraction(0)) == "00:00"


def test_format_span_says_how_long_when_the_clock_cannot() -> None:
    assert format_span(Fraction(30), Fraction(90)) == "00:30–01:30"
    assert format_span(Fraction(0), Fraction(4, 5)) == "00:00 (0.8 s)"
