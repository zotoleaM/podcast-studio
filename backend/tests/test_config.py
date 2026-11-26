import tomllib
from pathlib import Path

import pytest
from conftest import REPO_ROOT

from studio.config import (
    ConfigError,
    EpisodeConfig,
    StudioConfig,
    episode_file,
    find_root,
    job_dir,
    load_answers,
    load_config,
    load_episode,
)


def test_defaults_are_exactly_the_values_in_the_example_file() -> None:
    with (REPO_ROOT / "config" / "studio.example.toml").open("rb") as file:
        example = StudioConfig.model_validate(tomllib.load(file))
    assert example == StudioConfig()


def test_episode_example_is_valid() -> None:
    with (REPO_ROOT / "config" / "episode.example.toml").open("rb") as file:
        episode = EpisodeConfig.model_validate(tomllib.load(file))
    assert [speaker.id for speaker in episode.speakers] == ["host", "guest"]


def test_commented_episode_overrides_are_valid() -> None:
    episode = EpisodeConfig.model_validate(
        {
            "speakers": [{"id": "host", "mic": "recorder.wav#1", "camera": "cam_wide"}],
            "sources": {
                "cam_wide": {"files": ["C0001.MP4", "C0002.MP4"], "role": "wide"},
                "cam_a": {"files": ["cam_a.mp4"], "role": "single", "offset_seconds": 2.35},
            },
        }
    )
    assert episode.sources["cam_a"].offset_seconds == 2.35


def test_missing_config_gives_the_defaults(tmp_path: Path) -> None:
    assert load_config(tmp_path) == StudioConfig()


def test_config_file_overrides_only_what_it_sets(tmp_path: Path) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "studio.toml").write_text("[edit]\nmin_shot = 9.0\n", encoding="utf-8")
    config = load_config(tmp_path)
    assert config.edit.min_shot == 9.0
    assert config.edit.min_turn == StudioConfig().edit.min_turn


@pytest.mark.parametrize(
    ("content", "problem"),
    [("[edit]\nmin_shoot = 9.0\n", "unknown key"), ("[edit\n", "invalid TOML")],
)
def test_bad_config_is_a_clear_error_naming_the_file(
    tmp_path: Path, content: str, problem: str
) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "studio.toml").write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError, match="studio.toml"):
        load_config(tmp_path)


def test_folder_without_episode_toml_is_valid(tmp_path: Path) -> None:
    assert load_episode(tmp_path) == EpisodeConfig()


def test_episode_toml_is_read_from_the_folder(tmp_path: Path) -> None:
    (tmp_path / "episode.toml").write_text('title = "Episodul 1"\n', encoding="utf-8")
    assert load_episode(tmp_path).title == "Episodul 1"


def test_bad_episode_toml_is_a_clear_error_naming_the_file(tmp_path: Path) -> None:
    (tmp_path / "episode.toml").write_text('titel = "x"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="episode.toml"):
        load_episode(tmp_path)


def test_relative_work_dir_is_under_the_root_whatever_the_current_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    root = Path("/some/root")
    assert job_dir(StudioConfig(), root, "ep01") == root / "work" / "ep01"


def test_absolute_work_dir_is_kept(tmp_path: Path) -> None:
    config = StudioConfig.model_validate({"paths": {"work_dir": str(tmp_path)}})
    assert job_dir(config, Path("/some/root"), "ep01") == tmp_path / "ep01"


def test_find_root_is_the_repo_whatever_the_current_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("STUDIO_ROOT", raising=False)
    monkeypatch.chdir(tmp_path)
    assert find_root() == REPO_ROOT


def test_find_root_can_be_overridden(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STUDIO_ROOT", str(tmp_path))
    assert find_root() == tmp_path


def test_missing_answers_are_empty(tmp_path: Path) -> None:
    assert load_answers(tmp_path) == {}


def test_answers_are_read(tmp_path: Path) -> None:
    (tmp_path / "answers.json").write_text('{"q1": "a"}', encoding="utf-8")
    assert load_answers(tmp_path) == {"q1": "a"}


def test_the_episode_file_in_the_repo_wins_as_a_whole(tmp_path: Path) -> None:
    source = tmp_path / "footage" / "ep01"
    source.mkdir(parents=True)
    (source / "episode.toml").write_text('title = "folder"\nglossary = ["x"]\n', encoding="utf-8")
    (tmp_path / "episodes").mkdir()
    in_repo = tmp_path / "episodes" / "ep01.toml"
    in_repo.write_text('title = "repo"\n', encoding="utf-8")

    assert episode_file(source, tmp_path) == in_repo
    episode = load_episode(source, tmp_path)
    assert episode.title == "repo"
    assert episode.glossary == []


def test_without_a_file_in_the_repo_the_folder_is_used(tmp_path: Path) -> None:
    source = tmp_path / "ep01"
    source.mkdir()
    (source / "episode.toml").write_text('title = "folder"\n', encoding="utf-8")
    assert load_episode(source, tmp_path).title == "folder"
    assert load_episode(source).title == "folder"


def test_no_file_anywhere_is_fine(tmp_path: Path) -> None:
    assert load_episode(tmp_path, tmp_path) == EpisodeConfig()


def test_a_broken_file_in_the_repo_is_a_config_error(tmp_path: Path) -> None:
    source = tmp_path / "ep01"
    source.mkdir()
    (tmp_path / "episodes").mkdir()
    (tmp_path / "episodes" / "ep01.toml").write_text("unknown_key = 1\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_episode(source, tmp_path)


def test_the_fillers_follow_the_language_spoken_in_the_episode() -> None:
    from studio.config import EpisodeConfig, episode_fillers

    config = StudioConfig()
    assert "ăă" in episode_fillers(config, EpisodeConfig())  # Romanian by default
    english = episode_fillers(config, EpisodeConfig(language="en"))
    assert "um" in english and "ăă" not in english
    # a language without a list of its own uses the default one
    assert episode_fillers(config, EpisodeConfig(language="de")) == config.subtitles.fillers
