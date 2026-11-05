"""The manager agent's report. Minimal for now; each milestone adds what it now knows."""

from collections.abc import Sequence
from pathlib import Path

from studio.approvals import load_approvals
from studio.events import read_events
from studio.fsutil import atomic_write_text
from studio.models import AgentId, ApprovalRecord, ApprovalsFile, Event, Setup
from studio.pipeline.base import JobContext, Step

NOT_DETECTED = "nedetectat"
ANSWERED_BY_TEXT = {"yes": "--yes", "config": "setare din studio.toml"}


def build_report(
    job_id: str,
    source: Path,
    setup: Setup | None,
    events: Sequence[Event],
    approvals: ApprovalsFile,
) -> str:
    """Build report.md. Warnings are deduplicated because a rerun can repeat them."""
    warnings = list(dict.fromkeys(e.message for e in events if e.type == "warning"))
    automatic = [r for r in approvals.records if r.answered_by in ANSWERED_BY_TEXT]
    lines = [
        f"# Raport — {job_id}",
        "",
        f"Folder: `{source}`",
        "",
        "## Setup",
        f"- Audio: {_mode(setup.audio_mode if setup else None)}",
        f"- Video: {_mode(setup.video_mode if setup else None)}",
        f"- Etichetă: {_mode(setup.label if setup else None)}",
        "",
        "## Limite și avertismente",
        *([f"- {warning}" for warning in warnings] or ["Niciun avertisment."]),
        "",
        "## Decizii luate automat",
        *([_decision(record) for record in automatic] or ["Nicio decizie automată."]),
    ]
    return "\n".join(lines) + "\n"


class ReportStep(Step):
    def __init__(self, requires: list[str]) -> None:
        self.name = "report"
        self.agent: AgentId = "manager"
        self.requires = requires
        self.produces = ["out/report.md"]

    def run(self, ctx: JobContext) -> None:
        report = build_report(
            ctx.job_id,
            ctx.source,
            ctx.setup,
            read_events(ctx.work_dir / "events.jsonl"),
            load_approvals(ctx.work_dir),
        )
        atomic_write_text(ctx.work_dir / self.produces[0], report)


def _mode(value: str | None) -> str:
    return value or NOT_DETECTED


def _decision(record: ApprovalRecord) -> str:
    labels = {option.value: option.label for option in record.request.options}
    label = labels.get(record.answer or "", record.answer)
    return f"- {record.request.question} → {label} ({ANSWERED_BY_TEXT[record.answered_by or '']})"
