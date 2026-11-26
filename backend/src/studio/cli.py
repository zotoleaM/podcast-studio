"""The `studio` command. Commands from later milestones are added with those milestones."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path
from typing import Annotated, NoReturn

import typer
from dotenv import load_dotenv

from studio.approvals import Approvals
from studio.config import (
    EPISODE_FILE,
    ConfigError,
    episode_file,
    find_root,
    job_dir,
    load_config,
    load_episode,
)
from studio.events import EventBus
from studio.fsutil import missing_disk, write_model
from studio.media import MediaError
from studio.models import JOB_ID_PATTERN, Event, JobInfo
from studio.orchestrator import JobFailed, run_job, run_single_step
from studio.pipeline.base import JobContext
from studio.pipeline.dummy import pipeline_steps
from studio.presets import (
    available_presets,
    choose_preset_name,
    fonts_dir,
    load_preset,
    presets_dir,
)
from studio.subtitle_preview import DEFAULT_FORMAT, FORMATS, PreviewError, make_preview

USAGE_ERROR = 2
JOB_ERROR = 1

app = typer.Typer(
    help="Agent-based podcast editing studio for Final Cut Pro.",
    no_args_is_help=True,
    add_completion=False,
)

JobOption = Annotated[str, typer.Option("--job", help="Job id; its files go to work/<job>/.")]
YesOption = Annotated[
    bool, typer.Option("--yes", help="Answer questions with the highest-confidence option.")
]
ForceOption = Annotated[bool, typer.Option("--force", help="Run again even if already up to date.")]
PresetOption = Annotated[
    str | None,
    typer.Option(
        "--subtitle-preset",
        help="Subtitle preset from presets/subtitles/; wins over the episode and studio.toml.",
    ),
]


@app.command()
def run(
    source: Annotated[Path, typer.Argument(help="The episode folder.")],
    job: JobOption,
    yes: YesOption = False,
    force: ForceOption = False,
    subtitle_preset: PresetOption = None,
) -> None:
    """Run the whole pipeline on an episode folder."""
    ctx = _build_context(job, source, yes=yes, subtitle_preset=subtitle_preset)
    steps = pipeline_steps()
    try:
        with _stop_if_disk_disappears(ctx.work_dir, ctx.source):
            run_job(ctx, steps, force=force)
    except JobFailed as exc:
        _fail(ctx, exc)
    typer.echo(f"Evenimente: {ctx.work_dir / 'events.jsonl'}")
    typer.echo(f"Raport: {ctx.work_dir / 'out' / 'report.md'}")


@app.command()
def step(
    name: Annotated[str, typer.Argument(help="The step to run.")],
    job: JobOption,
    source: Annotated[
        Path | None,
        typer.Option("--source", help="The episode folder; optional once the job has one."),
    ] = None,
    yes: YesOption = False,
    force: ForceOption = False,
    subtitle_preset: PresetOption = None,
) -> None:
    """Run a single step of a job."""
    steps = pipeline_steps()
    names = [candidate.name for candidate in steps]
    if name not in names:
        _usage_error(f"Pas necunoscut: {name}. Pași: {', '.join(names)}")
    # A step that reads only work/ (transcribe, diarize...) runs on another machine too, where
    # the footage isn't: audio.wav is enough to transcribe on a computer with more memory.
    needs_source = next(candidate for candidate in steps if candidate.name == name).reads_source
    ctx = _build_context(
        job, source, yes=yes, needs_source=needs_source, subtitle_preset=subtitle_preset
    )
    watched = [ctx.work_dir, ctx.source] if needs_source else [ctx.work_dir]
    try:
        with _stop_if_disk_disappears(*watched):
            run_single_step(ctx, steps, name, force=force)
    except JobFailed as exc:
        _fail(ctx, exc)


@app.command("subtitle-preview")
def subtitle_preview(
    job: JobOption,
    preset: Annotated[
        str | None,
        typer.Option("--preset", help="Subtitle preset; default: as for the job."),
    ] = None,
    start: Annotated[
        float | None,
        typer.Option("--start", help="Seconds on the reference timeline; default: the first card."),
    ] = None,
    seconds: Annotated[float, typer.Option("--seconds", help="How long the preview is.")] = 20,
    aspect: Annotated[
        str, typer.Option("--format", help=f"Frame: {', '.join(FORMATS)}.")
    ] = DEFAULT_FORMAT,
) -> None:
    """Burn a preset into a few seconds of the episode: work/<job>/previews/subtitles/."""
    if not re.fullmatch(JOB_ID_PATTERN, job):
        _usage_error(f"--job invalid: {job!r}. Sunt permise litere, cifre, _ și -.")
    if aspect not in FORMATS:
        _usage_error(f"Format necunoscut: {aspect}. Formate: {', '.join(FORMATS)}")
    root = find_root()
    known = available_presets(presets_dir(root))
    if preset is not None and preset not in known:
        _usage_error(f"Presetare necunoscută: {preset}. Presetări: {', '.join(known) or 'niciuna'}")
    try:
        config = load_config(root)
        work_dir = job_dir(config, root, job)
        _stop_if_disk_missing(work_dir)
        info = work_dir / "job.json"
        if not info.is_file():
            _usage_error(f"Jobul {job} nu există încă în {work_dir}.")
        bound = JobInfo.model_validate_json(info.read_text(encoding="utf-8")).source
        episode = load_episode(bound, root)
        style = load_preset(choose_preset_name(config, episode, preset), presets_dir(root))
    except ConfigError as exc:
        typer.echo(f"Configurație invalidă: {exc}", err=True)
        raise typer.Exit(JOB_ERROR) from exc
    try:
        preview = make_preview(
            work_dir,
            fonts_dir(root),
            config,
            episode,
            style,
            start=None if start is None else Fraction(str(start)),
            seconds=Fraction(str(seconds)),
            aspect=aspect,
        )
    except PreviewError as exc:
        _usage_error(str(exc))
    except MediaError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(JOB_ERROR) from exc
    for warning in preview.warnings:
        typer.echo(f"Atenție: {warning}", err=True)
    camera = preview.shot.source if preview.shot else "fără cameră"
    typer.echo(
        f"Preview {style.name}, {aspect}, {float(preview.start):g}–{float(preview.end):g} s "
        f"({camera}): {preview.path}"
    )


def _build_context(
    job: str,
    source: Path | None,
    *,
    yes: bool,
    needs_source: bool = True,
    subtitle_preset: str | None = None,
) -> JobContext:
    """Validate everything first, so that a refused command leaves nothing in work/."""
    if not re.fullmatch(JOB_ID_PATTERN, job):
        _usage_error(f"--job invalid: {job!r}. Sunt permise litere, cifre, _ și -.")
    root = find_root()
    if subtitle_preset is not None:
        known = available_presets(presets_dir(root))
        if subtitle_preset not in known:
            listed = ", ".join(known) or "niciuna"
            _usage_error(f"Presetare necunoscută: {subtitle_preset}. Presetări: {listed}")
    # Secrets (HF_TOKEN, ANTHROPIC_API_KEY) only from .env, never from the config files.
    load_dotenv(root / ".env")
    try:
        config = load_config(root)
        work_dir = job_dir(config, root, job)
        _stop_if_disk_missing(work_dir)
        if source is not None:
            _stop_if_disk_missing(source)
        resolved = _resolve_source(work_dir, job, source, needs_source=needs_source)
        episode = load_episode(resolved, root)
        if subtitle_preset is not None:  # the CLI wins over the episode
            episode = episode.model_copy(update={"subtitle_preset": subtitle_preset})
    except ConfigError as exc:
        typer.echo(f"Configurație invalidă: {exc}", err=True)
        raise typer.Exit(JOB_ERROR) from exc

    work_dir.mkdir(parents=True, exist_ok=True)
    write_model(work_dir / "job.json", JobInfo(job_id=job, source=resolved))
    bus = EventBus.for_file(job, work_dir / "events.jsonl", sinks=[_print_event])
    approvals = Approvals(work_dir, bus, config, yes=yes, output_fn=typer.echo)
    settings = episode_file(resolved, root)
    if not resolved.is_dir():
        # Messages stay short (MESSAGE_MAX_LENGTH), so the path goes to the terminal only.
        typer.echo(f"Folderul episodului lipsește aici: {resolved}", err=True)
        bus.emit("manager", "log", "Folderul episodului nu e pe acest calculator: rulez fără el.")
        if settings.parent == resolved:
            bus.emit(
                "manager",
                "warning",
                f"Nu văd {EPISODE_FILE} din folder: pune setările în "
                f"episodes/{resolved.name}.toml.",
            )
    elif settings.parent != resolved and (resolved / EPISODE_FILE).exists():
        bus.emit(
            "manager",
            "warning",
            f"Ignor {EPISODE_FILE} din folder: are prioritate {settings.name}.",
        )
    return JobContext(
        job_id=job,
        work_dir=work_dir,
        source=resolved,
        episode=episode,
        config=config,
        emit=bus.emit,
        ask=approvals.ask,
        episode_file=settings,
    )


def _resolve_source(
    work_dir: Path, job: str, source: Path | None, *, needs_source: bool = True
) -> Path:
    """The episode folder, keeping each job bound to one folder.

    Otherwise the cache would serve the results of one folder for another. A step that doesn't
    read the folder keeps the job's folder even where it doesn't exist (another computer).
    """
    info_path = work_dir / "job.json"
    bound = None
    if info_path.exists():
        bound = JobInfo.model_validate_json(info_path.read_text(encoding="utf-8")).source
    if source is None:
        if bound is None:
            _usage_error(f"Jobul {job} nu are încă un folder: folosește --source.")
        source = bound
        if not needs_source and not source.is_dir():
            return source
        _stop_if_disk_missing(source)
    resolved = source.expanduser().resolve()
    if not resolved.is_dir():
        _usage_error(f"Folderul nu există: {resolved}")
    if bound is not None and resolved != bound:
        typer.echo(
            f"Jobul {job} aparține folderului {bound}. Folosește alt --job sau șterge {work_dir}.",
            err=True,
        )
        raise typer.Exit(JOB_ERROR)
    return resolved


def _stop_if_disk_missing(path: Path) -> None:
    missing = missing_disk(path)
    if missing is not None:
        typer.echo(
            f"Discul extern nu e conectat, lipsește: {missing}. Conectează-l și reia jobul.",
            err=True,
        )
        raise typer.Exit(JOB_ERROR)


@contextmanager
def _stop_if_disk_disappears(*paths: Path) -> Iterator[None]:
    """A disk unplugged during a job: there is nowhere left to write the report or the error."""
    try:
        yield
    except OSError:
        for path in paths:
            _stop_if_disk_missing(path)
        raise


def _print_event(event: Event) -> None:
    # An approval shows up through its prompt and its resolution, not through the request.
    if event.type not in ("progress", "approval_requested"):
        typer.echo(f"[{event.agent}] {event.message}")


def _fail(ctx: JobContext, exc: JobFailed) -> NoReturn:
    typer.echo(f"Oprit. Detalii: {ctx.work_dir / 'error.log'}", err=True)
    raise typer.Exit(JOB_ERROR) from exc


def _usage_error(message: str) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(USAGE_ERROR)
