"""Pipeline events: numbering, throttling and sinks. Knows nothing about who consumes them."""

import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from studio.models import MESSAGE_MAX_LENGTH, AgentId, Event, EventType

PROGRESS_MIN_INTERVAL_SECONDS = 1.0

Sink = Callable[[Event], None]


class JsonlSink:
    """Appends each event to work/<job>/events.jsonl as soon as it is emitted."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, event: Event) -> None:
        with self.path.open("a", encoding="utf-8") as file:
            file.write(event.model_dump_json() + "\n")


def read_events(path: Path) -> list[Event]:
    """Read an events.jsonl, skipping a line torn by a crash."""
    if not path.exists():
        return []
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            events.append(Event.model_validate_json(line))
        except ValidationError:
            continue
    return events


class EventBus:
    """Assigns `seq`, applies the limits from docs/EVENTS.md and passes events to the sinks."""

    def __init__(
        self,
        job_id: str,
        sinks: Sequence[Sink],
        *,
        start_seq: int = 0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.job_id = job_id
        self.sinks = list(sinks)
        self._next_seq = start_seq
        self._clock = clock
        self._last_progress: dict[AgentId, float] = {}

    @classmethod
    def for_file(cls, job_id: str, path: Path, sinks: Sequence[Sink] = ()) -> "EventBus":
        """A bus writing to `path`, continuing the numbering of the events already there."""
        existing = read_events(path)
        start_seq = existing[-1].seq + 1 if existing else 0
        return cls(job_id, [JsonlSink(path), *sinks], start_seq=start_seq)

    def emit(
        self,
        agent: AgentId,
        type: EventType,
        message: str,
        *,
        progress: float | None = None,
        handoff_to: AgentId | None = None,
        artifact: str | None = None,
        approval_id: str | None = None,
    ) -> Event | None:
        """Emit an event. Returns None if it was dropped by the `progress` throttle."""
        if type == "progress" and self._throttled(agent):
            return None
        event = Event(
            seq=self._next_seq,
            job_id=self.job_id,
            agent=agent,
            type=type,
            message=_fit_message(message),
            progress=progress,
            handoff_to=handoff_to,
            artifact=artifact,
            approval_id=approval_id,
            ts=_now(),
        )
        self._next_seq += 1
        for sink in self.sinks:
            sink(event)
        return event

    def _throttled(self, agent: AgentId) -> bool:
        now = self._clock()
        last = self._last_progress.get(agent)
        if last is not None and now - last < PROGRESS_MIN_INTERVAL_SECONDS:
            return True
        self._last_progress[agent] = now
        return False


def _fit_message(message: str) -> str:
    if len(message) <= MESSAGE_MAX_LENGTH:
        return message
    return message[: MESSAGE_MAX_LENGTH - 1] + "…"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
