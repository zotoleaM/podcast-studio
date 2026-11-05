import json
import shutil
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


@pytest.fixture(scope="session")
def make_scenario() -> Callable[[str], Scenario]:
    """`make_scenario(name) -> Scenario`; generated once into tests/fixtures/generated/ (cached)."""
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.fail(
            "ffmpeg/ffprobe not found in PATH: the setup-matrix fixtures need them "
            "(Ubuntu: sudo apt install ffmpeg; macOS: brew install ffmpeg-full)",
            pytrace=False,
        )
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
