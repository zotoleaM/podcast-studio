"""Pydantic models for the JSON files in work/<job_id>/.

A model is added here by the milestone that first reads or writes that file.
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, field_validator

from studio.timeutil import parse_time

AgentId = Literal[
    "manager",
    "reception",
    "transcriber",
    "diarizer",
    "vision",
    "captioner",
    "editor",
    "clipper",
    "producer",
    "copywriter",
    "analyst",
]
EventType = Literal[
    "job_started",
    "task_started",
    "progress",
    "log",
    "warning",
    "task_done",
    "handoff",
    "approval_requested",
    "approval_resolved",
    "waiting",
    "error",
    "job_done",
]
AudioMode = Literal["PER_MIC", "HYBRID", "MIX"]
VideoMode = Literal["DEDICATED", "PARTIAL", "WIDE_ONLY", "SINGLE"]
SyncMethod = Literal["timecode", "audio", "manual"]
ApprovalKind = Literal["setup", "mapping", "shorts"]
# Who picked the answer: me in the terminal, --yes, or a setting in studio.toml.
AnsweredBy = Literal["terminal", "yes", "config"]

JOB_ID_PATTERN = r"^[a-zA-Z0-9_-]+$"
MESSAGE_MAX_LENGTH = 120


class StrictModel(BaseModel):
    """Unknown fields are a bug, not something to ignore."""

    model_config = ConfigDict(extra="forbid")


class Event(StrictModel):
    """One pipeline event. Contract: docs/event.schema.json."""

    seq: int = Field(ge=0)
    job_id: str = Field(pattern=JOB_ID_PATTERN)
    agent: AgentId
    type: EventType
    message: str = Field(max_length=MESSAGE_MAX_LENGTH)
    progress: float | None = Field(default=None, ge=0, le=1)
    handoff_to: AgentId | None = None
    artifact: str | None = None
    approval_id: str | None = None
    ts: str


class Source(StrictModel):
    id: str
    kind: Literal["camera", "recorder", "mic"]
    clips: list[str] = Field(default_factory=list)
    fps: str | None = None
    width: int | None = None
    height: int | None = None
    has_audio: bool | None = None
    vfr: bool | None = None
    timecode: str | None = None
    shows: list[str] = Field(default_factory=list)


class Speaker(StrictModel):
    id: str
    name: str
    mic: str | None = None


class SetupWarning(StrictModel):
    code: str
    message: str


class Capabilities(StrictModel):
    switching: bool = False
    virtual_angles: bool = False
    vision: bool = False
    split_screen: bool = False


class Setup(StrictModel):
    """setup.json. The modes stay None until something has actually detected them."""

    audio_mode: AudioMode | None = None
    video_mode: VideoMode | None = None
    label: str | None = None
    reference_audio: str | None = None
    sources: list[Source] = Field(default_factory=list)
    speakers: list[Speaker] = Field(default_factory=list)
    warnings: list[SetupWarning] = Field(default_factory=list)
    capabilities: Capabilities = Field(default_factory=Capabilities)


class SetupRefined(StrictModel):
    """setup_refined.json: modes refined after diarization, applied over setup.json."""

    audio_mode: AudioMode | None = None
    video_mode: VideoMode | None = None
    label: str | None = None

    def apply_to(self, setup: Setup) -> Setup:
        return setup.model_copy(update=self.model_dump(exclude_none=True))


class Sync(StrictModel):
    """sync.json: the only place with the offsets. They are rational, as "N/Ds"."""

    method: SyncMethod
    offsets: dict[str, str] = Field(default_factory=dict)
    drift_frames: dict[str, float] = Field(default_factory=dict)

    @field_validator("offsets")
    @classmethod
    def offsets_are_rational(cls, offsets: dict[str, str]) -> dict[str, str]:
        for offset in offsets.values():
            parse_time(offset)
        return offsets


class JobInfo(StrictModel):
    """job.json: binds a job to its episode folder."""

    job_id: str = Field(pattern=JOB_ID_PATTERN)
    source: Path


class ApprovalOption(StrictModel):
    value: str
    label: str
    confidence: float = Field(default=0.5, ge=0, le=1)


class ApprovalRequest(StrictModel):
    """A decision needed from me. `id` is stable, so a saved answer is found on a rerun."""

    id: str
    kind: ApprovalKind
    question: str
    options: list[ApprovalOption] = Field(min_length=1)


class ApprovalRecord(StrictModel):
    request: ApprovalRequest
    agent: AgentId
    status: Literal["pending", "resolved"] = "pending"
    answer: str | None = None
    answered_by: AnsweredBy | None = None


class ApprovalsFile(StrictModel):
    """approvals.json: the content of each approval (the events only carry its id)."""

    records: list[ApprovalRecord] = Field(default_factory=list)


class AnswersFile(RootModel[dict[str, str]]):
    """answers.json: approval id → chosen option value."""
