from fractions import Fraction
from pathlib import Path

from studio.config import EpisodeConfig, StudioConfig
from studio.events import EventBus
from studio.fsutil import write_model
from studio.models import (
    ApprovalOption,
    ApprovalRecord,
    ApprovalRequest,
    ApprovalsFile,
    ConfidenceFile,
    ConfidenceInterval,
    CutEntry,
    CutsFile,
    Event,
    ReferenceChoice,
    ReferenceScore,
    Setup,
    Source,
    SpeakersFile,
    SpeakerTurn,
    Sync,
)
from studio.pipeline.base import JobContext
from studio.pipeline.report import ReportStep, build_report


def test_the_report_says_who_speaks_and_how_much_is_uncertain(tmp_path: Path) -> None:
    speakers = SpeakersFile(
        strategy="hybrid",
        duration=Fraction(100),
        turns=[
            SpeakerTurn(speaker="host", start=Fraction(0), end=Fraction(60), source="mic"),
            SpeakerTurn(
                speaker="guest", start=Fraction(60), end=Fraction(90), source="diarization"
            ),
        ],
    )
    confidence = ConfidenceFile(
        intervals=[
            ConfidenceInterval(start=Fraction(60), end=Fraction(85), confidence=0.4),
            ConfidenceInterval(start=Fraction(85), end=Fraction(90), confidence=0.7),
        ]
    )
    report = build_report(
        "ep", tmp_path, None, [], ApprovalsFile(), None, speakers, confidence, 0.5
    )
    assert "## Cine vorbește" in report
    assert "microfoane + diarizare" in report
    assert "- host: 1.0 min" in report
    assert "- guest: 0.5 min" in report
    assert "Confidență scăzută: 25% din episod" in report


def test_without_turns_the_report_does_not_claim_any_confidence(tmp_path: Path) -> None:
    speakers = SpeakersFile(strategy="none", duration=Fraction(100))
    report = build_report(
        "ep", tmp_path, None, [], ApprovalsFile(), None, speakers, ConfidenceFile(), 0.5
    )
    assert "necunoscut" in report
    assert "Confidență" not in report


def test_the_report_describes_the_cuts_and_the_time_without_image(tmp_path: Path) -> None:
    cuts = CutsFile(
        frame_duration=Fraction(1, 30),
        duration=Fraction(120),
        cuts=[
            CutEntry(angle=None, start=Fraction(0), end=Fraction(4, 5), reason="no_coverage"),
            CutEntry(angle="wide", start=Fraction(4, 5), end=Fraction(60), reason="silence"),
            CutEntry(
                angle="cam",
                start=Fraction(60),
                end=Fraction(120),
                reason="low_confidence",
                review=True,
            ),
        ],
    )
    report = build_report("ep", tmp_path, None, [], ApprovalsFile(), cuts=cuts)
    assert "- Cadre: 3" in report
    assert "- De verificat: 1" in report
    assert "- cam: 1.0 min" in report
    assert "- Fără imagine: 00:00 (0.8 s)" in report


def test_the_report_has_no_cut_section_before_the_editor(tmp_path: Path) -> None:
    assert "Montaj" not in build_report("ep", tmp_path, None, [], ApprovalsFile())


def test_the_report_has_no_speaker_section_before_diarize(tmp_path: Path) -> None:
    assert "Cine vorbește" not in build_report("ep", tmp_path, None, [], ApprovalsFile())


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
        request=request,
        agent="reception",
        status="resolved",
        answer=answer,
        answered_by=answered_by,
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
    report = build(
        [event(0, "warning", "Camera fără audio"), event(5, "warning", "Camera fără audio")]
    )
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


def test_a_finished_job_says_so_and_lists_its_steps() -> None:
    events = [
        event(0, "job_started", "Pornesc"),
        event(1, "task_started", "Încep: setup"),
        event(2, "task_done", "Gata: setup"),
        event(3, "task_started", "Încep: ingest"),
        event(4, "task_done", "Gata: ingest"),
        event(5, "task_started", "Încep: report"),  # the last step writes the report itself
    ]
    report = build(events)
    assert "Job terminat." in report
    assert "Pași reușiți: setup, ingest" in report
    assert "parțial" not in report


def test_a_step_run_on_its_own_is_not_a_finished_job() -> None:
    """Like ep02: after `studio step ingest` the report said "Job terminat"."""
    events = [
        event(0, "task_started", "Încep: ingest"),
        event(1, "task_done", "Gata: ingest"),
    ]
    report = build(events)
    assert "Job terminat" not in report
    assert "pași rulați separat" in report


def test_a_run_killed_halfway_is_partial_even_without_an_error() -> None:
    events = [
        event(0, "job_started", "Pornesc"),
        event(1, "task_started", "Încep: transcribe"),
        event(2, "task_done", "Gata: transcribe"),
        event(3, "task_started", "Încep: diarize"),  # the laptop went to sleep here
    ]
    report = build(events)
    assert "Job terminat" not in report
    assert "nu a ajuns la capăt" in report
    assert "Pași reușiți: transcribe" in report


def test_a_step_rerun_after_a_finished_job_keeps_it_finished() -> None:
    events = [
        event(0, "job_started", "Pornesc"),
        event(1, "task_started", "Încep: report"),
        event(2, "task_done", "Gata: report"),
        event(3, "task_started", "Încep: captions"),
        event(4, "task_done", "Gata: captions"),
    ]
    assert "Job terminat." in build(events)


def test_a_stopped_job_says_where() -> None:
    events = [
        event(0, "task_started", "Încep: setup"),
        event(1, "task_done", "Gata: setup"),
        event(2, "task_started", "Încep: ingest"),
        event(3, "error", "ingest: fișier stricat"),
    ]
    report = build(events)
    assert "Raport parțial" in report
    assert "Pași reușiți: setup" in report
    assert "Oprit la: ingest: fișier stricat" in report


def test_an_error_fixed_by_a_rerun_disappears() -> None:
    events = [
        event(0, "task_started", "Încep: ingest"),
        event(1, "error", "ingest: fișier stricat"),
        event(2, "job_started", "Pornesc"),
        event(3, "task_started", "Încep: ingest"),
        event(4, "task_done", "Gata: ingest"),
        event(5, "task_started", "Încep: report"),
    ]
    report = build(events)
    assert "parțial" not in report
    assert "stricat" not in report


def test_a_warning_fixed_by_a_rerun_of_its_step_disappears() -> None:
    events = [
        event(0, "task_started", "Încep: setup"),
        event(1, "warning", "Camera fără audio"),
        event(2, "task_done", "Gata: setup"),
        event(3, "task_started", "Încep: setup"),
        event(4, "task_done", "Gata: setup"),
    ]
    assert "Camera fără audio" not in build(events)


def test_a_warning_of_a_cached_step_stays_when_another_step_reruns() -> None:
    events = [
        event(0, "task_started", "Încep: setup"),
        event(1, "warning", "Camera fără audio"),
        event(2, "task_done", "Gata: setup"),
        event(3, "task_started", "Încep: ingest"),
        event(4, "task_done", "Gata: ingest"),
    ]
    assert "Camera fără audio" in build(events)


def test_the_report_describes_sources_and_sync() -> None:
    setup = Setup(
        reference_audio="cam_wide",
        sources=[
            Source(id="cam_wide", kind="camera", clips=["a.mp4"]),
            Source(id="cam_b", kind="camera", clips=["b.mp4"], excluded_reason="fără sunet"),
        ],
    )
    sync = Sync(
        method="audio",
        offsets={"cam_wide/a.mp4": "0s"},
        clip_methods={"cam_wide/a.mp4": "reference"},
        drift_frames={"cam_wide": 0.0},
        excluded={"cam_b/b.mp4": "fără sunet"},
    )
    report = build_report("ep01", Path("/x"), setup, [], ApprovalsFile(), sync)
    assert "Referință audio: cam_wide" in report
    assert "cam_b (camera): b.mp4 — exclusă: fără sunet" in report
    assert "Metodă: audio" in report
    assert "cam_wide/a.mp4: 0s (reference)" in report
    assert "Exclus cam_b/b.mp4: fără sunet" in report


def test_the_report_gives_the_reference_scores_and_the_reason() -> None:
    setup = Setup(
        reference_audio="cam_a",
        reference_choice=ReferenceChoice(
            reason="Cel mai bun scor: 0.90, față de 0.70 (cam_b).",
            scores=[
                ReferenceScore(
                    source="cam_a",
                    score=0.9,
                    snr_db=35.5,
                    clipping_percent=0.01,
                    balance_db=9.2,
                    coverage=1.0,
                ),
                ReferenceScore(
                    source="cam_b",
                    score=0.7,
                    snr_db=20,
                    clipping_percent=0,
                    balance_db=None,
                    coverage=0.5,
                ),
            ],
        ),
        sources=[Source(id="cam_a", kind="camera", clips=["a.mp4"])],
    )
    report = build_report("ep", Path("/ep"), setup, [], ApprovalsFile())
    assert "Motiv: Cel mai bun scor: 0.90" in report
    assert "cam_a: scor 0.90 (semnal/zgomot 35.5 dB" in report
    assert "diferență între vorbitori 9.2 dB" in report
    assert "fără vorbire" in report
    assert "acoperire 50%" in report


def test_the_report_names_the_transcription_model_and_its_approximate_words(
    tmp_path: Path,
) -> None:
    from studio.models import Transcript, TranscriptSegment, TranscriptWord

    words = [
        TranscriptWord(text="Bună", start=Fraction(0), end=Fraction(1, 2), score=0.9),
        TranscriptWord(text="2026", start=Fraction(1, 2), end=Fraction(1)),
    ]
    transcript = Transcript(
        language="ro",
        model="whisperx 3.8.6 large-v3 int8",
        segments=[TranscriptSegment(start=Fraction(0), end=Fraction(1), text="x", words=words)],
    )
    report = build_report("ep", tmp_path, None, [], ApprovalsFile(), transcript=transcript)
    assert "- Model: whisperx 3.8.6 large-v3 int8" in report
    assert "- Segmente: 1, cuvinte: 2" in report
    assert "- Cuvinte cu timp aproximativ: 1" in report


def test_an_empty_transcript_points_to_the_warnings(tmp_path: Path) -> None:
    from studio.models import Transcript

    report = build_report(
        "ep", tmp_path, None, [], ApprovalsFile(), transcript=Transcript(language="ro")
    )
    assert "Netranscris" in report
