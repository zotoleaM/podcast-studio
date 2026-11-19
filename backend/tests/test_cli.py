"""End to end through the CLI. STUDIO_ROOT keeps everything inside a temporary folder."""

import hashlib
import json
import os
import pty
import select
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from typer.testing import CliRunner

from studio.cli import app

runner = CliRunner()
REPO_PRESETS = Path(__file__).resolve().parents[2] / "presets"
ReadEvents = Callable[[Path], list[dict]]


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    project = tmp_path / "project"
    project.mkdir()
    shutil.copytree(REPO_PRESETS, project / "presets")  # part of the repo, like config/
    monkeypatch.setenv("STUDIO_ROOT", str(project))
    return project


def make_folder(base: Path, files: dict[str, bytes] | None = None) -> Path:
    folder = base / "episode"
    folder.mkdir()
    for name, content in (files or {}).items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return folder


def snapshot(folder: Path) -> dict[str, tuple[str, int]]:
    return {
        str(path.relative_to(folder)): (
            hashlib.sha256(path.read_bytes()).hexdigest(),
            path.stat().st_mtime_ns,
        )
        for path in folder.rglob("*")
        if path.is_file()
    }


def test_help_lists_the_commands() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "run" in result.output
    assert "step" in result.output


FOLDERS = {
    "empty": {},
    "unrelated_files": {"notes.txt": b"nimic", "sub/poza.jpg": b"\xff\xd8"},
    "fake_media": {"cam_a.mp4": b"not really a video", "mic.wav": b"nope"},
}


@pytest.mark.parametrize(
    "files",
    [
        pytest.param(FOLDERS["empty"], id="empty"),
        pytest.param(FOLDERS["unrelated_files"], id="unrelated_files"),
        # ffprobe really runs on these; without it the job stops, as it should.
        pytest.param(FOLDERS["fake_media"], id="fake_media", marks=pytest.mark.media),
    ],
)
def test_run_works_on_any_folder_and_writes_valid_events(
    root: Path, tmp_path: Path, files: dict[str, bytes], read_valid_events: ReadEvents
) -> None:
    folder = make_folder(tmp_path, files)
    result = runner.invoke(app, ["run", str(folder), "--job", "test", "--yes"])
    assert result.exit_code == 0, result.output
    events = read_valid_events(root / "work" / "test" / "events.jsonl")
    assert events[0]["type"] == "job_started"
    assert events[-1]["type"] == "job_done"
    assert {e["job_id"] for e in events} == {"test"}


@pytest.mark.parametrize("files", FOLDERS.values(), ids=FOLDERS.keys())
def test_the_source_folder_stays_untouched(
    root: Path, tmp_path: Path, files: dict[str, bytes]
) -> None:
    folder = make_folder(tmp_path, files)
    before = snapshot(folder)
    runner.invoke(app, ["run", str(folder), "--job", "test", "--yes"])
    assert snapshot(folder) == before


def test_work_goes_to_the_root_whatever_the_current_folder(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = make_folder(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    runner.invoke(app, ["run", str(folder), "--job", "test", "--yes"])
    assert (root / "work" / "test" / "events.jsonl").exists()
    assert list(elsewhere.iterdir()) == []


def test_relative_source_is_resolved(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_folder(tmp_path)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["run", "episode", "--job", "test", "--yes"])
    assert result.exit_code == 0, result.output
    report = (root / "work" / "test" / "out" / "report.md").read_text(encoding="utf-8")
    assert str(tmp_path / "episode") in report


def test_run_writes_the_report_with_the_yes_decision_and_the_warning(
    root: Path, tmp_path: Path
) -> None:
    runner.invoke(app, ["run", str(make_folder(tmp_path)), "--job", "test", "--yes"])
    report = (root / "work" / "test" / "out" / "report.md").read_text(encoding="utf-8")
    assert "N-am găsit niciun fișier media" in report
    assert "--yes" in report
    assert "Opțiunea A" in report


def test_a_broken_ffprobe_stops_the_job_and_the_report_shows_the_real_error(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tools = tmp_path / "bin"
    tools.mkdir()
    ffprobe = tools / "ffprobe"
    ffprobe.write_text(
        "#!/bin/sh\necho 'dyld: Library not loaded: libx265.dylib' >&2\nkill -ABRT $$\n",
        encoding="utf-8",
    )
    ffprobe.chmod(0o755)
    monkeypatch.setenv("PATH", str(tools))
    folder = make_folder(tmp_path, {"cam.mp4": b"a video"})

    result = runner.invoke(app, ["run", str(folder), "--job", "test", "--yes"])

    assert result.exit_code == 1
    report = (root / "work" / "test" / "out" / "report.md").read_text(encoding="utf-8")
    assert "ffprobe nu pornește: dyld: Library not loaded: libx265.dylib" in report
    assert "Raport parțial" in report
    assert "N-am găsit" not in report


def test_a_folder_of_broken_files_continues_and_the_report_has_the_whole_error(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The warning has to fit in an event; the report keeps all of it."""
    tools = tmp_path / "bin"
    tools.mkdir()
    long_error = "Invalid data " + "x" * 200 + " the end"
    ffprobe = tools / "ffprobe"
    ffprobe.write_text(
        f'#!/bin/sh\nif [ "$1" = "-version" ]; then exit 0; fi\necho "{long_error}" >&2\nexit 1\n',
        encoding="utf-8",
    )
    ffprobe.chmod(0o755)
    monkeypatch.setenv("PATH", str(tools))
    folder = make_folder(tmp_path, {"cam.mp4": b"a video"})

    result = runner.invoke(app, ["run", str(folder), "--job", "test", "--yes"])

    assert result.exit_code == 0, result.output
    report = (root / "work" / "test" / "out" / "report.md").read_text(encoding="utf-8")
    assert "## Fișiere care n-au putut fi citite" in report
    assert long_error in report
    assert "Nu pot citi cam.mp4" in report
    assert "N-am găsit" not in report


def test_without_a_terminal_and_without_yes_it_stops_clearly(
    root: Path, tmp_path: Path, read_valid_events: ReadEvents
) -> None:
    result = runner.invoke(app, ["run", str(make_folder(tmp_path)), "--job", "test"])
    assert result.exit_code == 1
    assert "--yes" in result.output
    events = read_valid_events(root / "work" / "test" / "events.jsonl")
    assert events[-1]["type"] == "error"
    assert not (root / "work" / "test" / "answers.json").exists()


def test_after_stopping_at_the_question_a_run_with_yes_finishes(
    root: Path, tmp_path: Path, read_valid_events: ReadEvents
) -> None:
    folder = make_folder(tmp_path)
    runner.invoke(app, ["run", str(folder), "--job", "test"])
    result = runner.invoke(app, ["run", str(folder), "--job", "test", "--yes"])
    assert result.exit_code == 0, result.output
    events = read_valid_events(root / "work" / "test" / "events.jsonl")
    assert [e["seq"] for e in events] == list(range(len(events)))
    assert events[-1]["type"] == "job_done"


def test_second_run_needs_no_yes_because_the_answer_is_saved(root: Path, tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    runner.invoke(app, ["run", str(folder), "--job", "test", "--yes"])
    (root / "work" / "test" / "dummy" / "shorts_approval.json").unlink()
    result = runner.invoke(app, ["run", str(folder), "--job", "test"])
    assert result.exit_code == 0, result.output


def test_missing_folder_is_a_clear_error_and_creates_nothing(root: Path, tmp_path: Path) -> None:
    result = runner.invoke(app, ["run", str(tmp_path / "nope"), "--job", "test"])
    assert result.exit_code == 2
    assert "nu există" in result.output
    assert not (root / "work").exists()


def test_a_file_instead_of_a_folder_is_a_clear_error(root: Path, tmp_path: Path) -> None:
    file = tmp_path / "video.mp4"
    file.write_bytes(b"")
    result = runner.invoke(app, ["run", str(file), "--job", "test"])
    assert result.exit_code == 2
    assert "nu există" in result.output


@pytest.mark.parametrize("job", ["../evil", "a b", "ă", "a/b", ""])
def test_invalid_job_id_is_refused_and_creates_nothing(
    root: Path, tmp_path: Path, job: str
) -> None:
    result = runner.invoke(app, ["run", str(make_folder(tmp_path)), "--job", job, "--yes"])
    assert result.exit_code == 2
    assert "job" in result.output.lower()
    assert not (root / "work").exists()


def test_a_job_stays_bound_to_its_folder(root: Path, tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first, second = make_folder(tmp_path / "a"), make_folder(tmp_path / "b")
    runner.invoke(app, ["run", str(first), "--job", "test", "--yes"])
    result = runner.invoke(app, ["run", str(second), "--job", "test", "--yes"])
    assert result.exit_code == 1
    assert str(first) in result.output


def test_bad_config_is_a_clear_error(root: Path, tmp_path: Path) -> None:
    (root / "config").mkdir()
    (root / "config" / "studio.toml").write_text("[edit]\nmin_shoot = 1\n", encoding="utf-8")
    result = runner.invoke(app, ["run", str(make_folder(tmp_path)), "--job", "test", "--yes"])
    assert result.exit_code == 1
    assert "studio.toml" in result.output


def test_bad_episode_toml_is_a_clear_error(root: Path, tmp_path: Path) -> None:
    folder = make_folder(tmp_path, {"episode.toml": b'titel = "x"\n'})
    result = runner.invoke(app, ["run", str(folder), "--job", "test", "--yes"])
    assert result.exit_code == 1
    assert "episode.toml" in result.output


def test_custom_work_dir_from_config_is_used(root: Path, tmp_path: Path) -> None:
    (root / "config").mkdir()
    (root / "config" / "studio.toml").write_text('[paths]\nwork_dir = "alt"\n', encoding="utf-8")
    runner.invoke(app, ["run", str(make_folder(tmp_path)), "--job", "test", "--yes"])
    assert (root / "alt" / "test" / "events.jsonl").exists()


def test_force_runs_everything_again(
    root: Path, tmp_path: Path, read_valid_events: ReadEvents
) -> None:
    folder = make_folder(tmp_path)
    runner.invoke(app, ["run", str(folder), "--job", "test", "--yes"])
    path = root / "work" / "test" / "events.jsonl"
    started = sum(e["type"] == "task_started" for e in read_valid_events(path))
    runner.invoke(app, ["run", str(folder), "--job", "test", "--yes", "--force"])
    assert sum(e["type"] == "task_started" for e in read_valid_events(path)) == 2 * started


def test_step_runs_a_single_step(root: Path, tmp_path: Path, read_valid_events: ReadEvents) -> None:
    folder = make_folder(tmp_path)
    result = runner.invoke(app, ["step", "setup", "--job", "ep01", "--source", str(folder)])
    assert result.exit_code == 0, result.output
    events = read_valid_events(root / "work" / "ep01" / "events.jsonl")
    assert "job_started" not in [e["type"] for e in events]
    assert (root / "work" / "ep01" / "setup.json").exists()
    assert not (root / "work" / "ep01" / "dummy").exists()


def test_step_can_reuse_the_source_of_the_job(root: Path, tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    runner.invoke(app, ["step", "setup", "--job", "ep01", "--source", str(folder)])
    result = runner.invoke(app, ["step", "ingest", "--job", "ep01"])
    assert result.exit_code == 0, result.output
    assert (root / "work" / "ep01" / "sync.json").exists()


def test_step_of_a_new_job_needs_a_source(root: Path) -> None:
    result = runner.invoke(app, ["step", "setup", "--job", "ep01"])
    assert result.exit_code == 2
    assert "--source" in result.output
    assert not (root / "work").exists()


def test_step_with_a_missing_input_fails_clearly(root: Path, tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    result = runner.invoke(app, ["step", "ingest", "--job", "ep01", "--source", str(folder)])
    assert result.exit_code == 1
    assert "setup.json" in result.output


def test_unknown_step_lists_the_valid_ones(root: Path, tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    result = runner.invoke(app, ["step", "zzz", "--job", "ep01", "--source", str(folder)])
    assert result.exit_code == 2
    assert "transcribe" in result.output
    assert not (root / "work").exists()


def test_events_are_also_shown_in_the_terminal(root: Path, tmp_path: Path) -> None:
    result = runner.invoke(app, ["run", str(make_folder(tmp_path)), "--job", "test", "--yes"])
    assert "Încep: setup" in result.output


def test_with_yes_the_terminal_shows_only_the_choice(root: Path, tmp_path: Path) -> None:
    result = runner.invoke(app, ["run", str(make_folder(tmp_path)), "--job", "test", "--yes"])
    assert result.output.count("Ales: Opțiunea A") == 1
    assert "Test de aprobare" not in result.output


def read_until(master: int, marker: str | None, timeout: float = 20.0) -> str:
    """Read from a pty until `marker` appears, or until the process closes it."""
    output = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if marker is not None and marker.encode() in output:
            return output.decode()
        if not select.select([master], [], [], 0.2)[0]:
            continue
        try:
            chunk = os.read(master, 4096)
        except OSError:  # Linux reports a closed pty as EIO, macOS as an empty read
            chunk = b""
        if not chunk:
            return output.decode()
        output += chunk
    raise AssertionError(f"Timed out waiting for {marker!r}; got: {output.decode()}")


def test_in_a_real_terminal_it_asks_and_saves_the_answer(root: Path, tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    master, slave = pty.openpty()
    process = subprocess.Popen(
        [sys.executable, "-c", "from studio.cli import app; app()"]
        + ["run", str(folder), "--job", "test"],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env=os.environ | {"STUDIO_ROOT": str(root)},
    )
    os.close(slave)
    try:
        before_answer = read_until(master, "Alege 1-2")
        os.write(master, b"2\n")
        after_answer = read_until(master, None)
        assert process.wait(timeout=20) == 0, after_answer
    finally:
        process.kill()
        os.close(master)
    assert before_answer.count("1. Opțiunea A (implicit)") == 1
    assert before_answer.count("Test de aprobare") == 1
    assert "Ales: Opțiunea B" in after_answer
    answers = (root / "work" / "test" / "answers.json").read_text(encoding="utf-8")
    assert '"b"' in answers


def link_to_disk(root: Path, name: str, tmp_path: Path) -> Path:
    """root/<name> -> a folder on the "external disk"; returns that folder."""
    target = tmp_path / "disk" / name
    target.mkdir(parents=True)
    (root / name).symlink_to(target)
    return target


def unplug(tmp_path: Path) -> None:
    (tmp_path / "disk").rename(tmp_path / "unplugged")


def episode_on_disk(root: Path, tmp_path: Path) -> str:
    footage = link_to_disk(root, "footage", tmp_path)
    (footage / "ep").mkdir()
    (footage / "ep" / "notes.txt").write_text("nimic", encoding="utf-8")
    return str(root / "footage" / "ep")


def test_a_job_works_through_links_to_an_external_disk(root: Path, tmp_path: Path) -> None:
    episode = episode_on_disk(root, tmp_path)
    work = link_to_disk(root, "work", tmp_path)

    first = runner.invoke(app, ["step", "setup", "--job", "ep", "--source", episode])
    assert first.exit_code == 0, first.output
    assert (work / "ep" / "setup.json").is_file()

    # The job remembers its folder, and the cache sees through the links.
    second = runner.invoke(app, ["step", "setup", "--job", "ep"])
    assert second.exit_code == 0, second.output
    assert "rezultatul e la zi" in second.output


def test_a_disconnected_work_disk_is_a_clear_message(root: Path, tmp_path: Path) -> None:
    link_to_disk(root, "work", tmp_path)
    folder = make_folder(tmp_path)
    unplug(tmp_path)

    result = runner.invoke(app, ["step", "setup", "--job", "ep", "--source", str(folder)])

    assert result.exit_code == 1
    assert "Discul extern nu e conectat" in result.output
    assert str(root / "work") in result.output
    assert not isinstance(result.exception, OSError)


def test_a_disconnected_footage_disk_is_a_clear_message(root: Path, tmp_path: Path) -> None:
    episode = episode_on_disk(root, tmp_path)
    unplug(tmp_path)

    result = runner.invoke(app, ["step", "setup", "--job", "ep", "--source", episode])

    assert result.exit_code == 1
    assert "Discul extern nu e conectat" in result.output
    assert not (root / "work").exists()


def test_a_disk_unplugged_during_a_job_is_a_clear_message(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    episode = episode_on_disk(root, tmp_path)
    link_to_disk(root, "work", tmp_path)

    def unplug_instead(*_args: object, **_kwargs: object) -> None:
        unplug(tmp_path)
        raise FileNotFoundError("gone")

    monkeypatch.setattr("studio.pipeline.setup.build_inventory", unplug_instead)
    result = runner.invoke(app, ["step", "setup", "--job", "ep", "--source", episode])

    assert result.exit_code == 1
    assert "Discul extern nu e conectat" in result.output
    assert not isinstance(result.exception, OSError)


def test_the_episode_settings_can_live_in_the_repo(root: Path, tmp_path: Path) -> None:
    folder = make_folder(tmp_path, {"notes.txt": b"nimic"})
    (root / "episodes").mkdir()
    settings = root / "episodes" / "episode.toml"
    settings.write_text('title = "din repo"\n', encoding="utf-8")

    result = runner.invoke(app, ["step", "setup", "--job", "ep", "--source", str(folder)])

    assert result.exit_code == 0, result.output
    assert "Ignor" not in result.output


def test_settings_in_both_places_give_a_warning(root: Path, tmp_path: Path) -> None:
    folder = make_folder(tmp_path, {"episode.toml": b'title = "din folder"\n'})
    (root / "episodes").mkdir()
    (root / "episodes" / "episode.toml").write_text('title = "din repo"\n', encoding="utf-8")

    result = runner.invoke(app, ["step", "setup", "--job", "ep", "--source", str(folder)])

    assert result.exit_code == 0, result.output
    assert "Ignor episode.toml din folder" in result.output


def test_changing_the_settings_in_the_repo_reruns_setup(root: Path, tmp_path: Path) -> None:
    folder = make_folder(tmp_path, {"notes.txt": b"nimic"})
    (root / "episodes").mkdir()
    settings = root / "episodes" / "episode.toml"
    settings.write_text('title = "unu"\n', encoding="utf-8")
    command = ["step", "setup", "--job", "ep", "--source", str(folder)]
    assert runner.invoke(app, command).exit_code == 0
    assert "rezultatul e la zi" in runner.invoke(app, command).output

    future = time.time() + 5
    settings.write_text('title = "doi"\n', encoding="utf-8")
    os.utime(settings, (future, future))
    assert "rezultatul e la zi" not in runner.invoke(app, command).output

    settings.unlink()
    assert "rezultatul e la zi" not in runner.invoke(app, command).output


def bound_to_a_folder_that_is_gone(root: Path, tmp_path: Path) -> Path:
    """A job made on one computer, its work/ copied to another where the footage isn't."""
    folder = make_folder(tmp_path)
    for name in ("setup", "ingest"):
        result = runner.invoke(app, ["step", name, "--job", "ep", "--source", str(folder)])
        assert result.exit_code == 0, result.output
    folder.rmdir()
    return folder


def test_a_step_that_reads_only_work_runs_without_the_footage(root: Path, tmp_path: Path) -> None:
    folder = bound_to_a_folder_that_is_gone(root, tmp_path)

    result = runner.invoke(app, ["step", "transcribe", "--job", "ep"])

    assert result.exit_code == 0, result.output
    assert "nu e pe acest calculator" in result.output
    assert str(folder) in result.output
    events = [json.loads(line) for line in (root / "work" / "ep" / "events.jsonl").open()]
    warnings = [e["message"] for e in events if e["type"] == "warning"]
    # Its settings can't be read here: the warning says where to put them.
    assert any("episodes/episode.toml" in message for message in warnings)
    assert (root / "work" / "ep" / "transcript.json").exists()
    job = json.loads((root / "work" / "ep" / "job.json").read_text("utf-8"))
    assert job["source"] == str(folder)  # still bound to the same folder


def test_a_step_that_reads_the_footage_still_needs_it(root: Path, tmp_path: Path) -> None:
    bound_to_a_folder_that_is_gone(root, tmp_path)

    result = runner.invoke(app, ["step", "setup", "--job", "ep"])

    assert result.exit_code != 0
    assert "nu există" in result.output


# --- subtitles ---


def test_run_writes_captions_even_without_anything_to_transcribe(
    root: Path, tmp_path: Path
) -> None:
    folder = make_folder(tmp_path)
    result = runner.invoke(app, ["run", str(folder), "--job", "test", "--yes"])
    assert result.exit_code == 0, result.output
    job = root / "work" / "test"
    assert '"preset": "bold-pop"' in (job / "captions.json").read_text(encoding="utf-8")
    assert (job / "out" / "captions.srt").read_text(encoding="utf-8") == ""
    assert not (job / "dummy" / "captions.json").exists()


def test_the_subtitle_preset_from_the_cli_wins(root: Path, tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    (root / "episodes").mkdir()
    (root / "episodes" / "episode.toml").write_text('subtitle_preset = "karaoke"\n', "utf-8")
    command = ["run", str(folder), "--job", "test", "--yes"]
    assert runner.invoke(app, command).exit_code == 0
    captions = root / "work" / "test" / "captions.json"
    assert '"preset": "karaoke"' in captions.read_text(encoding="utf-8")
    # a different preset makes the captions again, without --force
    result = runner.invoke(app, [*command, "--subtitle-preset", "clean"])
    assert result.exit_code == 0, result.output
    assert '"preset": "clean"' in captions.read_text(encoding="utf-8")


def test_an_unknown_subtitle_preset_is_refused_and_creates_nothing(
    root: Path, tmp_path: Path
) -> None:
    folder = make_folder(tmp_path)
    command = ["run", str(folder), "--job", "test", "--subtitle-preset", "neon"]
    result = runner.invoke(app, command)
    assert result.exit_code != 0
    assert "Presetare necunoscută: neon" in result.output
    assert "bold-pop, clean, karaoke" in result.output
    assert not (root / "work" / "test").exists()


def test_a_single_captions_step_takes_the_preset_too(root: Path, tmp_path: Path) -> None:
    folder = make_folder(tmp_path)
    assert runner.invoke(app, ["run", str(folder), "--job", "test", "--yes"]).exit_code == 0
    command = ["step", "captions", "--job", "test", "--subtitle-preset", "clean"]
    result = runner.invoke(app, command)
    assert result.exit_code == 0, result.output
    captions = root / "work" / "test" / "captions.json"
    assert '"preset": "clean"' in captions.read_text(encoding="utf-8")
