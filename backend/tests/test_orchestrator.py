import itertools
import json
import os
from collections.abc import Callable
from pathlib import Path

import pytest

from studio.approvals import Approvals, ApprovalUnavailable
from studio.config import EpisodeConfig, StudioConfig
from studio.events import EventBus, read_events
from studio.fsutil import atomic_write_text, write_model
from studio.models import AgentId, Capabilities, Event, Inventory, Setup, SetupRefined
from studio.orchestrator import JobFailed, run_job, run_single_step
from studio.pipeline.base import JobContext, Step
from studio.pipeline.dummy import pipeline_steps


class FakeStep(Step):
    def __init__(
        self,
        name: str,
        agent: AgentId = "reception",
        requires: list[str] | None = None,
        produces: list[str] | None = None,
        *,
        fail_with: Exception | None = None,
        writes_outputs: bool = True,
        is_enabled: bool = True,
        reads_source: bool = False,
    ) -> None:
        self.name = name
        self.agent = agent
        self.requires = requires or []
        self.produces = [f"{name}.json"] if produces is None else produces
        self.fail_with = fail_with
        self.writes_outputs = writes_outputs
        self.is_enabled = is_enabled
        self.reads_source = reads_source
        self.disabled_reason = "motivul meu"
        self.runs = 0

    def enabled(self, setup: Setup | None) -> bool:
        return self.is_enabled

    def run(self, ctx: JobContext) -> None:
        self.runs += 1
        if self.fail_with:
            raise self.fail_with
        if self.writes_outputs:
            for output in self.produces:
                atomic_write_text(ctx.work_dir / output, "{}")


@pytest.fixture
def source(tmp_path: Path) -> Path:
    folder = tmp_path / "source"
    folder.mkdir()
    return folder


@pytest.fixture
def make_ctx(tmp_path: Path, source: Path) -> Callable[..., JobContext]:
    work_dir = tmp_path / "work"

    def make(*, yes: bool = True) -> JobContext:
        bus = EventBus.for_file("ep01", work_dir / "events.jsonl")
        config = StudioConfig()
        approvals = Approvals(work_dir, bus, config, yes=yes, is_tty=lambda: False)
        return JobContext(
            job_id="ep01",
            work_dir=work_dir,
            source=source,
            episode=EpisodeConfig(),
            config=config,
            emit=bus.emit,
            ask=approvals.ask,
        )

    return make


@pytest.fixture
def ctx(make_ctx: Callable[..., JobContext]) -> JobContext:
    return make_ctx()


def events_of(ctx: JobContext) -> list[Event]:
    return read_events(ctx.work_dir / "events.jsonl")


def types_of(ctx: JobContext) -> list[str]:
    return [event.type for event in events_of(ctx)]


def set_mtime(path: Path, seconds: int) -> None:
    os.utime(path, (seconds, seconds))


def test_a_job_is_framed_by_job_started_and_job_done(ctx: JobContext) -> None:
    run_job(ctx, [FakeStep("a")])
    assert types_of(ctx) == ["job_started", "task_started", "task_done", "job_done"]
    assert {events_of(ctx)[0].agent, events_of(ctx)[-1].agent} == {"manager"}


def test_steps_run_in_order(ctx: JobContext) -> None:
    run_job(ctx, [FakeStep("a", "reception"), FakeStep("b", "editor")])
    started = [e.agent for e in events_of(ctx) if e.type == "task_started"]
    assert started == ["reception", "editor"]


def test_handoff_goes_to_the_next_agent_with_the_artifact(ctx: JobContext) -> None:
    run_job(ctx, [FakeStep("a", "reception"), FakeStep("b", "editor")])
    handoff = next(e for e in events_of(ctx) if e.type == "handoff")
    assert (handoff.agent, handoff.handoff_to, handoff.artifact) == (
        "reception",
        "editor",
        "a.json",
    )


def test_task_done_comes_before_handoff(ctx: JobContext) -> None:
    run_job(ctx, [FakeStep("a", "reception"), FakeStep("b", "editor")])
    assert types_of(ctx)[:4] == ["job_started", "task_started", "task_done", "handoff"]


def test_no_handoff_to_the_same_agent(ctx: JobContext) -> None:
    run_job(ctx, [FakeStep("a", "reception"), FakeStep("b", "reception")])
    assert "handoff" not in types_of(ctx)


def test_no_handoff_after_the_last_step(ctx: JobContext) -> None:
    run_job(ctx, [FakeStep("a")])
    assert "handoff" not in types_of(ctx)


def test_handoff_skips_a_disabled_step(ctx: JobContext) -> None:
    steps = [
        FakeStep("a", "reception"),
        FakeStep("b", "vision", is_enabled=False),
        FakeStep("c", "editor"),
    ]
    run_job(ctx, steps)
    handoff = next(e for e in events_of(ctx) if e.type == "handoff")
    assert handoff.handoff_to == "editor"


def test_disabled_step_does_not_run_and_logs_why(ctx: JobContext) -> None:
    step = FakeStep("a", is_enabled=False)
    run_job(ctx, [step])
    assert step.runs == 0
    logs = [e for e in events_of(ctx) if e.type == "log"]
    assert len(logs) == 1
    assert "motivul meu" in logs[0].message
    assert "task_started" not in types_of(ctx)


def test_finished_step_is_skipped_on_rerun_with_a_log(make_ctx: Callable[..., JobContext]) -> None:
    step = FakeStep("a")
    run_job(make_ctx(), [step])
    ctx = make_ctx()
    run_job(ctx, [step])
    assert step.runs == 1
    assert types_of(ctx)[-3:] == ["job_started", "log", "job_done"]


def test_force_runs_a_finished_step_again(make_ctx: Callable[..., JobContext]) -> None:
    step = FakeStep("a")
    run_job(make_ctx(), [step])
    run_job(make_ctx(), [step], force=True)
    assert step.runs == 2


def test_step_runs_again_if_an_input_is_newer_than_its_output(ctx: JobContext) -> None:
    first = FakeStep("a")
    second = FakeStep("b", requires=["a.json"])
    run_job(ctx, [first, second])
    set_mtime(ctx.work_dir / "b.json", 1000)
    set_mtime(ctx.work_dir / "a.json", 2000)
    run_job(ctx, [first, second])
    assert (first.runs, second.runs) == (1, 2)


def test_step_is_skipped_if_its_output_is_newer_than_its_input(ctx: JobContext) -> None:
    first = FakeStep("a")
    second = FakeStep("b", requires=["a.json"])
    run_job(ctx, [first, second])
    set_mtime(ctx.work_dir / "a.json", 1000)
    set_mtime(ctx.work_dir / "b.json", 2000)
    run_job(ctx, [first, second])
    assert second.runs == 1


def test_step_runs_again_if_one_of_its_outputs_is_missing(ctx: JobContext) -> None:
    step = FakeStep("a", produces=["x.json", "y.json"])
    run_job(ctx, [step])
    (ctx.work_dir / "y.json").unlink()
    run_job(ctx, [step])
    assert step.runs == 2


def test_step_without_outputs_always_runs(ctx: JobContext) -> None:
    step = FakeStep("a", produces=[])
    run_job(ctx, [step])
    run_job(ctx, [step])
    assert step.runs == 2


def test_a_new_file_in_the_source_folder_reruns_a_step_that_reads_it(
    ctx: JobContext, source: Path
) -> None:
    step = FakeStep("a", reads_source=True)
    run_job(ctx, [step])
    set_mtime(ctx.work_dir / "a.json", 1000)
    (source / "cam_a.mp4").write_bytes(b"")
    run_job(ctx, [step])
    assert step.runs == 2


def test_a_deleted_file_in_the_source_folder_reruns_a_step_that_reads_it(
    ctx: JobContext, source: Path
) -> None:
    (source / "cam_a.mp4").write_bytes(b"")
    step = FakeStep("a", reads_source=True)
    run_job(ctx, [step])
    (source / "cam_a.mp4").unlink()
    run_job(ctx, [step])
    assert step.runs == 2


@pytest.mark.parametrize("name", [".DS_Store", "._cam_a.mp4", ".Trashes/old.mp4"])
def test_a_hidden_file_doesnt_rerun_a_step_that_reads_the_source(
    ctx: JobContext, source: Path, name: str
) -> None:
    (source / "cam_a.mp4").write_bytes(b"")
    step = FakeStep("a", reads_source=True)
    run_job(ctx, [step])
    hidden = source / name
    hidden.parent.mkdir(exist_ok=True)
    hidden.write_bytes(b"")
    set_mtime(source / "cam_a.mp4", 900)
    set_mtime(ctx.work_dir / "a.json", 1000)
    set_mtime(hidden, 2000)
    set_mtime(source, 2000)  # what Finder does to the folder when it rewrites .DS_Store
    run_job(ctx, [step])
    assert step.runs == 1


def test_a_new_file_in_the_source_folder_is_ignored_by_other_steps(
    ctx: JobContext, source: Path
) -> None:
    step = FakeStep("a")
    run_job(ctx, [step])
    set_mtime(ctx.work_dir / "a.json", 1000)
    (source / "cam_a.mp4").write_bytes(b"")
    run_job(ctx, [step])
    assert step.runs == 1


def test_a_failing_step_stops_the_job_with_an_error_event(ctx: JobContext) -> None:
    after = FakeStep("b")
    with pytest.raises(JobFailed):
        run_job(ctx, [FakeStep("a", "reception", fail_with=ValueError("boom")), after])
    assert after.runs == 0
    last = events_of(ctx)[-1]
    assert (last.type, last.agent) == ("error", "reception")
    assert "boom" in last.message
    assert "job_done" not in types_of(ctx)


def test_the_traceback_goes_to_error_log(ctx: JobContext) -> None:
    with pytest.raises(JobFailed):
        run_job(ctx, [FakeStep("a", fail_with=ValueError("boom"))])
    log = (ctx.work_dir / "error.log").read_text(encoding="utf-8")
    assert "Traceback" in log
    assert "ValueError: boom" in log


def test_a_step_that_doesnt_write_its_output_is_an_error(ctx: JobContext) -> None:
    with pytest.raises(JobFailed, match=r"a\.json"):
        run_job(ctx, [FakeStep("a", writes_outputs=False)])
    assert types_of(ctx)[-1] == "error"


def test_missing_input_is_a_clear_error_and_the_step_does_not_run(ctx: JobContext) -> None:
    step = FakeStep("b", requires=["a.json"])
    with pytest.raises(JobFailed, match=r"a\.json"):
        run_job(ctx, [step])
    assert step.runs == 0
    assert "task_started" not in types_of(ctx)
    assert types_of(ctx)[-1] == "error"


def test_single_step_runs_only_that_step_without_job_events(ctx: JobContext) -> None:
    first, second = FakeStep("a"), FakeStep("b")
    run_single_step(ctx, [first, second], "b")
    assert (first.runs, second.runs) == (0, 1)
    assert types_of(ctx) == ["task_started", "task_done"]


def test_single_step_uses_the_cache_unless_forced(ctx: JobContext) -> None:
    step = FakeStep("a")
    run_single_step(ctx, [step], "a")
    run_single_step(ctx, [step], "a")
    assert step.runs == 1
    run_single_step(ctx, [step], "a", force=True)
    assert step.runs == 2


def test_single_step_with_a_missing_input_fails(ctx: JobContext) -> None:
    with pytest.raises(JobFailed):
        run_single_step(ctx, [FakeStep("b", requires=["a.json"])], "b")


def test_single_step_with_an_unknown_name_lists_the_valid_ones(ctx: JobContext) -> None:
    with pytest.raises(KeyError, match="a, b"):
        run_single_step(ctx, [FakeStep("a"), FakeStep("b")], "zzz")


# --- the whole pipeline, on an empty folder ---


def dummy_by_name() -> dict[str, Step]:
    return {step.name: step for step in pipeline_steps()}


def test_dummy_pipeline_follows_the_flow_from_the_spec() -> None:
    assert [step.name for step in pipeline_steps()] == [
        "setup",
        "ingest",
        "transcribe",
        "diarize",
        "vision",
        "captions",
        "editor_main",
        "clipper",
        "producer_preview",
        "shorts_approval",
        "producer",
        "copywriter",
        "editor_shorts",
        "report",
    ]


def test_every_dummy_step_input_is_produced_by_an_earlier_always_on_step() -> None:
    available: set[str] = set()
    for step in pipeline_steps():
        assert set(step.requires) <= available, step.name
        if step.name != "vision":
            available |= set(step.produces)


@pytest.mark.parametrize(
    "flags",
    [
        dict(zip(Capabilities.model_fields, values))
        for values in itertools.product([False, True], repeat=len(Capabilities.model_fields))
    ],
    ids=lambda flags: "+".join(k for k, v in flags.items() if v) or "none",
)
def test_only_vision_depends_on_capabilities(flags: dict[str, bool]) -> None:
    setup = Setup(capabilities=Capabilities(**flags))
    for name, step in dummy_by_name().items():
        expected = flags["vision"] if name == "vision" else True
        assert step.enabled(setup) is expected, name


def test_before_setup_exists_only_vision_is_off() -> None:
    enabled = {name for name, step in dummy_by_name().items() if step.enabled(None)}
    assert enabled == set(dummy_by_name()) - {"vision"}


def test_empty_folder_claims_nothing_and_warns(ctx: JobContext) -> None:
    run_job(ctx, pipeline_steps())
    setup = Setup.model_validate_json((ctx.work_dir / "setup.json").read_text(encoding="utf-8"))
    assert (setup.audio_mode, setup.video_mode, setup.label) == (None, None, None)
    assert setup.sources == []
    assert [w.code for w in setup.warnings] == ["NO_MEDIA"]
    warnings = [e for e in events_of(ctx) if e.type == "warning"]
    assert [e.agent for e in warnings] == ["reception"]


def test_dummy_vision_is_skipped_with_a_log(ctx: JobContext) -> None:
    run_job(ctx, pipeline_steps())
    assert not (ctx.work_dir / "dummy" / "vision.json").exists()
    vision_starts = [e for e in events_of(ctx) if e.type == "task_started" and e.agent == "vision"]
    assert vision_starts == []
    assert any(e.type == "log" and "vision" in e.message.lower() for e in events_of(ctx))


def test_dummy_vision_runs_when_the_capability_is_on(ctx: JobContext) -> None:
    write_model(ctx.work_dir / "inventory.json", Inventory())
    write_model(ctx.work_dir / "setup.json", Setup(capabilities=Capabilities(vision=True)))
    run_job(ctx, pipeline_steps())
    # setup reruns only with --force, so the capability written above is still in effect
    assert (ctx.work_dir / "dummy" / "vision.json").exists()


def test_dummy_shorts_approval_asks_through_approvals(ctx: JobContext) -> None:
    run_job(ctx, pipeline_steps())
    types = types_of(ctx)
    assert types.count("approval_requested") == 1
    assert types.count("approval_resolved") == 1
    answers = json.loads((ctx.work_dir / "answers.json").read_text(encoding="utf-8"))
    marker = json.loads((ctx.work_dir / "dummy" / "shorts_approval.json").read_text("utf-8"))
    assert marker["answer"] == answers[marker["approval_id"]]


def test_without_terminal_or_yes_the_job_stops_at_the_question(
    make_ctx: Callable[..., JobContext],
) -> None:
    ctx = make_ctx(yes=False)
    with pytest.raises(JobFailed, match="--yes") as failure:
        run_job(ctx, pipeline_steps())
    assert isinstance(failure.value.__cause__, ApprovalUnavailable)
    assert types_of(ctx)[-1] == "error"
    assert "approval_requested" not in types_of(ctx)


def test_every_dummy_step_follows_the_event_contract(ctx: JobContext) -> None:
    run_job(ctx, pipeline_steps())
    events = events_of(ctx)
    assert events[0].type == "job_started"
    assert events[-1].type == "job_done"
    assert [e.seq for e in events] == list(range(len(events)))
    for step in pipeline_steps():
        if step.name == "vision":
            continue
        own = [e.type for e in events if e.agent == step.agent]
        assert "task_started" in own
        assert "task_done" in own


def test_a_second_run_of_the_dummy_pipeline_skips_everything(
    make_ctx: Callable[..., JobContext],
) -> None:
    run_job(make_ctx(), pipeline_steps())
    ctx = make_ctx()
    count_before = len(events_of(ctx))
    run_job(ctx, pipeline_steps())
    new = [e.type for e in events_of(ctx)[count_before:]]
    assert "task_started" not in new
    assert "approval_requested" not in new
    assert new[0] == "job_started"
    assert new[-1] == "job_done"


def test_setup_property_applies_the_refined_modes(ctx: JobContext) -> None:
    assert ctx.setup is None
    write_model(ctx.work_dir / "setup.json", Setup(audio_mode="MIX", video_mode="DEDICATED"))
    assert ctx.setup.video_mode == "DEDICATED"
    write_model(ctx.work_dir / "setup_refined.json", SetupRefined(video_mode="SINGLE"))
    assert (ctx.setup.audio_mode, ctx.setup.video_mode) == ("MIX", "SINGLE")


# --- the partial report ---


def failing_step(name: str) -> FakeStep:
    return FakeStep(name, "editor", fail_with=RuntimeError("s-a stricat"))


def test_a_failed_job_writes_a_partial_report(ctx: JobContext) -> None:
    steps = [FakeStep("a", "reception"), failing_step("b"), FakeStep("c", "editor")]
    with pytest.raises(JobFailed):
        run_job(ctx, steps)
    report = (ctx.work_dir / "out" / "report.md").read_text(encoding="utf-8")
    assert "Raport parțial" in report
    assert "Pași reușiți: a" in report
    assert "Oprit la: b:" in report
    assert "error.log" in report


def test_a_failed_single_step_writes_a_partial_report(ctx: JobContext) -> None:
    with pytest.raises(JobFailed):
        run_single_step(ctx, [failing_step("b")], "b")
    assert "Raport parțial" in (ctx.work_dir / "out" / "report.md").read_text(encoding="utf-8")


def test_a_broken_report_does_not_hide_the_original_error(ctx: JobContext) -> None:
    (ctx.work_dir / "sync.json").write_text("not json", encoding="utf-8")
    with pytest.raises(JobFailed, match="b:"):
        run_job(ctx, [failing_step("b")])
    log = (ctx.work_dir / "error.log").read_text(encoding="utf-8")
    assert "raport parțial" in log


def test_a_single_step_that_succeeds_replaces_the_partial_report(ctx: JobContext) -> None:
    with pytest.raises(JobFailed):
        run_single_step(ctx, [FakeStep("a", fail_with=ValueError("nu"))], "a")
    report = ctx.work_dir / "out" / "report.md"
    assert "Raport parțial" in report.read_text(encoding="utf-8")

    run_single_step(ctx, [FakeStep("a")], "a")

    assert "Raport parțial" not in report.read_text(encoding="utf-8")
