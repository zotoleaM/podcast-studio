import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from pathlib import Path

import jsonschema
import pytest

from studio.models import Sync
from studio.pipeline.diarize import DiarizedTurn
from studio.timeutil import parse_time

REPO_ROOT = Path(__file__).resolve().parents[2]
EVENT_SCHEMA = json.loads((REPO_ROOT / "docs" / "event.schema.json").read_text(encoding="utf-8"))


def schema_errors(event: dict) -> list[str]:
    """Check an event against docs/event.schema.json.

    jsonschema ignores `format: date-time` without an extra dependency, so `ts` is checked here.
    """
    validator = jsonschema.Draft202012Validator(EVENT_SCHEMA)
    errors = [error.message for error in validator.iter_errors(event)]
    try:
        parsed = datetime.fromisoformat(event["ts"])
    except (KeyError, TypeError, ValueError):
        errors.append(f"ts is not a date-time: {event.get('ts')!r}")
    else:
        if parsed.tzinfo is None:
            errors.append(f"ts has no timezone: {event['ts']!r}")
    return errors


@pytest.fixture(autouse=True)
def no_real_models(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only `slow` tests may load WhisperX: elsewhere "auto" finds no model, even if installed.

    An environment variable, so that a CLI run in a subprocess inherits it too.
    """
    if request.node.get_closest_marker("slow") is None:
        monkeypatch.setenv("STUDIO_NO_MODELS", "1")


@pytest.fixture
def read_valid_events() -> Callable[[Path], list[dict]]:
    """Read an events.jsonl and fail if any line doesn't comply with the schema."""

    def read(path: Path) -> list[dict]:
        events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        for event in events:
            assert schema_errors(event) == [], event
        return events

    return read


FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

REQUIRED_FFMPEG_FILTERS = ("drawtext", "ass")
FFMPEG_INSTALL_HINT = (
    "macOS: brew uninstall ffmpeg (if it is installed), brew install ffmpeg-full, "
    "brew link --force --overwrite ffmpeg-full. Ubuntu: sudo apt install ffmpeg."
)


@dataclass
class Scenario:
    """A generated setup-matrix scenario (see tests/fixtures/make_fixtures.py)."""

    name: str
    episode: Path  # the folder the pipeline gets: media + episode.toml
    truth: dict  # ground_truth.json
    root: Path  # generated/<name>/ (ground_truth.json lives here, outside `episode`)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Whatever uses the synthetic matrix, directly or through another fixture, needs media."""
    for item in items:
        if "make_scenario" in getattr(item, "fixturenames", ()):
            item.add_marker("media")


def ffmpeg_build_problem() -> str | None:
    """Why the FFmpeg in PATH can't run the media tests, or None if it can."""
    missing_tools = [tool for tool in ("ffmpeg", "ffprobe") if shutil.which(tool) is None]
    if missing_tools:
        return f"{' and '.join(missing_tools)} not found in PATH.\n{FFMPEG_INSTALL_HINT}"
    ffmpeg = shutil.which("ffmpeg")
    try:
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"{ffmpeg} won't start: {exc}\n{FFMPEG_INSTALL_HINT}"
    if result.returncode != 0:
        return f"{ffmpeg} won't start: {result.stderr.strip()}\n{FFMPEG_INSTALL_HINT}"
    # A filter line is "<flags> <name> <inputs>-><outputs> <description>".
    rows = (line.split() for line in result.stdout.splitlines())
    available = {row[1] for row in rows if len(row) > 2 and "->" in row[2]}
    missing = [name for name in REQUIRED_FFMPEG_FILTERS if name not in available]
    if missing:
        return (
            f"The FFmpeg build at {ffmpeg} has no {' or '.join(missing)} filter, "
            f"so the media tests can't run on it.\n{FFMPEG_INSTALL_HINT}"
        )
    return None


def pytest_collection_finish(session: pytest.Session) -> None:
    """Stop before the first test when a selected media test couldn't run on this FFmpeg."""
    if session.config.option.collectonly:
        return
    if not any(item.get_closest_marker("media") for item in session.items):
        return
    problem = ffmpeg_build_problem()
    if problem:
        pytest.exit(problem, returncode=1)


@pytest.fixture(scope="session")
def make_scenario() -> Callable[[str], Scenario]:
    """`make_scenario(name) -> Scenario`; generated once into tests/fixtures/generated/ (cached)."""
    if str(FIXTURES_DIR) not in sys.path:
        sys.path.insert(0, str(FIXTURES_DIR))
    import make_fixtures

    cache: dict[str, Scenario] = {}

    def make(name: str) -> Scenario:
        if name not in cache:
            root = make_fixtures.build(name)
            truth = json.loads((root / "ground_truth.json").read_text(encoding="utf-8"))
            cache[name] = Scenario(name, root / "episode", truth, root)
        return cache[name]

    return make


def timeline_zero(sync: Sync, scenario: Scenario) -> Fraction:
    """The master time of the reference timeline's zero, from a clip the reference is built from."""
    keys = [key for key, method in sync.clip_methods.items() if method == "reference"]
    key = keys[0] if keys else next(iter(sync.offsets))
    clip = key.partition("/")[2]
    return parse_time(scenario.truth["clips"][clip]["offset"]) - parse_time(sync.offsets[key])


class FakeWhisperX:
    """Stands in for WhisperX: the schedule of the episode under anonymous labels."""

    def __init__(self, scenario: Scenario, zero: Fraction = Fraction(0)) -> None:
        self.labels = {
            name: f"SPEAKER_{index:02d}" for index, name in enumerate(scenario.truth["speakers"])
        }
        self.scenario = scenario
        self.zero = zero
        self.calls: list[tuple[Path, int, int]] = []

    def __call__(self, audio: Path, *, min_speakers: int, max_speakers: int) -> list[DiarizedTurn]:
        self.calls.append((audio, min_speakers, max_speakers))
        turns = []
        for item in self.scenario.truth["schedule"]:
            start = parse_time(item["start"]) - self.zero
            end = parse_time(item["end"]) - self.zero
            if end > 0:
                label = self.labels[item["speaker"]]
                turns.append(DiarizedTurn(label, max(start, Fraction(0)), end))
        return turns
