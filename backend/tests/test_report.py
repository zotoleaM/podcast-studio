from pathlib import Path

from studio.config import EpisodeConfig, StudioConfig
from studio.events import EventBus
from studio.fsutil import write_model
from studio.models import (
    ApprovalOption,
    ApprovalRecord,
    ApprovalRequest,
    ApprovalsFile,
    Event,
    Setup,
)
from studio.pipeline.base import JobContext
from studio.pipeline.report import ReportStep, build_report


def event(seq: int, type_: str, message: str) -> Event:
    return Event(
        seq=seq,
        job_id="ep01",
        agent="reception",
        type=type_,
        message=message,
        ts="2026-11-05T03:40:00.123Z",
    )


def record(answered_by: str, answer: str = "a") -> ApprovalRecord:
    request = ApprovalRequest(
        id="q1",
        kind="setup",
        question="Camera 2 îl arată pe Mihai?",
        options=[ApprovalOption(value="a", label="Da")],
    )
    return ApprovalRecord(
        request=request, agent="reception", status="resolved", answer=answer, answered_by=answered_by
    )


def build(events: list[Event] | None = None, approvals: list[ApprovalRecord] | None = None) -> str:
    return build_report(
        "ep01",
        Path("/samples/ep01"),
        Setup(),
        events or [],
        ApprovalsFile(records=approvals or []),
    )


def test_report_names_the_job_and_the_folder() -> None:
    report = build()
    assert "ep01" in report
    assert "/samples/ep01" in report


def test_report_says_the_mode_was_not_detected_instead_of_guessing() -> None:
    assert "nedetectat" in build()


def test_report_shows_the_detected_modes() -> None:
    report = build_report(
        "ep01",
        Path("/s"),
        Setup(audio_mode="MIX", video_mode="DEDICATED", label="B"),
        [],
        ApprovalsFile(),
    )
    assert "MIX" in report
    assert "DEDICATED" in report
    assert "B" in report


def test_report_lists_every_warning() -> None:
    report = build([event(0, "warning", "Camera fără audio"), event(1, "warning", "Drift mare")])
    assert "Camera fără audio" in report
    assert "Drift mare" in report


def test_a_warning_repeated_by_a_rerun_appears_once() -> None:
    report = build([event(0, "warning", "Camera fără audio"), event(5, "warning", "Camera fără audio")])
    assert report.count("Camera fără audio") == 1


def test_other_events_stay_out_of_the_report() -> None:
    assert "Doar o informație" not in build([event(0, "log", "Doar o informație")])


def test_report_says_when_there_are_no_warnings() -> None:
    assert "Niciun avertisment" in build()


def test_report_lists_decisions_taken_with_yes() -> None:
    report = build(approvals=[record("yes")])
    assert "Camera 2 îl arată pe Mihai?" in report
    assert "Da" in report
    assert "--yes" in report


def test_report_lists_decisions_taken_by_config() -> None:
    report = build(approvals=[record("config")])
    assert "Camera 2 îl arată pe Mihai?" in report
    assert "studio.toml" in report


def test_answers_i_gave_myself_are_not_automatic_decisions() -> None:
    report = build(approvals=[record("terminal")])
    assert "Camera 2 îl arată pe Mihai?" not in report
    assert "Nicio decizie automată" in report


def test_report_step_writes_the_file_through_a_real_bus(tmp_path: Path) -> None:
    work_dir = tmp_path / "work"
    bus = EventBus.for_file("ep01", work_dir / "events.jsonl")
    bus.emit("reception", "warning", "Camera fără audio")
    write_model(work_dir / "setup.json", Setup())
    ctx = JobContext(
        job_id="ep01",
        work_dir=work_dir,
        source=tmp_path,
        episode=EpisodeConfig(),
        config=StudioConfig(),
        emit=bus.emit,
        ask=lambda _agent, _request: "",
    )
    ReportStep(requires=[]).run(ctx)
    assert "Camera fără audio" in (work_dir / "out" / "report.md").read_text(encoding="utf-8")
