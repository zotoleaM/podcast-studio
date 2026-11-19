"""The Step class and the context each step receives."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from studio.config import EpisodeConfig, StudioConfig
from studio.models import AgentId, ApprovalRequest, Event, EventType, Setup, SetupRefined


class Emit(Protocol):
    """Signature of EventBus.emit, the only way a step talks to the outside."""

    def __call__(
        self,
        agent: AgentId,
        type: EventType,
        message: str,
        *,
        progress: float | None = None,
        handoff_to: AgentId | None = None,
        artifact: str | None = None,
        approval_id: str | None = None,
    ) -> Event | None: ...


Ask = Callable[[AgentId, ApprovalRequest], str]

# The report recognizes which step an event belongs to from these messages.
STEP_STARTED_PREFIX = "Încep: "
STEP_DONE_PREFIX = "Gata: "


@dataclass
class JobContext:
    job_id: str
    work_dir: Path
    source: Path  # the episode folder: read-only, nothing is ever written there
    episode: EpisodeConfig
    config: StudioConfig
    emit: Emit
    ask: Ask
    episode_file: Path | None = None  # where `episode` came from; it may be outside `source`

    @property
    def setup(self) -> Setup | None:
        """setup.json with setup_refined.json over it. None before the first step has run."""
        path = self.work_dir / "setup.json"
        if not path.exists():
            return None
        setup = Setup.model_validate_json(path.read_text(encoding="utf-8"))
        refined = self.work_dir / "setup_refined.json"
        if refined.exists():
            refinement = SetupRefined.model_validate_json(refined.read_text(encoding="utf-8"))
            setup = refinement.apply_to(setup)
        return setup


class Step(Protocol):
    """One pipeline step. `requires` and `produces` are paths relative to work/<job_id>/."""

    name: str
    agent: AgentId
    requires: list[str]
    produces: list[str]
    reads_source: bool = False
    disabled_reason: str = ""

    def enabled(self, setup: Setup | None) -> bool:
        return True

    def run(self, ctx: JobContext) -> None: ...

    # Optional: `def fingerprint(self, ctx: JobContext) -> str` names what else decides the result
    # (the model that can run, a setting). The orchestrator reruns the step when it changes.
