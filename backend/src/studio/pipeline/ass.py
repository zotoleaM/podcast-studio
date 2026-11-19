"""ASS export: the cards of one short, styled by a preset, for FFmpeg to burn in (producer).

Pure functions: nothing here reads or writes files. Times become relative to the start of the
short and are rounded to centiseconds, the resolution of ASS. Every boundary is rounded once, so
the pieces of a card (karaoke durations, one event per word) add up to the card exactly.

Presets are written for a 1080×1920 frame: the font and the outline follow the width, the
vertical margin follows the height. `position`: "bottom" and "lower-third" sit at `margin_v`
above the bottom edge, "center" sits in the middle and ignores it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from math import floor

from studio.models import CaptionCard
from studio.presets import SubtitlePreset, hex_to_ass

BASE_WIDTH = 1080
BASE_HEIGHT = 1920
STYLE_NAME = "Caption"
FADE_MS = 80
POP_MS = 100
POP_FROM_PERCENT = 80
SIDE_MARGIN = 60  # px at 1080 wide, so text never touches the edges
SHADOW_ALPHA = 0x80
ALIGNMENT = {"bottom": 2, "lower-third": 2, "center": 5}
HIDDEN = r"{\alpha&HFF&}"

STYLE_FORMAT = (
    "Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
    "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
    "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding"
)
EVENT_FORMAT = "Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"


@dataclass(frozen=True)
class _Piece:
    """One word of a card, already as it will be shown, on its line."""

    text: str
    line: int


def centiseconds(value: Fraction) -> int:
    """Round to the nearest centisecond; exactly half goes up."""
    return floor(value * 100 + Fraction(1, 2))


def ass_time(cs: int) -> str:
    """Centiseconds → H:MM:SS.CC."""
    if cs < 0:
        raise ValueError(f"ASS times can't be negative: {cs}")
    seconds, hundredths = divmod(cs, 100)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{hundredths:02d}"


def escape(text: str) -> str:
    r"""Make text safe in a Dialogue line: braces open override tags, a backslash starts \N."""
    return (
        text.replace("\\", "∖")
        .replace("{", "(")
        .replace("}", ")")
        .replace("\n", " ")
        .replace("\r", " ")
    )


def color_tag(color: str) -> str:
    r"""#RRGGBB → the value of a \1c override: &HBBGGRR&."""
    return f"&H{hex_to_ass(color)[4:]}&"


def build_ass(
    cards: Sequence[CaptionCard],
    start: Fraction,
    end: Fraction,
    preset: SubtitlePreset,
    width: int,
    height: int,
) -> str:
    """The .ass file for the cards between `start` and `end` of the reference timeline.

    A card cut by the edges of the short keeps only its words inside, with clipped times.
    """
    if end <= start:
        raise ValueError(f"A short must end after it starts: {start}, {end}")
    if width <= 0 or height <= 0:
        raise ValueError(f"Bad frame size: {width}×{height}")
    events: list[str] = []
    for card in cards:
        events.extend(_card_events(card, start, end, preset))
    return (
        "\n".join(
            [*_header(preset, width, height), "", "[Events]", f"Format: {EVENT_FORMAT}", *events]
        )
        + "\n"
    )


def _header(preset: SubtitlePreset, width: int, height: int) -> list[str]:
    across = Fraction(width, BASE_WIDTH)
    down = Fraction(height, BASE_HEIGHT)
    karaoke = preset.animation == "karaoke"
    # In karaoke the sung words take the primary color and the rest the secondary one.
    primary = preset.active_color if karaoke else preset.text_color
    secondary = preset.text_color if karaoke else preset.active_color
    style = [
        STYLE_NAME,
        preset.font,
        _number(preset.font_size * across),
        hex_to_ass(primary),
        hex_to_ass(secondary),
        hex_to_ass(preset.outline_color),
        hex_to_ass(preset.outline_color, SHADOW_ALPHA),
        "-1" if preset.bold else "0",
        "0",
        "0",
        "0",
        "100",
        "100",
        "0",
        "0",
        "1",
        _number(Fraction(str(preset.outline_width)) * across),
        _number(Fraction(str(preset.shadow)) * across),
        str(ALIGNMENT[preset.position]),
        _pixels(SIDE_MARGIN * across),
        _pixels(SIDE_MARGIN * across),
        _pixels(preset.margin_v * down),
        "1",
    ]
    return [
        "[Script Info]",
        "; Podcast Studio subtitles",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",  # the lines are already broken: never wrap again
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        f"Format: {STYLE_FORMAT}",
        f"Style: {','.join(style)}",
    ]


def _pixels(value: Fraction | int) -> str:
    """Margins are whole pixels in ASS."""
    return str(floor(Fraction(value) + Fraction(1, 2)))


def _number(value: Fraction | int) -> str:
    rounded = round(Fraction(value), 2)
    return str(int(rounded)) if rounded.denominator == 1 else f"{float(rounded):g}"


def _card_events(
    card: CaptionCard, start: Fraction, end: Fraction, preset: SubtitlePreset
) -> list[str]:
    inside = [word for word in card.words if word.end > start and word.start < end]
    if not inside:
        return []
    first_line = inside[0].line
    pieces = [
        _Piece(escape(word.text.upper() if preset.uppercase else word.text), word.line - first_line)
        for word in inside
    ]
    # Boundaries: the card's start, then where each next word starts, then the card's end.
    times = [max(inside[0].start, start)] + [word.start for word in inside[1:]]
    times.append(min(inside[-1].end, end))
    bounds = [centiseconds(t - start) for t in times]
    if bounds[-1] <= bounds[0]:
        return []

    if preset.animation == "karaoke":
        return [_dialogue(bounds[0], bounds[-1], _karaoke_text(pieces, bounds))]
    if preset.animation == "word-by-word":
        return [
            _dialogue(bounds[i], bounds[i + 1], _text(pieces, preset, active=i, shown=i + 1))
            for i in range(len(pieces))
            if bounds[i + 1] > bounds[i]
        ]
    if preset.active_color.upper() == preset.text_color.upper():
        tags = _intro(preset) + _outro(preset)
        return [_dialogue(bounds[0], bounds[-1], tags + _text(pieces, preset))]
    spans = [i for i in range(len(pieces)) if bounds[i + 1] > bounds[i]]
    events = []
    for i in spans:
        tags = (_intro(preset) if i == spans[0] else "") + (
            _outro(preset) if i == spans[-1] else ""
        )
        events.append(_dialogue(bounds[i], bounds[i + 1], tags + _text(pieces, preset, active=i)))
    return events


def _intro(preset: SubtitlePreset) -> str:
    if preset.animation == "fade":
        return rf"{{\fad({FADE_MS},0)}}"
    if preset.animation == "pop":
        size = POP_FROM_PERCENT
        return rf"{{\fscx{size}\fscy{size}\t(0,{POP_MS},\fscx100\fscy100)}}"
    return ""


def _outro(preset: SubtitlePreset) -> str:
    return rf"{{\fad(0,{FADE_MS})}}" if preset.animation == "fade" else ""


def _text(
    pieces: Sequence[_Piece],
    preset: SubtitlePreset,
    active: int | None = None,
    shown: int | None = None,
) -> str:
    """The card's lines; the active word in the active color, the words from `shown` on hidden."""
    parts: list[str] = []
    for i, piece in enumerate(pieces):
        if i:
            parts.append(r"\N" if piece.line != pieces[i - 1].line else " ")
        if shown is not None and i == shown:
            parts.append(HIDDEN)
        if i == active and preset.active_color.upper() != preset.text_color.upper():
            parts.append(
                rf"{{\1c{color_tag(preset.active_color)}}}{piece.text}"
                rf"{{\1c{color_tag(preset.text_color)}}}"
            )
        else:
            parts.append(piece.text)
    return "".join(parts)


def _karaoke_text(pieces: Sequence[_Piece], bounds: Sequence[int]) -> str:
    parts: list[str] = []
    for i, piece in enumerate(pieces):
        if i:
            parts.append(r"\N" if piece.line != pieces[i - 1].line else " ")
        parts.append(rf"{{\k{bounds[i + 1] - bounds[i]}}}{piece.text}")
    return "".join(parts)


def _dialogue(start_cs: int, end_cs: int, text: str) -> str:
    return f"Dialogue: 0,{ass_time(start_cs)},{ass_time(end_cs)},{STYLE_NAME},,0,0,0,,{text}"
