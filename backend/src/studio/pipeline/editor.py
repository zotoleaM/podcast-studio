"""The editor agent, main part: from who speaks and what was filmed to cuts.json, plus the tight
project (tight.json) and the markers (markers.json).

The rules themselves are in edit_rules.py. This module only gathers what they need from the files
of the job. Punch-ins, chapters and the final FCPXML come later, in editor(shorts).
"""

from collections.abc import Sequence
from fractions import Fraction
from typing import TypeVar

from pydantic import BaseModel

from studio.config import EpisodeConfig, StudioConfig, episode_fillers
from studio.fsutil import write_model
from studio.models import (
    AgentId,
    ClipInfo,
    ConfidenceFile,
    CutEntry,
    CutsFile,
    Inventory,
    MarkerEntry,
    MarkersFile,
    Setup,
    Source,
    SpeakersFile,
    Sync,
    TightFile,
    Transcript,
)
from studio.pipeline.base import JobContext, Step
from studio.pipeline.edit_rules import (
    AngleInfo,
    AngleRole,
    ConfidenceMap,
    Coverage,
    Cut,
    Interval,
    Marker,
    SpokenWord,
    TightPlan,
    TightRules,
    plan_cuts,
    plan_markers,
    plan_tight,
)
from studio.pipeline.setup import usable_cameras
from studio.timeutil import format_clock, format_span, parse_time

ModelT = TypeVar("ModelT", bound=BaseModel)

DEFAULT_PROJECT_FPS = Fraction(30)
INTERVALS_IN_A_MESSAGE = 3


def camera_role(source: Source, speakers: Sequence[str], requested: AngleRole | None) -> AngleRole:
    """What episode.toml says, or else what follows from who the camera shows."""
    if requested is not None:
        return requested
    shown = set(source.shows)
    if len(shown) <= 1 or len(speakers) <= 1:
        return "single"
    return "wide" if set(speakers) <= shown else "two-shot"


def build_angles(
    cameras: Sequence[Source], setup: Setup, episode: EpisodeConfig
) -> list[AngleInfo]:
    """Only real cameras: virtual angles need the faces from milestone 6 (docs/VISION.md §5)."""
    speakers = [speaker.id for speaker in setup.speakers]
    angles = []
    for source in cameras:
        override = episode.sources.get(source.id)
        role = camera_role(source, speakers, override.role if override else None)
        angles.append(AngleInfo(source.id, role, tuple(source.shows)))
    return angles


def build_coverage(
    cameras: Sequence[Source], sync: Sync, clips: dict[str, ClipInfo], fd: Fraction
) -> Coverage:
    return Coverage({source.id: _camera_spans(source, sync, clips, fd) for source in cameras})


def _camera_spans(
    source: Source, sync: Sync, clips: dict[str, ClipInfo], fd: Fraction
) -> list[Interval]:
    """Where a camera has image. A hole of up to a frame between its files isn't a real one."""
    spans = sorted(
        (start, start + parse_time(clips[clip].duration))
        for clip in source.clips
        if (offset := sync.offsets.get(f"{source.id}/{clip}")) is not None
        for start in [parse_time(offset)]
    )
    merged: list[Interval] = []
    for start, end in spans:
        if merged and start - merged[-1][1] <= fd:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def project_frame_duration(cameras: Sequence[Source], reference_audio: str | None) -> Fraction:
    """The project has the fps of the reference camera (§4), or else of the first usable one."""
    ordered = sorted(cameras, key=lambda source: source.id != reference_audio)
    fps = next((source.fps for source in ordered if source.fps), None)
    return 1 / (Fraction(fps) if fps else DEFAULT_PROJECT_FPS)


def project_duration(speakers: SpeakersFile, coverage: Coverage) -> Fraction:
    """As long as the sound used in all projects; without any, as long as the image."""
    if speakers.duration > 0:
        return speakers.duration
    return max(
        (end for spans in coverage.intervals.values() for _, end in spans), default=Fraction(0)
    )


def to_file(cuts: Sequence[Cut], fd: Fraction) -> CutsFile:
    return CutsFile(
        frame_duration=fd,
        duration=cuts[-1].end if cuts else Fraction(0),
        cuts=[
            CutEntry(
                angle=cut.angle,
                start=cut.start,
                end=cut.end,
                reason=cut.reason,
                review=cut.review,
            )
            for cut in cuts
        ],
    )


class EditorMainStep(Step):
    def __init__(self, requires: list[str]) -> None:
        self.name = "editor_main"
        self.agent: AgentId = "editor"
        self.requires = requires
        self.produces = ["cuts.json", "tight.json", "markers.json"]

    def fingerprint(self, ctx: JobContext) -> str:
        """The settings the cuts, the tight project and the markers follow."""
        config = ctx.config
        return "\n".join(
            [
                config.edit.model_dump_json(),
                config.jumpcut.model_dump_json(),
                config.subtitles.model_dump_json(include={"pause_split"}),
                ",".join(episode_fillers(config, ctx.episode)),
                config.extras.model_dump_json(include={"marker_words", "long_pause"}),
            ]
        )

    def run(self, ctx: JobContext) -> None:
        setup = ctx.setup
        assert setup is not None  # `requires` guarantees it
        sync = _read(ctx, "sync.json", Sync)
        inventory = _read(ctx, "inventory.json", Inventory)
        speakers = _read(ctx, "speakers.json", SpeakersFile)
        confidence = _read(ctx, "confidence.json", ConfidenceFile)

        cameras = usable_cameras(setup, sync)
        fd = project_frame_duration(cameras, setup.reference_audio)
        clips = {clip.path: clip for clip in inventory.clips}
        coverage = build_coverage(cameras, sync, clips, fd)
        duration = project_duration(speakers, coverage)
        cuts = plan_cuts(
            speakers.turns,
            build_angles(cameras, setup, ctx.episode),
            coverage,
            ConfidenceMap(confidence.intervals),
            duration,
            fd,
            ctx.config.edit,
        )
        write_model(ctx.work_dir / "cuts.json", to_file(cuts, fd))

        self._warn_about_limits(ctx, setup, cameras, cuts)
        review = sum(1 for cut in cuts if cut.review)
        ctx.emit(self.agent, "log", f"Montaj: {len(cuts)} cadre, {review} de verificat")

        words = self._words(ctx)
        tight = plan_tight(
            cuts, words, speakers.turns, tight_rules(ctx.config, ctx.episode), coverage, fd
        )
        write_model(ctx.work_dir / "tight.json", tight_file(tight, cuts, fd))
        markers = plan_markers(
            cuts,
            words,
            tight.unsure,
            fillers=episode_fillers(ctx.config, ctx.episode),
            marker_words=ctx.config.extras.marker_words,
            long_pause=_fraction(ctx.config.extras.long_pause),
            fd=fd,
        )
        write_model(ctx.work_dir / "markers.json", markers_file(markers, fd))
        self._report_tight(ctx, tight, cuts, markers)

    def _words(self, ctx: JobContext) -> list[SpokenWord]:
        """The transcript's words; none if there is no transcript, said once, where it matters."""
        path = ctx.work_dir / "transcript.json"
        transcript = (
            Transcript.model_validate_json(path.read_text(encoding="utf-8"))
            if path.exists()
            else None
        )
        words = spoken_words(transcript) if transcript is not None else []
        if not words and (transcript is None or transcript.model is None):
            # transcribe already said why there is no transcript
            ctx.emit(self.agent, "log", "Fără transcript: proiectul tight nu taie nimic.")
        elif not words:
            ctx.emit(
                self.agent, "warning", "Transcriptul n-are cuvinte: proiectul tight nu taie nimic."
            )
        return words

    def _report_tight(
        self, ctx: JobContext, tight: TightPlan, cuts: Sequence[Cut], markers: Sequence[Marker]
    ) -> None:
        if tight.unsure:
            ctx.emit(
                self.agent,
                "warning",
                f"{len(tight.unsure)} pauze lângă cuvinte cu timp ghicit: rămân în tight, cu „verifică”.",
            )
        source = cuts[-1].end if cuts else Fraction(0)
        ctx.emit(
            self.agent,
            "log",
            f"Tight: {format_clock(tight.duration)} din {format_clock(source)}, "
            f"{len(tight.removed)} tăieturi",
            artifact="tight.json",
        )
        counts = {
            kind: sum(1 for m in markers if m.kind == kind) for kind in ("check", "filler", "pause")
        }
        ctx.emit(
            self.agent,
            "log",
            f"Marcaje: {counts['check']} verifică, {counts['filler']} filler, {counts['pause']} pauză",
            artifact="markers.json",
        )

    def _warn_about_limits(
        self, ctx: JobContext, setup: Setup, cameras: Sequence[Source], cuts: Sequence[Cut]
    ) -> None:
        if setup.capabilities.virtual_angles and not (ctx.work_dir / "faces.json").exists():
            ctx.emit(
                self.agent,
                "warning",
                "Unghiurile virtuale n-au încă date despre fețe: tai doar pe camerele reale.",
            )
        if not cuts:
            return
        if not cameras:
            ctx.emit(self.agent, "warning", "Nicio cameră utilizabilă: proiectul n-are imagine.")
            return
        holes = [cut for cut in cuts if cut.angle is None]
        if holes:
            shown = ", ".join(
                format_span(cut.start, cut.end) for cut in holes[:INTERVALS_IN_A_MESSAGE]
            )
            more = "…" if len(holes) > INTERVALS_IN_A_MESSAGE else ""
            ctx.emit(self.agent, "warning", f"Nicio cameră n-are imagine în: {shown}{more}.")


def spoken_words(transcript: Transcript) -> list[SpokenWord]:
    """A word without an aligned time (score None) is marked, so nothing is cut next to it."""
    return [
        SpokenWord(word.text, word.start, word.end, timed=word.score is not None)
        for segment in transcript.segments
        for word in segment.words
        if word.text.strip()
    ]


def tight_rules(config: StudioConfig, episode: EpisodeConfig) -> TightRules:
    return TightRules(
        max_pause=_fraction(config.jumpcut.max_pause),
        padding=_fraction(config.jumpcut.padding),
        remove_fillers=config.jumpcut.remove_fillers,
        filler_pause=_fraction(config.subtitles.pause_split),
        min_shot=_fraction(config.edit.min_shot),
        fillers=tuple(episode_fillers(config, episode)),
    )


def tight_file(tight: TightPlan, cuts: Sequence[Cut], fd: Fraction) -> TightFile:
    return TightFile(
        frame_duration=fd,
        source_duration=cuts[-1].end if cuts else Fraction(0),
        duration=tight.duration,
        cuts=[
            CutEntry(
                angle=cut.angle, start=cut.start, end=cut.end, reason=cut.reason, review=cut.review
            )
            for cut in tight.cuts
        ],
        removed=list(tight.removed),
    )


def markers_file(markers: Sequence[Marker], fd: Fraction) -> MarkersFile:
    return MarkersFile(
        frame_duration=fd,
        markers=[
            MarkerEntry(kind=m.kind, start=m.start, duration=m.duration, note=m.note)
            for m in markers
        ],
    )


def _fraction(value: float) -> Fraction:
    return Fraction(str(value))


def _read(ctx: JobContext, name: str, model: type[ModelT]) -> ModelT:
    return model.model_validate_json((ctx.work_dir / name).read_text(encoding="utf-8"))
