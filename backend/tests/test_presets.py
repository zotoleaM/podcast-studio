from pathlib import Path

import pytest
from pydantic import ValidationError

from studio.config import ConfigError, EpisodeConfig, StudioConfig
from studio.presets import (
    SubtitlePreset,
    available_presets,
    choose_preset_name,
    hex_to_ass,
    hex_to_fcp,
    load_preset,
    presets_dir,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
REPO_PRESETS = presets_dir(REPO_ROOT)

PRESET_TOML = """
name = "{name}"
font = "Inter"
font_size = 60
text_color = "#FFFFFF"
active_color = "#FFD400"
outline_color = "#000000"
words_per_card = 3
max_chars_per_line = 24
max_lines = 2
"""


def test_the_presets_in_the_repo_are_valid() -> None:
    names = available_presets(REPO_PRESETS)
    assert {"bold-pop", "clean", "karaoke"} <= set(names)
    for name in names:
        assert load_preset(name, REPO_PRESETS).name == name


def test_the_default_preset_exists() -> None:
    load_preset(StudioConfig().subtitles.default_preset, REPO_PRESETS)


def test_unknown_preset_names_the_available_ones(tmp_path: Path) -> None:
    (tmp_path / "a.toml").write_text(PRESET_TOML.format(name="a"), encoding="utf-8")
    with pytest.raises(ConfigError, match="available: a"):
        load_preset("b", tmp_path)


def test_a_preset_whose_name_differs_from_its_file_is_refused(tmp_path: Path) -> None:
    (tmp_path / "a.toml").write_text(PRESET_TOML.format(name="other"), encoding="utf-8")
    with pytest.raises(ConfigError, match="doesn't match"):
        load_preset("a", tmp_path)


def test_bad_values_are_a_config_error(tmp_path: Path) -> None:
    text = PRESET_TOML.format(name="a").replace('"#FFD400"', '"yellow"')
    (tmp_path / "a.toml").write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_preset("a", tmp_path)


def test_unknown_fields_are_refused() -> None:
    fields = {
        "name": "a",
        "font": "Inter",
        "font_size": 60,
        "text_color": "#FFFFFF",
        "active_color": "#FFFFFF",
        "outline_color": "#000000",
        "words_per_card": 3,
        "max_chars_per_line": 24,
        "max_lines": 2,
    }
    SubtitlePreset.model_validate(fields)
    with pytest.raises(ValidationError):
        SubtitlePreset.model_validate(fields | {"colour": "#FFFFFF"})


def test_the_cli_wins_over_the_episode_and_the_episode_over_the_config() -> None:
    config = StudioConfig()
    config.subtitles.default_preset = "clean"
    episode = EpisodeConfig(subtitle_preset="karaoke")
    assert choose_preset_name(config, EpisodeConfig()) == "clean"
    assert choose_preset_name(config, episode) == "karaoke"
    assert choose_preset_name(config, episode, "bold-pop") == "bold-pop"


@pytest.mark.parametrize(
    ("color", "alpha", "expected"),
    [
        ("#FFFFFF", 0, "&H00FFFFFF"),
        ("#000000", 0, "&H00000000"),
        ("#FF0000", 0, "&H000000FF"),  # red is the last byte in ASS
        ("#0000FF", 0, "&H00FF0000"),
        ("#FFD400", 0, "&H0000D4FF"),
        ("#2dd4bf", 0x80, "&H80BFD42D"),
    ],
)
def test_hex_to_ass_reverses_the_channels(color: str, alpha: int, expected: str) -> None:
    assert hex_to_ass(color, alpha) == expected


def test_hex_to_ass_refuses_a_bad_alpha() -> None:
    with pytest.raises(ValueError):
        hex_to_ass("#FFFFFF", 256)


@pytest.mark.parametrize(
    ("color", "expected"),
    [
        ("#FFFFFF", "1 1 1 1"),
        ("#000000", "0 0 0 1"),
        ("#FFD400", "1 0.831373 0 1"),
    ],
)
def test_hex_to_fcp_gives_components_from_0_to_1(color: str, expected: str) -> None:
    assert hex_to_fcp(color) == expected
