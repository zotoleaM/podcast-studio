"""The flow in docs/SPEC.md: real steps where they exist, placeholders for the rest.

Placeholders write `dummy/<step>.json` instead of the real files (transcript.json, cuts.json, ...),
so nothing downstream can mistake a placeholder for a result. Each milestone replaces some of them.
"""

import json

from studio.fsutil import atomic_write_text
from studio.models import AgentId, ApprovalOption, ApprovalRequest, Setup
from studio.pipeline.base import JobContext, Step
from studio.pipeline.captions import CaptionsStep
from studio.pipeline.diarize import DiarizeStep
from studio.pipeline.editor import EditorMainStep
from studio.pipeline.ingest import IngestStep
from studio.pipeline.report import ReportStep
from studio.pipeline.setup import SetupStep
from studio.pipeline.transcribe import TranscribeStep

SHORTS_APPROVAL_ID = "dummy.shorts_approval"


def _marker(name: str) -> str:
    return f"dummy/{name}.json"


class DummyStep(Step):
    def __init__(self, name: str, agent: AgentId, requires: list[str]) -> None:
        self.name = name
        self.agent = agent
        self.requires = requires
        self.produces = [_marker(name)]

    def run(self, ctx: JobContext) -> None:
        ctx.emit(self.agent, "progress", f"Pas dummy: {self.name}", progress=0.5)
        self._write_marker(ctx)

    def _write_marker(self, ctx: JobContext, **extra: str) -> None:
        content = {"step": self.name, "dummy": True, **extra}
        atomic_write_text(ctx.work_dir / self.produces[0], json.dumps(content, indent=2) + "\n")


class DummyVisionStep(DummyStep):
    disabled_reason = "vision nu e disponibil în acest setup"

    def __init__(self, requires: list[str]) -> None:
        super().__init__("vision", "vision", requires)

    def enabled(self, setup: Setup | None) -> bool:
        return setup is not None and setup.capabilities.vision


class DummyShortsApprovalStep(DummyStep):
    """Asks a real question, so the approval flow can be seen working end to end."""

    def __init__(self, requires: list[str]) -> None:
        super().__init__("shorts_approval", "manager", requires)

    def run(self, ctx: JobContext) -> None:
        answer = ctx.ask(
            self.agent,
            ApprovalRequest(
                id=SHORTS_APPROVAL_ID,
                kind="shorts",
                question="Test de aprobare (pas dummy, alegerea nu schimbă nimic):",
                options=[
                    ApprovalOption(value="a", label="Opțiunea A", confidence=0.9),
                    ApprovalOption(value="b", label="Opțiunea B", confidence=0.1),
                ],
            ),
        )
        self._write_marker(ctx, approval_id=SHORTS_APPROVAL_ID, answer=answer)


def pipeline_steps() -> list[Step]:
    return [
        SetupStep(),
        IngestStep(),
        TranscribeStep(transcriber="auto"),
        DiarizeStep(requires=["sync.json", "transcript.json"], diarizer="auto"),
        DummyVisionStep(["speakers.json"]),
        CaptionsStep(requires=["transcript.json", "speakers.json"]),
        EditorMainStep(
            [
                "setup.json",
                "inventory.json",
                "sync.json",
                "speakers.json",
                "confidence.json",
                "transcript.json",
                "captions.json",
            ]
        ),
        DummyStep("clipper", "clipper", ["cuts.json"]),
        DummyStep("producer_preview", "producer", [_marker("clipper")]),
        DummyShortsApprovalStep([_marker("producer_preview")]),
        DummyStep("producer", "producer", [_marker("shorts_approval")]),
        DummyStep("copywriter", "copywriter", [_marker("shorts_approval")]),
        DummyStep("editor_shorts", "editor", [_marker("producer"), _marker("copywriter")]),
        ReportStep(requires=[_marker("editor_shorts")]),
    ]
