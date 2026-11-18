"""The reception agent's second step: CFR copies, reference audio and sync (§4).

Nothing here rewrites setup.json: what can only be known now (a camera whose sound doesn't match,
coverage gaps, drift) goes to sync.json and to warnings.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from fractions import Fraction
from itertools import pairwise
from pathlib import Path

import numpy as np

from studio import media
from studio.fsutil import write_model
from studio.models import (
    AgentId,
    ClipInfo,
    ClipSyncMethod,
    CoverageGap,
    Inventory,
    Setup,
    Source,
    Sync,
    SyncMethod,
)
from studio.pipeline.base import JobContext, Step
from studio.pipeline.setup import MIXDOWN, gap_between
from studio.pipeline.sync import (
    align_clip,
    coverage_gaps,
    drift_in_frames,
    parse_timecode,
    timecode_offset,
)
from studio.timeutil import format_clock, format_time, parse_time

REFERENCE_RATE = 16000
REFERENCE_PEAK = 0.95
DEFAULT_TIMELINE_FPS = Fraction(30)
MIN_GAP = Fraction(1, 2)
# A camera always starts and stops a little apart from the others: only a real gap gets a warning.
MIN_LEADING_GAP_WARNING = Fraction(30)
MIN_OTHER_GAP_WARNING = Fraction(2)
BYTES_PER_MEGABYTE = 1024 * 1024
# A join between two files of the reference is measured on this much sound on each side of it.
JOIN_CHECK_SECONDS = 60


@dataclass
class _Reference:
    """The timeline: audio.wav, plus where the clips it was built from sit on it."""

    samples: np.ndarray | None = None
    duration: Fraction = Fraction(0)
    positions: dict[str, Fraction] = field(default_factory=dict)
    source_ids: set[str] = field(default_factory=set)


class IngestStep(Step):
    def __init__(self) -> None:
        self.name = "ingest"
        self.agent: AgentId = "reception"
        self.requires = ["setup.json", "inventory.json"]
        self.produces = ["sync.json"]
        self.reads_source = True

    def run(self, ctx: JobContext) -> None:
        setup = ctx.setup
        assert setup is not None  # `requires` guarantees it
        inventory = Inventory.model_validate_json(
            (ctx.work_dir / "inventory.json").read_text(encoding="utf-8")
        )
        _Ingest(ctx, self.agent, setup, {clip.path: clip for clip in inventory.clips}).run()


@dataclass
class _Ingest:
    ctx: JobContext
    agent: AgentId
    setup: Setup
    clips: dict[str, ClipInfo]
    excluded: dict[str, str] = field(default_factory=dict)
    offsets: dict[str, Fraction] = field(default_factory=dict)
    methods: dict[str, ClipSyncMethod] = field(default_factory=dict)
    drift_seconds: dict[str, list[Fraction]] = field(default_factory=dict)
    # Reference members whose joins between files were all measured on another source's sound.
    measured_layouts: set[str] = field(default_factory=set)

    def run(self) -> None:
        cfr_copies = self._make_cfr_copies()
        reference = self._build_reference()
        self._sync_sources(reference)
        timeline_end = self._timeline_end(reference)
        sync = Sync(
            method=_overall_method(self.methods),
            offsets={key: format_time(offset) for key, offset in sorted(self.offsets.items())},
            clip_methods=dict(sorted(self.methods.items())),
            drift_frames=self._drift_frames(reference),
            excluded=self.excluded,
            coverage_gaps=self._coverage(timeline_end),
            cfr_copies=cfr_copies,
        )
        write_model(self.ctx.work_dir / "sync.json", sync)
        synced = sum(1 for method in self.methods.values() if method != "reference")
        self._log(f"Sincronizat {synced} clipuri, metoda: {sync.method or 'niciuna'}")

    # --- CFR ---

    def _make_cfr_copies(self) -> dict[str, str]:
        copies: dict[str, str] = {}
        for source in self.setup.sources:
            if source.kind != "camera" or source.excluded_reason:
                continue
            for path in source.clips:
                clip = self.clips[path]
                if not clip.vfr:
                    continue
                if not self.ctx.config.setup.transcode_vfr:
                    self._warn(f"{path} e VFR și transcode_vfr e oprit: Final Cut poate decala.")
                    continue
                copies[_key(source, path)] = self._cfr_copy(source, clip)
        return copies

    def _cfr_copy(self, source: Source, clip: ClipInfo) -> str:
        original = self.ctx.source / clip.path
        name = Path(clip.path).with_suffix(".mp4").name
        relative = f"media/{source.id}/{name}"
        destination = self.ctx.work_dir / relative
        if not destination.exists() or destination.stat().st_mtime_ns < original.stat().st_mtime_ns:
            self._log(f"{clip.path} e VFR: fac o copie CFR")
            media.make_cfr_copy(
                original,
                destination,
                Fraction(clip.fps or "30"),
                float(parse_time(clip.duration)),
                lambda done: self.ctx.emit(
                    self.agent, "progress", f"Copie CFR: {clip.path}", progress=done
                ),
            )
        size = destination.stat().st_size / BYTES_PER_MEGABYTE
        self._warn(f"{clip.path} e VFR: am făcut copie CFR în {relative} ({size:.1f} MB).")
        return relative

    # --- the reference audio ---

    def _build_reference(self) -> _Reference:
        reference_id = self.setup.reference_audio
        if reference_id is None:
            return _Reference()
        if reference_id == MIXDOWN:
            members = [s for s in self.setup.sources if s.kind == "mic" and s.has_audio]
        else:
            members = [s for s in self.setup.sources if s.id == reference_id]
        if not members:
            raise ValueError(f"referința audio {reference_id} nu există în setup")

        placed = self._place_members(members)
        if not placed:
            return _Reference()
        positions, source_ids, tracks = placed
        samples = _mix(tracks)
        path = self.ctx.work_dir / "audio.wav"
        media.write_wav(path, samples, REFERENCE_RATE)
        self._log(f"Am scris sunetul de referință ({reference_id})")
        return _Reference(
            samples=media.decode_audio(path, self.ctx.config.setup.sync_sample_rate),
            duration=Fraction(len(samples), REFERENCE_RATE),
            positions=positions,
            source_ids=source_ids,
        )

    def _place_members(
        self, members: list[Source]
    ) -> tuple[dict[str, Fraction], set[str], list[tuple[Fraction, np.ndarray]]] | None:
        """Where each member sits relative to the first sample of the earliest one."""
        layouts = {member.id: self._reference_layout(member, members) for member in members}
        anchor = max(members, key=lambda member: self._total_duration(member))
        rate = self.ctx.config.setup.sync_sample_rate
        anchor_samples = _render(self.ctx.source, self.clips, anchor, layouts[anchor.id], rate)
        starts: dict[str, Fraction] = {anchor.id: Fraction(0)}
        for member in members:
            if member.id == anchor.id:
                continue
            samples = _render(self.ctx.source, self.clips, member, layouts[member.id], rate)
            result = align_clip(samples, anchor_samples, rate)
            if result is None:
                self._exclude(member, "sunetul nu se potrivește cu celelalte microfoane")
                continue
            starts[member.id] = result.offset
            if result.drift_seconds is not None:
                self.drift_seconds.setdefault(member.id, []).append(result.drift_seconds)
        earliest = min(starts.values())

        positions: dict[str, Fraction] = {}
        tracks: list[tuple[Fraction, np.ndarray]] = []
        included = [member for member in members if member.id in starts]
        for member in included:
            start = starts[member.id] - earliest
            for path, position in layouts[member.id].items():
                positions[_key(member, path)] = start + position
            samples = _render(
                self.ctx.source, self.clips, member, layouts[member.id], REFERENCE_RATE
            )
            tracks.append((start, samples))
            if self._has_gap(member) and member.id not in self.measured_layouts:
                self._warn(f"{member.id} are o pauză între fișiere: poziția ei e aproximativă.")
        return positions, {member.id for member in included}, tracks

    def _layout(self, source: Source) -> dict[str, Fraction]:
        """The clips of a source one after another, with the gaps creation_time shows."""
        layout: dict[str, Fraction] = {}
        position = Fraction(0)
        for index, path in enumerate(source.clips):
            clip = self.clips[path]
            if index > 0:
                position += gap_between(self.clips[source.clips[index - 1]], clip)
            layout[path] = position
            position += parse_time(clip.duration)
        return layout

    def _reference_layout(self, member: Source, members: list[Source]) -> dict[str, Fraction]:
        """The layout of a reference member, with each join between its files measured by sound.

        creation_time places a file only within a couple of seconds, and nothing else on the
        timeline can check the reference against itself. So the end of one file and the start of
        the next are both found in another source's sound; on so short a stretch, that source's
        own drift doesn't matter. Where no source hears the join, creation_time stays, with a
        warning, unless there is no other source at all to be out of sync with.
        """
        layout = self._layout(member)
        if len(member.clips) < 2:
            return layout
        member_ids = {m.id for m in members}
        others = [
            source
            for source in self.setup.sources
            if source.id not in member_ids and source.excluded_reason is None
        ]
        if not others:
            return layout
        helpers = [path for source in others if source.has_audio for path in source.clips]
        rate = self.ctx.config.setup.sync_sample_rate
        decoded: dict[str, np.ndarray] = {}

        def audio(path: str) -> np.ndarray:
            if path not in decoded:
                decoded[path] = media.decode_audio(self.ctx.source / path, rate)
            return decoded[path]

        measured = {member.clips[0]: layout[member.clips[0]]}
        all_measured = True
        for earlier, later in pairwise(member.clips):
            # A generator: a helper is decoded only if the ones before it didn't hear the join.
            step = self._measured_step(audio(earlier), audio(later), (audio(h) for h in helpers))
            if step is None:
                all_measured = False
                step = layout[later] - layout[earlier]
                self._warn(
                    f"{member.id}: nu pot verifica după sunet unde începe {later}. Îl pun după "
                    "ora fișierului: poziția e aproximativă (câteva secunde)."
                )
            else:
                expected = (
                    layout[later] - layout[earlier] - parse_time(self.clips[earlier].duration)
                )
                found = step - parse_time(self.clips[earlier].duration)
                self._log(
                    f"{member.id}: {later} începe la {float(found):+.3f} s după fișierul dinainte "
                    f"(măsurat după sunet; ora fișierului spunea {float(expected):+.0f} s)."
                )
            measured[later] = measured[earlier] + step
        if all_measured:
            self.measured_layouts.add(member.id)
        return measured

    def _measured_step(
        self, earlier: np.ndarray, later: np.ndarray, helpers: Iterable[np.ndarray]
    ) -> Fraction | None:
        """How far after the start of `earlier` the start of `later` falls, from a helper's sound."""
        rate = self.ctx.config.setup.sync_sample_rate
        size = JOIN_CHECK_SECONDS * rate
        tail_start = max(0, len(earlier) - size)
        tail, head = earlier[tail_start:], later[:size]
        if not len(tail) or not len(head):
            return None
        for helper in helpers:
            if not len(helper):
                continue
            tail_found = align_clip(tail, helper, rate)
            head_found = align_clip(head, helper, rate) if tail_found else None
            if tail_found is not None and head_found is not None:
                return head_found.offset - (tail_found.offset - Fraction(tail_start, rate))
        return None

    def _has_gap(self, source: Source) -> bool:
        clips = [self.clips[path] for path in source.clips]
        return any(gap_between(earlier, later) > 0 for earlier, later in pairwise(clips))

    def _total_duration(self, source: Source) -> Fraction:
        return sum((parse_time(self.clips[path].duration) for path in source.clips), Fraction(0))

    # --- sync ---

    def _sync_sources(self, reference: _Reference) -> None:
        for path, position in reference.positions.items():
            source_id, _, clip_path = path.partition("/")
            self.offsets[path] = position - _lead(self.clips[clip_path])
            self.methods[path] = "reference"
            self.drift_seconds.setdefault(source_id, [])

        timecodes = self._timecode_positions(reference)
        others = [
            source
            for source in self.setup.sources
            if source.id not in reference.source_ids and source.excluded_reason is None
        ]
        for source in self.setup.sources:
            if source.excluded_reason:
                self._exclude_silently(source, source.excluded_reason)
        for index, source in enumerate(others):
            self.ctx.emit(
                self.agent,
                "progress",
                f"Sincronizez {source.id}",
                progress=index / max(len(others), 1),
            )
            self._sync_source(source, reference, timecodes)

    def _sync_source(
        self, source: Source, reference: _Reference, timecodes: dict[str, Fraction]
    ) -> None:
        override = self.ctx.episode.sources.get(source.id)
        manual = override.offset_seconds if override else None
        if manual is not None:
            start = Fraction(str(manual))
            for path, position in self._layout(source).items():
                self._place(source, path, start + position, "manual")
            return

        methods = self.ctx.config.setup.sync_methods
        use_audio = "audio" in methods and reference.samples is not None and source.has_audio
        mismatch_reported = False
        for path in source.clips:
            key = _key(source, path)
            clip = self.clips[path]
            measured = self._measure_clip(source, clip, reference) if use_audio else None
            timecode = timecodes.get(key)
            if timecode is not None and measured is not None:
                frame = 1 / Fraction(clip.fps or DEFAULT_TIMELINE_FPS)
                if abs(timecode - measured) > frame:
                    if not mismatch_reported:
                        self._warn(
                            f"Timecode-ul lui {source.id} nu se potrivește cu sunetul: "
                            "folosesc sunetul."
                        )
                        mismatch_reported = True
                    self._place(source, path, measured, "audio")
                else:
                    self._place(source, path, timecode, "timecode")
            elif timecode is not None:
                self._place(source, path, timecode, "timecode")
            elif measured is not None:
                self._place(source, path, measured, "audio")
            else:
                self.excluded[key] = "nu l-am putut sincroniza"
                self._warn(
                    f"{path} ({source.id}) nu se sincronizează: îl exclud. Pune offset_seconds "
                    "în episode.toml."
                )

    def _measure_clip(
        self, source: Source, clip: ClipInfo, reference: _Reference
    ) -> Fraction | None:
        """The position of the clip's first frame according to its sound."""
        assert reference.samples is not None
        rate = self.ctx.config.setup.sync_sample_rate
        samples = media.decode_audio(self.ctx.source / clip.path, rate)
        result = align_clip(samples, reference.samples, rate)
        if result is None:
            return None
        if result.drift_seconds is not None:
            self.drift_seconds.setdefault(source.id, []).append(result.drift_seconds)
        return result.offset - _lead(clip)

    def _timecode_positions(self, reference: _Reference) -> dict[str, Fraction]:
        """Positions from timecode. Empty unless every usable clip has one (§4)."""
        if "timecode" not in self.ctx.config.setup.sync_methods or not reference.positions:
            return {}
        usable = [source for source in self.setup.sources if source.excluded_reason is None]
        paths = [path for source in usable for path in source.clips]
        if not all(self.clips[path].timecode for path in paths):
            return {}

        anchor_key, anchor_position = min(reference.positions.items(), key=lambda item: item[1])
        anchor = self.clips[anchor_key.partition("/")[2]]
        anchor_fps = _clip_fps(anchor)
        limit = self.ctx.config.setup.max_offset_seconds
        positions: dict[str, Fraction] = {}
        for source in usable:
            first = self.clips[source.clips[0]]
            difference = timecode_offset(
                first.timecode or "", anchor.timecode or "", _clip_fps(first), anchor_fps, limit
            )
            if difference is None:
                self._warn(f"Timecode-ul lui {source.id} e prea departe: nu îl folosesc.")
                return {}
            anchor_time = parse_timecode(anchor.timecode or "", anchor_fps)
            for path in source.clips:
                clip = self.clips[path]
                elapsed = parse_timecode(clip.timecode or "", _clip_fps(clip)) - anchor_time
                positions[_key(source, path)] = anchor_position - _lead(anchor) + elapsed
        return positions

    def _place(self, source: Source, path: str, position: Fraction, method: SyncMethod) -> None:
        key = _key(source, path)
        self.offsets[key] = position
        self.methods[key] = method

    def _exclude(self, source: Source, reason: str) -> None:
        self._exclude_silently(source, reason)
        self._warn(f"{source.id}: {reason}. O exclud.")

    def _exclude_silently(self, source: Source, reason: str) -> None:
        """For a source whose warning was already given by the setup step."""
        for path in source.clips:
            self.excluded[_key(source, path)] = reason

    # --- what the sync found ---

    def _timeline_end(self, reference: _Reference) -> Fraction:
        ends = [reference.duration]
        for source in self.setup.sources:
            for path in source.clips:
                key = _key(source, path)
                if key in self.offsets:
                    ends.append(self.offsets[key] + parse_time(self.clips[path].duration))
        return max(ends)

    def _drift_frames(self, reference: _Reference) -> dict[str, float]:
        fps = self._timeline_fps()
        limit = self.ctx.config.setup.max_drift_frames
        result: dict[str, float] = {}
        for source_id, measurements in self.drift_seconds.items():
            frames = [drift_in_frames(value, fps) or 0.0 for value in measurements]
            worst = max(frames, key=abs, default=0.0)
            result[source_id] = round(worst, 3)
            if abs(worst) > limit:
                self._warn(
                    f"{source_id} are drift de {abs(worst):.1f} cadre: Final Cut nu îl corectează "
                    "în multicam."
                )
        return result

    def _timeline_fps(self) -> Fraction:
        for source in self.setup.sources:
            if source.kind == "camera" and source.fps and not source.excluded_reason:
                return Fraction(source.fps)
        return DEFAULT_TIMELINE_FPS

    def _coverage(self, timeline_end: Fraction) -> dict[str, list[CoverageGap]]:
        result: dict[str, list[CoverageGap]] = {}
        for source in self.setup.sources:
            if source.kind != "camera":
                continue
            spans = [
                (self.offsets[key], self.offsets[key] + parse_time(self.clips[path].duration))
                for path in source.clips
                if (key := _key(source, path)) in self.offsets
            ]
            if not spans:
                continue
            gaps = coverage_gaps(spans, timeline_end, min_gap=MIN_GAP)
            if not gaps:
                continue
            result[source.id] = [
                CoverageGap(start=format_time(start), end=format_time(end)) for start, end in gaps
            ]
            worth_saying = [
                gap
                for gap in gaps
                if gap[1] - gap[0]
                >= (MIN_LEADING_GAP_WARNING if gap[0] == 0 else MIN_OTHER_GAP_WARNING)
            ]
            if worth_saying:
                text = ", ".join(
                    f"{format_clock(start)}–{format_clock(end)}" for start, end in worth_saying
                )
                self._warn(f"{source.id} n-are imagine în: {text}.")
        return result

    def _warn(self, message: str) -> None:
        self.ctx.emit(self.agent, "warning", message)

    def _log(self, message: str) -> None:
        self.ctx.emit(self.agent, "log", message)


def _key(source: Source, path: str) -> str:
    return f"{source.id}/{path}"


def _lead(clip: ClipInfo) -> Fraction:
    return parse_time(clip.audio_lead)


def _clip_fps(clip: ClipInfo) -> Fraction:
    return Fraction(clip.fps) if clip.fps else DEFAULT_TIMELINE_FPS


def _overall_method(methods: dict[str, ClipSyncMethod]) -> SyncMethod | None:
    """What sync.json reports on top: the method of the clips that were really synced."""
    used = set(methods.values()) - {"reference"}
    for method in ("audio", "timecode", "manual"):
        if method in used:
            return method  # type: ignore[return-value]
    return None


def _render(
    root: Path,
    clips: dict[str, ClipInfo],
    source: Source,
    layout: dict[str, Fraction],
    rate: int,
) -> np.ndarray:
    """A source's sound on its own timeline, with silence in the gaps between its files."""
    parts = [
        (position, media.decode_audio(root / path, rate))
        for path, position in layout.items()
        if clips[path].has_audio
    ]
    return _mix_at_rate(parts, rate)


def _mix(tracks: list[tuple[Fraction, np.ndarray]]) -> np.ndarray:
    samples = _mix_at_rate(tracks, REFERENCE_RATE)
    peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
    return samples * (REFERENCE_PEAK / peak) if peak > REFERENCE_PEAK else samples


def _mix_at_rate(tracks: list[tuple[Fraction, np.ndarray]], rate: int) -> np.ndarray:
    placed = [(round(start * rate), samples) for start, samples in tracks]
    length = max((start + len(samples) for start, samples in placed), default=0)
    mixed = np.zeros(length, dtype=np.float32)
    for start, samples in placed:
        mixed[start : start + len(samples)] += samples
    return mixed
