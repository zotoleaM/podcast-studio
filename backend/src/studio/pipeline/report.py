"""The manager agent's report. Minimal for now; each milestone adds what it now knows."""

from collections.abc import Sequence
from fractions import Fraction
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from studio.approvals import load_approvals
from studio.events import read_events
from studio.fsutil import atomic_write_text
from studio.models import (
    AgentId,
    ApprovalRecord,
    ApprovalsFile,
    ConfidenceFile,
    CutsFile,
    Event,
    Inventory,
    ReferenceChoice,
    Setup,
    SpeakersFile,
    Sync,
    Transcript,
)
from studio.pipeline.base import STEP_STARTED_PREFIX, JobContext, Step
from studio.timeutil import format_span

ModelT = TypeVar("ModelT", bound=BaseModel)

NOT_DETECTED = "nedetectat"
REPORT_STEP = "report"
ANSWERED_BY_TEXT = {"yes": "--yes", "config": "setare din studio.toml"}
STRATEGY_TEXT = {
    "mics": "din microfoane",
    "diarization": "diarizare pe mix",
    "hybrid": "microfoane + diarizare pe mix",
    "none": "necunoscut (fără microfoane și fără diarizare)",
}


def build_report(
    job_id: str,
    source: Path,
    setup: Setup | None,
    events: Sequence[Event],
    approvals: ApprovalsFile,
    sync: Sync | None = None,
    speakers: SpeakersFile | None = None,
    confidence: ConfidenceFile | None = None,
    confidence_min: float = 0.5,
    inventory: Inventory | None = None,
    cuts: CutsFile | None = None,
    transcript: Transcript | None = None,
) -> str:
    """Build report.md. Only the last run of each step counts, so a fixed problem disappears."""
    runs = _last_runs(events)
    current = [event for run in runs.values() for event in run]
    warnings = list(dict.fromkeys(e.message for e in current if e.type == "warning"))
    automatic = [r for r in approvals.records if r.answered_by in ANSWERED_BY_TEXT]
    lines = [
        f"# Raport — {job_id}",
        "",
        f"Folder: `{source}`",
        "",
        *_status_lines(events, runs),
        "",
        "## Setup",
        f"- Audio: {_mode(setup.audio_mode if setup else None)}",
        f"- Video: {_mode(setup.video_mode if setup else None)}",
        f"- Etichetă: {_mode(setup.label if setup else None)}",
        *_source_lines(setup),
        "",
        *_unreadable_lines(inventory),
        *_sync_lines(sync),
        *_transcript_lines(transcript),
        *_speaker_lines(speakers, confidence, confidence_min),
        *_cut_lines(cuts),
        "## Limite și avertismente",
        *([f"- {warning}" for warning in warnings] or ["Niciun avertisment."]),
        "",
        "## Decizii luate automat",
        *([_decision(record) for record in automatic] or ["Nicio decizie automată."]),
    ]
    return "\n".join(lines) + "\n"


def write_report(ctx: JobContext) -> None:
    """Write out/report.md from what the job has produced so far."""
    report = build_report(
        ctx.job_id,
        ctx.source,
        ctx.setup,
        read_events(ctx.work_dir / "events.jsonl"),
        load_approvals(ctx.work_dir),
        _read_model(ctx.work_dir / "sync.json", Sync),
        _read_model(ctx.work_dir / "speakers.json", SpeakersFile),
        _read_model(ctx.work_dir / "confidence.json", ConfidenceFile),
        ctx.config.edit.confidence_min,
        _read_model(ctx.work_dir / "inventory.json", Inventory),
        _read_model(ctx.work_dir / "cuts.json", CutsFile),
        _read_model(ctx.work_dir / "transcript.json", Transcript),
    )
    atomic_write_text(ctx.work_dir / "out" / "report.md", report)


class ReportStep(Step):
    def __init__(self, requires: list[str]) -> None:
        self.name = REPORT_STEP
        self.agent: AgentId = "manager"
        self.requires = requires
        self.produces = ["out/report.md"]

    def run(self, ctx: JobContext) -> None:
        write_report(ctx)


def _read_model(path: Path, model: type[ModelT]) -> ModelT | None:
    if not path.exists():
        return None
    return model.model_validate_json(path.read_text(encoding="utf-8"))


def _last_runs(events: Sequence[Event]) -> dict[str, list[Event]]:
    """The events of each step's latest run, in order. "" holds what came before any step."""
    runs: dict[str, list[Event]] = {"": []}
    current = ""
    for event in events:
        if event.type == "task_started" and event.message.startswith(STEP_STARTED_PREFIX):
            current = event.message.removeprefix(STEP_STARTED_PREFIX)
            runs.pop(current, None)
            runs[current] = []
        runs[current].append(event)
    return runs


def _status_lines(events: Sequence[Event], runs: dict[str, list[Event]]) -> list[str]:
    finished = [
        step
        for step, run in runs.items()
        if step and any(event.type == "task_done" for event in run)
    ]
    done = ", ".join(finished) or "niciunul"
    stopped = _stopping_error(events)
    if stopped is None:
        return ["## Stare", _completion(events), f"- Pași reușiți: {done}"]
    return [
        "## Stare",
        "**Raport parțial: jobul s-a oprit.**",
        f"- Pași reușiți: {done}",
        f"- Oprit la: {stopped.message}",
        "- Detalii: `error.log`",
    ]


def _completion(events: Sequence[Event]) -> str:
    """Whether the whole pipeline really ran to its end, when nothing stopped it with an error.

    A step run on its own (`studio step`) ends with a success too, but that isn't a finished job;
    and a run killed halfway (a closed terminal, a laptop gone to sleep) leaves no error at all.
    """
    started = [index for index, event in enumerate(events) if event.type == "job_started"]
    if not started:
        return "Doar pași rulați separat: jobul complet n-a rulat încă."
    after = events[started[-1] :]
    if any(event.message == f"{STEP_STARTED_PREFIX}{REPORT_STEP}" for event in after):
        return "Job terminat."
    return "**Raport parțial: ultima rulare completă nu a ajuns la capăt** (oprită sau întreruptă)."


def _stopping_error(events: Sequence[Event]) -> Event | None:
    """The error that ended the job, unless something ran successfully after it."""
    for event in reversed(events):
        if event.type == "error":
            return event
        if event.type in ("task_started", "task_done", "job_started", "job_done"):
            return None
    return None


def _source_lines(setup: Setup | None) -> list[str]:
    if setup is None or not setup.sources:
        return []
    lines = [
        f"- Referință audio: {_mode(setup.reference_audio)}",
        *_reference_lines(setup.reference_choice),
        "- Surse:",
    ]
    for source in setup.sources:
        state = f" — exclusă: {source.excluded_reason}" if source.excluded_reason else ""
        lines.append(f"  - {source.id} ({source.kind}): {', '.join(source.clips)}{state}")
    return lines


def _reference_lines(choice: ReferenceChoice | None) -> list[str]:
    if choice is None:
        return []
    lines = [f"  - Motiv: {choice.reason}"]
    for item in choice.scores:
        balance = "fără vorbire" if item.balance_db is None else f"{item.balance_db:.1f} dB"
        lines.append(
            f"  - {item.source}: scor {item.score:.2f} (semnal/zgomot {item.snr_db:.1f} dB, "
            f"clipping {item.clipping_percent:.3f}%, diferență între vorbitori {balance}, "
            f"acoperire {item.coverage:.0%})"
        )
    return lines


def _unreadable_lines(inventory: Inventory | None) -> list[str]:
    """The whole error: a warning has to fit in an event, 120 characters."""
    if inventory is None or not inventory.unreadable:
        return []
    lines = [f"- `{path}`: {error}" for path, error in inventory.unreadable.items()]
    return ["## Fișiere care n-au putut fi citite", *lines, ""]


def _sync_lines(sync: Sync | None) -> list[str]:
    if sync is None:
        return []
    lines = ["## Sincronizare", f"- Metodă: {sync.method or 'nimic de sincronizat'}"]
    lines += [
        f"- {key}: {offset} ({sync.clip_methods.get(key, '?')})"
        for key, offset in sync.offsets.items()
    ]
    lines += [f"- Drift {source}: {frames:g} cadre" for source, frames in sync.drift_frames.items()]
    lines += [f"- Exclus {key}: {reason}" for key, reason in sync.excluded.items()]
    return [*lines, ""]


def _transcript_lines(transcript: Transcript | None) -> list[str]:
    if transcript is None:
        return []
    if transcript.model is None:
        return ["## Transcriere", "- Netranscris (motivul e la avertismente)", ""]
    words = [word for segment in transcript.segments for word in segment.words]
    approximate = sum(1 for word in words if word.score is None)
    lines = [
        "## Transcriere",
        f"- Model: {transcript.model}",
        f"- Limbă: {transcript.language}",
        f"- Segmente: {len(transcript.segments)}, cuvinte: {len(words)}",
    ]
    if approximate:
        lines.append(f"- Cuvinte cu timp aproximativ: {approximate}")
    return [*lines, ""]


def _speaker_lines(
    speakers: SpeakersFile | None, confidence: ConfidenceFile | None, confidence_min: float
) -> list[str]:
    if speakers is None:
        return []
    lines = ["## Cine vorbește", f"- Metodă: {STRATEGY_TEXT[speakers.strategy]}"]
    seconds: dict[str, float] = {}
    for turn in speakers.turns:
        seconds[turn.speaker] = seconds.get(turn.speaker, 0.0) + float(turn.end - turn.start)
    lines += [f"- {speaker}: {value / 60:.1f} min" for speaker, value in sorted(seconds.items())]
    if confidence is not None and speakers.turns and speakers.duration > 0:
        low = sum(
            (i.end - i.start for i in confidence.intervals if i.confidence < confidence_min),
            Fraction(0),
        )
        lines.append(f"- Confidență scăzută: {float(low / speakers.duration):.0%} din episod")
    return [*lines, ""]


def _cut_lines(cuts: CutsFile | None) -> list[str]:
    if cuts is None or not cuts.cuts:
        return []
    review = sum(1 for cut in cuts.cuts if cut.review)
    lines = ["## Montaj", f"- Cadre: {len(cuts.cuts)}", f"- De verificat: {review}"]
    seconds: dict[str, Fraction] = {}
    for cut in cuts.cuts:
        name = cut.angle or "fără imagine"
        seconds[name] = seconds.get(name, Fraction(0)) + cut.end - cut.start
    lines += [f"- {name}: {float(value) / 60:.1f} min" for name, value in sorted(seconds.items())]
    lines += [
        f"- Fără imagine: {format_span(cut.start, cut.end)}"
        for cut in cuts.cuts
        if cut.angle is None
    ]
    return [*lines, ""]


def _mode(value: str | None) -> str:
    return value or NOT_DETECTED


def _decision(record: ApprovalRecord) -> str:
    labels = {option.value: option.label for option in record.request.options}
    label = labels.get(record.answer or "", record.answer)
    return f"- {record.request.question} → {label} ({ANSWERED_BY_TEXT[record.answered_by or '']})"
