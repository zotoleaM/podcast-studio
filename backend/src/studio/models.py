"""Pydantic models for the JSON files in work/<job_id>/.

A model is added here by the milestone that first reads or writes that file.
"""

from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    PlainValidator,
    RootModel,
    field_validator,
    model_validator,
)

from studio.timeutil import format_time, parse_time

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
# "reference": the clip is part of the reference audio, so its position comes from building it.
ClipSyncMethod = Literal["timecode", "audio", "manual", "reference"]
TurnSource = Literal["mic", "diarization"]
SpeakerStrategy = Literal["mics", "diarization", "hybrid", "none"]
CutReason = Literal["speaker", "silence", "overlap", "low_confidence", "variation", "no_coverage"]
ApprovalKind = Literal["setup", "mapping", "shorts"]
# Who picked the answer: me in the terminal, --yes, or a setting in studio.toml.
AnsweredBy = Literal["terminal", "yes", "config"]

JOB_ID_PATTERN = r"^[a-zA-Z0-9_-]+$"
MESSAGE_MAX_LENGTH = 120


def _rational_time(value: object) -> Fraction:
    """A time is rational everywhere: a Fraction in code, "N/Ds" on disk, never a float."""
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return Fraction(value)
    if isinstance(value, str):
        return parse_time(value)
    raise ValueError(f"Times must be rational, got {type(value).__name__}")


RationalTime = Annotated[
    Fraction, PlainValidator(_rational_time), PlainSerializer(format_time, return_type=str)
]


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


class ClipInfo(StrictModel):
    """One media file in the episode folder, as ffprobe sees it. Times are "N/Ds"."""

    path: str  # relative to the episode folder
    kind: Literal["video", "audio"]
    duration: str
    size_bytes: int = 0
    codec: str | None = None
    fps: str | None = None  # the nominal rate, rational
    width: int | None = None  # after rotation
    height: int | None = None  # after rotation
    rotation: int = 0
    vfr: bool = False
    has_audio: bool = False
    channels: int = 0
    sample_rate: int | None = None
    audio_lead: str = "0s"  # how long after the first frame the first audio sample comes
    # None when not analysed: mono files and files with more than two channels need no analysis.
    independent_channels: bool | None = None
    timecode: str | None = None
    creation_time: str | None = None
    device: str | None = None

    @field_validator("duration")
    @classmethod
    def duration_is_rational(cls, duration: str) -> str:
        parse_time(duration)
        return duration


class Inventory(StrictModel):
    """inventory.json: every usable media file, plus what was left out and why."""

    clips: list[ClipInfo] = Field(default_factory=list)
    unreadable: dict[str, str] = Field(default_factory=dict)  # path → error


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
    # Audio tracks usable as microphones: "mic.wav", or "recorder.wav#1" for a channel (1-based).
    tracks: list[str] = Field(default_factory=list)
    excluded_reason: str | None = None  # set when the source can't be used at all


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


class AudioMeasure(StrictModel):
    """What a source's sound measures. `balance_db` is None if no speech rises above the noise."""

    snr_db: float
    clipping_percent: float
    balance_db: float | None


class ReferenceScore(AudioMeasure):
    source: str
    score: float
    coverage: float  # of the longest candidate; a real gap between files counts half


class ReferenceChoice(StrictModel):
    """Why `reference_audio` is what it is. `scores` is empty if no measuring was needed."""

    reason: str
    scores: list[ReferenceScore] = Field(default_factory=list)


class Setup(StrictModel):
    """setup.json. The modes stay None until something has actually detected them."""

    audio_mode: AudioMode | None = None
    video_mode: VideoMode | None = None
    label: str | None = None
    reference_audio: str | None = None
    reference_choice: ReferenceChoice | None = None
    sources: list[Source] = Field(default_factory=list)
    speakers: list[Speaker] = Field(default_factory=list)
    warnings: list[SetupWarning] = Field(default_factory=list)
    capabilities: Capabilities = Field(default_factory=Capabilities)


class SetupRefined(StrictModel):
    """setup_refined.json: what diarization corrected, applied over setup.json. None = unchanged."""

    audio_mode: AudioMode | None = None
    video_mode: VideoMode | None = None
    label: str | None = None
    capabilities: Capabilities | None = None

    def apply_to(self, setup: Setup) -> Setup:
        # The fields themselves: model_dump would turn `capabilities` into a plain dict.
        values = {name: getattr(self, name) for name in type(self).model_fields}
        return setup.model_copy(
            update={name: value for name, value in values.items() if value is not None}
        )


class CoverageGap(StrictModel):
    """An interval of the reference timeline where a source has no image or sound."""

    start: str
    end: str


class Sync(StrictModel):
    """sync.json: the only place with the offsets. They are rational, as "N/Ds".

    Keys are "<source id>/<clip path>". An offset is the position of the clip's start on the
    reference timeline, whose zero is the start of audio.wav; it is negative when the clip
    started earlier. `method` is None when there was nothing to sync.
    """

    method: SyncMethod | None = None
    offsets: dict[str, str] = Field(default_factory=dict)
    clip_methods: dict[str, ClipSyncMethod] = Field(default_factory=dict)
    drift_frames: dict[str, float] = Field(default_factory=dict)  # per source
    excluded: dict[str, str] = Field(default_factory=dict)  # clip key → reason
    coverage_gaps: dict[str, list[CoverageGap]] = Field(default_factory=dict)  # per source
    cfr_copies: dict[str, str] = Field(default_factory=dict)  # clip key → path in work/<job>/

    @field_validator("offsets")
    @classmethod
    def offsets_are_rational(cls, offsets: dict[str, str]) -> dict[str, str]:
        for offset in offsets.values():
            parse_time(offset)
        return offsets


class SpeakerTurn(StrictModel):
    """One speaker talking over an interval of the reference timeline. Overlaps are allowed."""

    speaker: str
    start: RationalTime
    end: RationalTime
    source: TurnSource

    @model_validator(mode="after")
    def ends_after_it_starts(self) -> "SpeakerTurn":
        if self.end <= self.start:
            raise ValueError(f"A turn must end after it starts: {self.start}, {self.end}")
        return self


class SpeakersFile(StrictModel):
    """speakers.json: who speaks when, whichever way it was found out."""

    strategy: SpeakerStrategy
    duration: RationalTime
    turns: list[SpeakerTurn] = Field(default_factory=list)


class TranscriptWord(StrictModel):
    """One word on the reference timeline. `score` is None where its time was interpolated."""

    text: str
    start: RationalTime
    end: RationalTime
    score: float | None = None

    @model_validator(mode="after")
    def does_not_end_before_it_starts(self) -> "TranscriptWord":
        if self.end < self.start:
            raise ValueError(f"A word can't end before it starts: {self.start}, {self.end}")
        return self


class TranscriptSegment(StrictModel):
    start: RationalTime
    end: RationalTime
    text: str
    words: list[TranscriptWord] = Field(default_factory=list)


class Transcript(StrictModel):
    """transcript.json: what is said and when, on the reference timeline.

    `model` is None when nothing could be transcribed; the reason is a warning in the report.
    """

    language: str
    model: str | None = None
    segments: list[TranscriptSegment] = Field(default_factory=list)


class ConfidenceInterval(StrictModel):
    start: RationalTime
    end: RationalTime
    confidence: float = Field(ge=0, le=1)


class ConfidenceFile(StrictModel):
    """confidence.json: only the intervals known to be below full confidence."""

    intervals: list[ConfidenceInterval] = Field(default_factory=list)


class CutEntry(StrictModel):
    """One shot. `angle` is None only where no camera has image at all."""

    angle: str | None
    start: RationalTime
    end: RationalTime
    reason: CutReason
    review: bool = False


class CutsFile(StrictModel):
    """cuts.json: the result of plan_cuts, covering [0, duration) on frame boundaries."""

    frame_duration: RationalTime
    duration: RationalTime
    cuts: list[CutEntry] = Field(default_factory=list)


class TightFile(StrictModel):
    """tight.json: the tight project (jump-cut). Its shots are on the reference timeline, in order,
    with a gap wherever a pause (or an isolated filler) was cut; the project plays them one after
    another, so it lasts `duration`, the sum of the shots."""

    frame_duration: RationalTime
    source_duration: RationalTime  # the main project's duration
    duration: RationalTime
    cuts: list[CutEntry] = Field(default_factory=list)
    removed: list[tuple[RationalTime, RationalTime]] = Field(default_factory=list)

    @model_validator(mode="after")
    def consistent(self) -> "TightFile":
        for previous, cut in pairwise(self.cuts):
            if cut.start < previous.end:
                raise ValueError(f"Shots overlap: {previous.end} after {cut.start}")
        if sum((cut.end - cut.start for cut in self.cuts), Fraction(0)) != self.duration:
            raise ValueError("The duration must be the sum of the shots")
        return self


MarkerKind = Literal["check", "filler", "pause"]


class MarkerEntry(StrictModel):
    """One marker on the reference timeline: „verifică” (check), „filler” or „pauză” (pause)."""

    kind: MarkerKind
    start: RationalTime
    duration: RationalTime
    note: str


class MarkersFile(StrictModel):
    """markers.json: the markers of the main project (docs/EDIT_RULES.md §5), on frames."""

    frame_duration: RationalTime
    markers: list[MarkerEntry] = Field(default_factory=list)


class TimedWord(StrictModel):
    """A word on the reference timeline. It may hold a space: a glossary term like "Final Cut"."""

    text: str = Field(min_length=1)
    start: RationalTime
    end: RationalTime

    @model_validator(mode="after")
    def is_a_real_word(self) -> "TimedWord":
        if not self.text.strip():
            raise ValueError("A word can't be only whitespace")
        if self.end <= self.start:
            raise ValueError(f"A word must end after it starts: {self.text!r} {self.start}")
        return self


class CaptionWord(TimedWord):
    line: int = Field(ge=0)  # which line of its card it is on


class CaptionCard(StrictModel):
    """What is on screen at once: 1 to a few words, on one or more lines, of a single speaker."""

    start: RationalTime
    end: RationalTime
    speaker: str | None  # None when nobody knows who speaks
    words: list[CaptionWord] = Field(min_length=1)

    @model_validator(mode="after")
    def consistent(self) -> "CaptionCard":
        if self.start != self.words[0].start or self.end != self.words[-1].end:
            raise ValueError("A card lasts from its first word to its last")
        lines = [word.line for word in self.words]
        if lines[0] != 0 or any(b - a not in (0, 1) for a, b in pairwise(lines)):
            raise ValueError(f"Line numbers must start at 0 and go up one at a time: {lines}")
        return self

    @property
    def lines(self) -> list[str]:
        rows: list[list[str]] = [[] for _ in range(self.words[-1].line + 1)]
        for word in self.words:
            rows[word.line].append(word.text)
        return [" ".join(row) for row in rows]


class CaptionsFile(StrictModel):
    """captions.json: the cards of the whole episode, on the reference timeline."""

    preset: str
    cards: list[CaptionCard] = Field(default_factory=list)

    @model_validator(mode="after")
    def cards_in_order(self) -> "CaptionsFile":
        for previous, card in pairwise(self.cards):
            if card.start < previous.end:
                raise ValueError(
                    f"Cards overlap: one ends at {previous.end}, the next starts at {card.start}"
                )
        return self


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
