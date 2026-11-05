import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import jsonschema
import pytest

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
