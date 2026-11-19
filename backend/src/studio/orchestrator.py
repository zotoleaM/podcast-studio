"""Runs the steps in order: cache, capabilities and the lifecycle events of each step.

Retry is deferred until a real step needs it (docs/ARCHITECTURE.md).
"""

import traceback
from collections.abc import Sequence
from pathlib import Path

from studio.fsutil import atomic_write_text, visible_files
from studio.models import AgentId, Setup
from studio.pipeline.base import STEP_DONE_PREFIX, STEP_STARTED_PREFIX, JobContext, Step
from studio.pipeline.report import write_report


class JobFailed(Exception):
    """A step failed; the `error` event has already been emitted."""


def run_job(ctx: JobContext, steps: Sequence[Step], *, force: bool = False) -> None:
    """Run the whole pipeline. Raises JobFailed at the first step that fails."""
    ctx.emit("manager", "job_started", f"Pornesc jobul {ctx.job_id}")
    for step in steps:
        _execute(ctx, step, steps, force=force)
    ctx.emit("manager", "job_done", f"Jobul {ctx.job_id} e gata")


def run_single_step(
    ctx: JobContext, steps: Sequence[Step], name: str, *, force: bool = False
) -> None:
    """Run one step by name, under the same rules as in a full run."""
    by_name = {step.name: step for step in steps}
    if name not in by_name:
        raise KeyError(f"Pas necunoscut: {name}. Pași: {', '.join(by_name)}")
    _execute(ctx, by_name[name], steps, force=force)
    # Otherwise the report of an earlier stop would still say the job is stopped.
    write_report(ctx)


def _execute(ctx: JobContext, step: Step, steps: Sequence[Step], *, force: bool) -> None:
    try:
        if not step.enabled(ctx.setup):
            ctx.emit(step.agent, "log", f"Sar peste {step.name}: {step.disabled_reason}")
            return
        if not force and _is_up_to_date(ctx, step):
            ctx.emit(step.agent, "log", f"Sar peste {step.name}: rezultatul e la zi")
            return
        missing = _missing(ctx.work_dir, step.requires)
        if missing:
            raise FileNotFoundError(f"lipsesc fișierele de intrare: {', '.join(missing)}")

        ctx.emit(step.agent, "task_started", f"{STEP_STARTED_PREFIX}{step.name}")
        step.run(ctx)
        missing = _missing(ctx.work_dir, step.produces)
        if missing:
            raise FileNotFoundError(f"nu a scris: {', '.join(missing)}")
        if step.reads_source:
            atomic_write_text(_listing_path(ctx, step), _source_listing(ctx))
        settings = _fingerprint(ctx, step)
        if settings is not None:
            atomic_write_text(_fingerprint_path(ctx, step), settings)

        artifact = step.produces[0] if step.produces else None
        ctx.emit(step.agent, "task_done", f"{STEP_DONE_PREFIX}{step.name}", artifact=artifact)
        next_agent = _next_agent(ctx.setup, step, steps)
        if next_agent is not None:
            ctx.emit(
                step.agent,
                "handoff",
                f"Predau către {next_agent}",
                handoff_to=next_agent,
                artifact=artifact,
            )
    except Exception as exc:
        with (ctx.work_dir / "error.log").open("a", encoding="utf-8") as log:
            log.write(f"--- {step.name}\n{traceback.format_exc()}\n")
        message = f"{step.name}: {exc}"
        ctx.emit(step.agent, "error", message)
        _write_partial_report(ctx)
        raise JobFailed(message) from exc


def _write_partial_report(ctx: JobContext) -> None:
    """What worked and where it stopped. A failure here must not hide the original error."""
    try:
        write_report(ctx)
    except Exception:  # noqa: BLE001 - the traceback goes to error.log
        with (ctx.work_dir / "error.log").open("a", encoding="utf-8") as log:
            log.write(f"--- raport parțial\n{traceback.format_exc()}\n")


def _missing(work_dir: Path, relative_paths: Sequence[str]) -> list[str]:
    return [path for path in relative_paths if not (work_dir / path).exists()]


def _is_up_to_date(ctx: JobContext, step: Step) -> bool:
    """True if every output exists and none is older than any input."""
    if not step.produces or _missing(ctx.work_dir, step.produces):
        return False
    settings = _fingerprint(ctx, step)
    if settings is not None:
        stored = _fingerprint_path(ctx, step)
        if not stored.exists() or stored.read_text(encoding="utf-8") != settings:
            return False
    oldest_output = min((ctx.work_dir / path).stat().st_mtime_ns for path in step.produces)
    inputs = [ctx.work_dir / path for path in step.requires if (ctx.work_dir / path).exists()]
    if step.reads_source:
        # Not the folder's own mtime: Finder changes it by rewriting .DS_Store. A deleted file is
        # found through the listing of the previous run.
        listing = _listing_path(ctx, step)
        if listing.exists() and listing.read_text(encoding="utf-8") != _source_listing(ctx):
            return False
        inputs += _source_files(ctx)
    return all(path.stat().st_mtime_ns <= oldest_output for path in inputs)


def _fingerprint(ctx: JobContext, step: Step) -> str | None:
    """What else decides a step's result besides its input files (a model, a setting), if any."""
    fingerprint = getattr(step, "fingerprint", None)
    return fingerprint(ctx) if callable(fingerprint) else None


def _fingerprint_path(ctx: JobContext, step: Step) -> Path:
    return ctx.work_dir / "cache" / f"settings_{step.name}.txt"


def _listing_path(ctx: JobContext, step: Step) -> Path:
    return ctx.work_dir / "cache" / f"source_{step.name}.txt"


def _source_files(ctx: JobContext) -> list[Path]:
    """What a step reading the source depends on, including settings kept outside the folder."""
    files = visible_files(ctx.source)
    if ctx.episode_file is not None and ctx.episode_file.exists() and ctx.episode_file not in files:
        files.append(ctx.episode_file)
    return files


def _source_listing(ctx: JobContext) -> str:
    return "".join(f"{path}\n" for path in _source_files(ctx))


def _next_agent(setup: Setup | None, step: Step, steps: Sequence[Step]) -> AgentId | None:
    """The agent of the next enabled step, unless it is the same agent."""
    remaining = steps[list(steps).index(step) + 1 :]
    following = next((s for s in remaining if s.enabled(setup)), None)
    if following is None or following.agent == step.agent:
        return None
    return following.agent
