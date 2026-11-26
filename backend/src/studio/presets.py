"""Subtitle presets: presets/subtitles/<name>.toml, and their colors for ASS and for FCP.

A preset describes the style once (docs/SUBTITLES.md). Its sizes are written for a 1080×1920
frame; ass.py scales them to the other short formats.
"""

import tomllib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from studio.config import ConfigError, EpisodeConfig, StudioConfig
from studio.models import StrictModel

PRESETS_DIR = Path("presets") / "subtitles"
# Flat, because libass reads fontsdir without its subfolders; the licenses sit in licenses/.
FONTS_DIR = Path("assets") / "fonts"
FONT_SUFFIXES = (".ttf", ".otf")

HexColor = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]
Position = Literal["bottom", "center", "lower-third"]
Animation = Literal["none", "fade", "pop", "karaoke", "word-by-word"]


class SubtitlePreset(StrictModel):
    name: str
    font: str
    font_size: int = Field(gt=0)
    bold: bool = False
    uppercase: bool = False
    text_color: HexColor
    active_color: HexColor
    outline_color: HexColor
    outline_width: float = Field(default=0, ge=0)
    shadow: float = Field(default=0, ge=0)
    position: Position = "bottom"
    margin_v: int = Field(default=0, ge=0)
    words_per_card: int = Field(ge=1)
    max_chars_per_line: int = Field(ge=1)
    max_lines: int = Field(ge=1)
    animation: Animation = "none"


def presets_dir(root: Path) -> Path:
    return root / PRESETS_DIR


def fonts_dir(root: Path) -> Path:
    return root / FONTS_DIR


def font_files(font: str, directory: Path) -> list[Path]:
    """A family's files in assets/fonts/, named as Google Fonts does: "Open Sans" → OpenSans-Bold.ttf."""
    prefix = f"{font.replace(' ', '')}-".casefold()
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file()
        and path.suffix.casefold() in FONT_SUFFIXES
        and path.name.casefold().startswith(prefix)
    )


def available_presets(directory: Path) -> list[str]:
    return sorted(path.stem for path in directory.glob("*.toml"))


def load_preset(name: str, directory: Path) -> SubtitlePreset:
    """Read one preset. A file whose `name` differs from its file name is a mistake, not a guess."""
    path = directory / f"{name}.toml"
    if not path.is_file():
        known = ", ".join(available_presets(directory)) or "none"
        raise ConfigError(f"No subtitle preset {name!r} in {directory} (available: {known})")
    try:
        with path.open("rb") as file:
            preset = SubtitlePreset.model_validate(tomllib.load(file))
    except (tomllib.TOMLDecodeError, ValidationError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    if preset.name != name:
        raise ConfigError(f"{path}: name = {preset.name!r} doesn't match the file name")
    return preset


def choose_preset_name(
    config: StudioConfig, episode: EpisodeConfig, requested: str | None = None
) -> str:
    """The CLI wins over the episode, the episode over studio.toml."""
    return requested or episode.subtitle_preset or config.subtitles.default_preset


def _channels(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def hex_to_ass(color: str, alpha: int = 0) -> str:
    """#RRGGBB → &HAABBGGRR. In ASS the alpha is inverted: 00 is opaque, FF invisible."""
    if not 0 <= alpha <= 255:
        raise ValueError(f"Alpha must be 0–255, got {alpha}")
    red, green, blue = _channels(color)
    return f"&H{alpha:02X}{blue:02X}{green:02X}{red:02X}"


def hex_to_fcp(color: str) -> str:
    """#RRGGBB → "r g b a" with components 0–1, as a color parameter in an FCPXML title.

    The exact number format gets checked against reference_title.fcpxml when it exists.
    """
    return " ".join(f"{value / 255:.6g}" for value in (*_channels(color), 255))
