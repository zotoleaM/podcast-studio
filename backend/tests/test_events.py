import json
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import schema_errors

from studio.events import EventBus, JsonlSink, read_events
from studio.models import Event


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def events_path(tmp_path: Path) -> Path:
    return tmp_path / "events.jsonl"


@pytest.fixture
def bus(events_path: Path) -> EventBus:
    return EventBus.for_file("ep01", events_path)


def test_schema_check_catches_a_bad_event() -> None:
    assert schema_errors({"seq": -1}) != []
    good = {
        "seq": 0,
        "job_id": "a",
        "agent": "manager",
        "type": "log",
        "message": "m",
        "ts": "2026-11-05T03:40:00.123Z",
    }
    assert schema_errors(good) == []
    assert schema_errors(good | {"ts": "ieri"}) != []
    assert schema_errors(good | {"ts": "2026-11-05T03:40:00"}) != []


def test_every_event_type_written_to_disk_complies_with_the_schema(
    bus: EventBus, events_path: Path, read_valid_events: Callable[[Path], list[dict]]
) -> None:
    bus.emit("manager", "job_started", "Pornesc")
    bus.emit("reception", "task_started", "Încep")
    bus.emit("reception", "progress", "La jumătate", progress=0.5)
    bus.emit("reception", "log", "Info")
    bus.emit("reception", "warning", "Limită")
    bus.emit("reception", "task_done", "Gata", artifact="setup.json")
    bus.emit("reception", "handoff", "Predau", handoff_to="transcriber", artifact="setup.json")
    bus.emit("manager", "approval_requested", "Decizie", approval_id="q1")
    bus.emit("manager", "approval_resolved", "Rezolvat", approval_id="q1")
    bus.emit("manager", "waiting", "Aștept")
    bus.emit("manager", "error", "Eroare")
    bus.emit("manager", "job_done", "Livrat")
    events = read_valid_events(events_path)
    assert len(events) == 12
    assert events[6]["handoff_to"] == "transcriber"


def test_seq_increases_from_zero(bus: EventBus) -> None:
    assert [bus.emit("manager", "log", "m").seq for _ in range(3)] == [0, 1, 2]


def test_seq_continues_when_a_job_is_rerun(bus: EventBus, events_path: Path) -> None:
    bus.emit("manager", "log", "prima rulare")
    bus.emit("manager", "log", "prima rulare")
    second_run = EventBus.for_file("ep01", events_path)
    assert second_run.emit("manager", "log", "a doua rulare").seq == 2
    assert [e.seq for e in read_events(events_path)] == [0, 1, 2]


def test_seq_survives_a_torn_last_line(bus: EventBus, events_path: Path) -> None:
    bus.emit("manager", "log", "m")
    with events_path.open("a", encoding="utf-8") as file:
        file.write('{"seq": 1, "job_id"')
    assert [e.seq for e in read_events(events_path)] == [0]
    assert EventBus.for_file("ep01", events_path).emit("manager", "log", "m").seq == 1


def test_seq_is_per_job(tmp_path: Path) -> None:
    first = EventBus.for_file("a", tmp_path / "a" / "events.jsonl")
    second = EventBus.for_file("b", tmp_path / "b" / "events.jsonl")
    first.emit("manager", "log", "m")
    assert second.emit("manager", "log", "m").seq == 0


def test_romanian_text_is_kept_readable_on_disk(bus: EventBus, events_path: Path) -> None:
    bus.emit("manager", "log", "Încep înregistrarea")
    assert "Încep înregistrarea" in events_path.read_text(encoding="utf-8")


def test_long_message_is_cut_to_the_hard_limit(bus: EventBus) -> None:
    event = bus.emit("manager", "log", "x" * 500)
    assert len(event.message) == 120
    assert event.message.endswith("…")


def test_message_at_the_limit_is_unchanged(bus: EventBus) -> None:
    assert bus.emit("manager", "log", "x" * 120).message == "x" * 120


def test_timestamp_is_utc_with_milliseconds(bus: EventBus) -> None:
    ts = bus.emit("manager", "log", "m").ts
    assert ts.endswith("Z")
    assert len(ts) == len("2026-11-05T03:40:00.123Z")


def test_progress_is_throttled_to_once_per_second_per_agent() -> None:
    clock = FakeClock()
    seen: list[Event] = []
    bus = EventBus("ep01", [seen.append], clock=clock)
    assert bus.emit("transcriber", "progress", "1", progress=0.1) is not None
    clock.now += 0.5
    assert bus.emit("transcriber", "progress", "2", progress=0.2) is None
    clock.now += 0.5
    assert bus.emit("transcriber", "progress", "3", progress=0.3) is not None
    assert [e.message for e in seen] == ["1", "3"]


def test_throttle_is_independent_for_each_agent() -> None:
    bus = EventBus("ep01", [], clock=FakeClock())
    assert bus.emit("transcriber", "progress", "m", progress=0.1) is not None
    assert bus.emit("diarizer", "progress", "m", progress=0.1) is not None


def test_a_throttled_event_uses_no_seq() -> None:
    bus = EventBus("ep01", [], clock=FakeClock())
    assert bus.emit("transcriber", "progress", "m", progress=0.1).seq == 0
    bus.emit("transcriber", "progress", "m", progress=0.2)
    assert bus.emit("transcriber", "log", "m").seq == 1


def test_other_event_types_are_not_throttled() -> None:
    bus = EventBus("ep01", [], clock=FakeClock())
    for _ in range(3):
        assert bus.emit("transcriber", "log", "m") is not None


def test_every_registered_sink_receives_the_event(events_path: Path) -> None:
    seen: list[Event] = []
    bus = EventBus("ep01", [JsonlSink(events_path), seen.append])
    bus.emit("manager", "log", "m")
    assert len(seen) == 1
    assert json.loads(events_path.read_text(encoding="utf-8"))["seq"] == seen[0].seq


def test_jsonl_sink_creates_the_folder(tmp_path: Path) -> None:
    path = tmp_path / "a" / "b" / "events.jsonl"
    EventBus.for_file("ep01", path).emit("manager", "log", "m")
    assert path.exists()


def test_read_events_on_a_missing_file_is_empty(tmp_path: Path) -> None:
    assert read_events(tmp_path / "events.jsonl") == []
