"""The reception agent's first step: inventory and classification (docs/SETUP_DETECTION.md).

`detect_setup` and what it calls are pure: they work on the inventory and get their answers
through `ask`, so the whole matrix can be tested without media.
"""

import importlib.util
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction
from itertools import pairwise
from pathlib import Path, PurePosixPath

import numpy as np

from studio import media
from studio.config import EpisodeConfig, EpisodeSource, StudioConfig
from studio.fsutil import is_hidden, write_model
from studio.models import (
    AgentId,
    ApprovalKind,
    ApprovalOption,
    ApprovalRequest,
    AudioMeasure,
    AudioMode,
    Capabilities,
    ClipInfo,
    Inventory,
    ReferenceChoice,
    ReferenceScore,
    Setup,
    SetupWarning,
    Source,
    Speaker,
    Sync,
    VideoMode,
)
from studio.pipeline.audio_quality import MEASURE_RATE, measure_audio, score_reference
from studio.pipeline.base import JobContext, Step
from studio.timeutil import parse_time

MEDIA_SUFFIXES = {
    ".mp4",
    ".mov",
    ".m4v",
    ".mkv",
    ".mts",
    ".m2ts",
    ".avi",
    ".mxf",
    ".wav",
    ".bwf",
    ".aif",
    ".aiff",
    ".mp3",
    ".m4a",
    ".flac",
    ".ogg",
    ".aac",
}
MIXDOWN = "mixdown"
ALL_SPEAKERS = "all"

CREATION_TIME_TOLERANCE_SECONDS = 2  # creation_time has a resolution of one second
LIKELY_SAME_RECORDING_GAP_SECONDS = 120
CAMERA_COUNTER_MIN_DIGITS = 3
GOPRO_NAME = re.compile(r"^(G[A-Z])(\d{2})(\d{4})$", re.IGNORECASE)
# DJI_<start date-time>_<counter>_<lens>; the date changes with every file, so the counter orders
# them. A copy suffix like "-004" or " 2" (Finder, exports) is ignored.
DJI_NAME = re.compile(r"^(DJI)_\d{14}_(\d{4})_([A-Z])(?:[-_ ].*)?$", re.IGNORECASE)
NUMBERED_NAME = re.compile(r"^(.*?)(\d+)$")
DEFAULT_SPEAKER_COUNT = 2
MAX_SPEAKER_COUNT_OPTION = 4
FPS_MISMATCH_RATIO = Fraction(1, 100)
FOUR_K_LONG_SIDE = 3840
GAPPED_REFERENCE_PENALTY = Fraction(1, 2)
# A camera stamps either the start or the end of a file, so creation_time can hide a gap of a few
# seconds between files: a source in several files places its later ones less surely.
SPLIT_REFERENCE_PENALTY = Fraction(9, 10)

Ask = Callable[[ApprovalRequest], str]
MeasureAudio = Callable[[Source], AudioMeasure]


def classify_audio(speaker_count: int, speakers_with_mic: int) -> AudioMode:
    if speakers_with_mic == 0:
        return "MIX"
    return "PER_MIC" if speakers_with_mic >= speaker_count else "HYBRID"


def classify_video(shows: Sequence[Sequence[str]], speakers: Sequence[str]) -> VideoMode | None:
    """`shows` holds, for each usable camera, the speakers it films."""
    if not shows:
        return None
    if len(shows) == 1 and len(speakers) == 1:
        return "SINGLE"
    has_own_camera = {
        speaker for speaker in speakers if any(list(camera) == [speaker] for camera in shows)
    }
    if len(speakers) == 1 or set(speakers) <= has_own_camera:
        return "DEDICATED"
    has_wide = any(set(speakers) <= set(camera) for camera in shows)
    return "WIDE_ONLY" if has_wide and not has_own_camera else "PARTIAL"


def compute_capabilities(
    cameras: int, speakers: int, video_mode: VideoMode | None, *, vision: bool
) -> Capabilities:
    """What can be done with this many usable cameras and speakers. Also used when refining."""
    virtual_angles = vision and video_mode in ("WIDE_ONLY", "PARTIAL")
    several_cameras = cameras > 1
    return Capabilities(
        switching=several_cameras or virtual_angles,
        virtual_angles=virtual_angles,
        vision=vision,
        split_screen=speakers > 1 and (several_cameras or virtual_angles),
    )


def usable_cameras(setup: Setup, sync: Sync) -> list[Source]:
    """The cameras with at least one clip placed on the timeline."""
    return [
        source
        for source in setup.sources
        if source.kind == "camera"
        and source.excluded_reason is None
        and any(f"{source.id}/{clip}" in sync.offsets for clip in source.clips)
    ]


def mode_label(audio_mode: str | None, video_mode: str | None) -> str | None:
    """A = PER_MIC, B = MIX or HYBRID on cameras, C = on a wide, D = one speaker, one camera."""
    if video_mode == "SINGLE":
        return "D"
    if audio_mode == "PER_MIC":
        return "A"
    if audio_mode in ("MIX", "HYBRID"):
        if video_mode in ("DEDICATED", "PARTIAL"):
            return "B"
        if video_mode == "WIDE_ONLY":
            return "C"
    return None


def group_clips(clips: Sequence[ClipInfo], ask: Ask) -> list[list[ClipInfo]]:
    """Split the clips into sources: the files of one camera or recorder stay together."""
    buckets: dict[tuple[str, str, str | None, str], list[tuple[int, ClipInfo]]] = {}
    for clip in clips:
        prefix, sequence = _name_parts(clip.path)
        key = (clip.kind, str(PurePosixPath(clip.path).parent), clip.device, prefix)
        buckets.setdefault(key, []).append((sequence, clip))

    groups: list[list[ClipInfo]] = []
    for bucket in buckets.values():
        bucket_groups: list[list[ClipInfo]] = []
        for _, clip in sorted(bucket, key=lambda item: (item[0], item[1].path)):
            target = _group_to_continue(bucket_groups, clip, ask)
            if target is None:
                bucket_groups.append([clip])
            else:
                target.append(clip)
        groups.extend(bucket_groups)
    return sorted(groups, key=lambda group: group[0].path)


def detect_setup(
    inventory: Inventory,
    episode: EpisodeConfig,
    config: StudioConfig,
    ask: Ask,
    *,
    vision_available: bool,
    measure: MeasureAudio | None = None,
) -> Setup:
    """Classify an episode. Whatever can't be done becomes a warning, not a stop.

    `measure` listens to a source's sound. Without it, cameras are compared only by duration.
    """
    if not inventory.clips and inventory.unreadable:
        return Setup(warnings=_unreadable_warnings(inventory))
    if not inventory.clips:
        return Setup(warnings=[_warning("NO_MEDIA", "N-am găsit niciun fișier media în folder.")])

    detection = _Detection(inventory, episode, config, ask, vision_available, measure)
    return detection.run()


@dataclass
class _Detection:
    inventory: Inventory
    episode: EpisodeConfig
    config: StudioConfig
    ask: Ask
    vision_available: bool
    measure: MeasureAudio | None = None
    warnings: list[SetupWarning] = field(default_factory=list)
    clips: dict[str, ClipInfo] = field(init=False)
    offsets: dict[str, float] = field(default_factory=dict)
    reference_choice: ReferenceChoice | None = None

    def __post_init__(self) -> None:
        self.clips = {clip.path: clip for clip in self.inventory.clips}

    def run(self) -> Setup:
        self.warnings.extend(_unreadable_warnings(self.inventory))
        sources = self._build_sources()
        speakers = self._resolve_speakers(sources)
        self._assign_tracks(sources)
        self._assign_mics(sources, speakers)
        self._mark_excluded_cameras(sources)
        self._resolve_shows(sources, speakers)

        cameras = [source for source in sources if source.kind == "camera"]
        usable = [source for source in cameras if source.excluded_reason is None]
        names = [speaker.id for speaker in speakers]
        with_mic = sum(1 for speaker in speakers if speaker.mic)
        audio_mode = classify_audio(len(speakers), with_mic)
        video_mode = classify_video([source.shows for source in usable], names)
        capabilities = compute_capabilities(
            len(usable),
            len(names),
            video_mode,
            vision=self.vision_available and self.config.vision.enabled,
        )
        self._limit_warnings(usable, names, audio_mode, video_mode, capabilities)
        reference = self._reference_audio(sources, speakers, audio_mode)
        if audio_mode == "HYBRID" and self._reference_is_only_mics(reference, sources, speakers):
            self._warn(
                "HYBRID_REFERENCE",
                "Referința vine din microfoane: cine n-are microfon se aude slab în ea.",
            )
        return Setup(
            audio_mode=audio_mode,
            video_mode=video_mode,
            label=mode_label(audio_mode, video_mode),
            reference_audio=reference,
            reference_choice=self.reference_choice,
            sources=sources,
            speakers=speakers,
            warnings=self.warnings,
            capabilities=capabilities,
        )

    def _warn(self, code: str, message: str) -> None:
        self.warnings.append(_warning(code, message))

    # --- sources ---

    def _build_sources(self) -> list[Source]:
        """Sources whose files episode.toml lists first, then automatic groups for the rest.

        A source named in episode.toml without `files` names the automatic group of the file with
        that name, so giving a role to a camera that split its recording keeps all its files
        together (ep02: the DJI's second file became a camera of its own).
        """
        claimed: set[str] = set()
        groups: list[tuple[str | None, list[ClipInfo]]] = []
        by_name: dict[str, EpisodeSource] = {}
        for source_id, override in self.episode.sources.items():
            if not override.files:
                by_name[source_id] = override
                continue
            found = self._claim_override(source_id, override, claimed)
            if found:
                groups.append((source_id, found))
                claimed |= {clip.path for clip in found}
                self._note_offset(source_id, override)
        remaining = [clip for clip in self.inventory.clips if clip.path not in claimed]
        for group in group_clips(remaining, self.ask):
            stems = {PurePosixPath(clip.path).stem for clip in group}
            name = next((source_id for source_id in by_name if source_id in stems), None)
            if name is not None:
                self._note_offset(name, by_name.pop(name))
            groups.append((name, group))

        used = {source_id for source_id, _ in groups if source_id is not None}
        separate_audio = sum(1 for _, group in groups if group[0].kind == "audio")
        sources = []
        for source_id, group in groups:
            if source_id is None:
                source_id = _unique_id(_slug(PurePosixPath(group[0].path).stem), used)
                used.add(source_id)
            sources.append(self._make_source(source_id, group, separate_audio))
        return sources

    def _note_offset(self, source_id: str, override: EpisodeSource) -> None:
        if override.offset_seconds is not None:
            self.offsets[source_id] = override.offset_seconds

    def _claim_override(
        self, source_id: str, override: EpisodeSource, claimed: set[str]
    ) -> list[ClipInfo]:
        found = []
        for path in override.files:
            clip = self.clips.get(path)
            if clip is None:
                self._warn("SOURCE_FILE_MISSING", f"Sursa {source_id}: lipsește fișierul {path}.")
            else:
                found.append(clip)
        return found

    def _make_source(self, source_id: str, group: list[ClipInfo], separate_audio: int) -> Source:
        first = group[0]
        is_video = first.kind == "video"
        mic_files = self._mic_files()
        if is_video:
            kind = "camera"
        elif (
            any(clip.path in mic_files for clip in group)
            or separate_audio > 1
            and not self._toml_names_microphones()
        ):
            kind = "mic"
        else:
            kind = "recorder"
        if any(clip.channels > 1 and self._channels_are_tracks_in_toml(clip) for clip in group):
            kind = "camera" if is_video else "recorder"
        return Source(
            id=source_id,
            kind=kind,
            clips=[clip.path for clip in group],
            fps=first.fps,
            width=first.width,
            height=first.height,
            has_audio=any(clip.has_audio for clip in group),
            vfr=any(clip.vfr for clip in group),
            timecode=first.timecode,
        )

    def _mic_files(self) -> set[str]:
        """Files named as a whole microphone in episode.toml (not one channel of a recorder)."""
        return {
            speaker.mic
            for speaker in self.episode.speakers
            if speaker.mic and "#" not in speaker.mic
        }

    def _toml_names_microphones(self) -> bool:
        return any(speaker.mic for speaker in self.episode.speakers)

    def _channels_are_tracks_in_toml(self, clip: ClipInfo) -> bool:
        prefix = f"{clip.path}#"
        return any((speaker.mic or "").startswith(prefix) for speaker in self.episode.speakers)

    # --- speakers ---

    def _resolve_speakers(self, sources: list[Source]) -> list[Speaker]:
        if self.episode.speakers:
            return [
                Speaker(id=speaker.id, name=speaker.name or speaker.id, mic=None)
                for speaker in self.episode.speakers
            ]
        tracks = self._likely_track_count(sources)
        default = tracks if tracks >= 2 else DEFAULT_SPEAKER_COUNT
        top = max(MAX_SPEAKER_COUNT_OPTION, default)
        answer = self._question(
            "setup.speaker_count",
            "setup",
            "Câți vorbitori sunt în acest episod?",
            [
                (str(count), str(count), 0.6 if count == default else 0.2)
                for count in range(1, top + 1)
            ],
        )
        return [
            Speaker(id=f"speaker_{index}", name=f"Vorbitor {index}", mic=None)
            for index in range(1, int(answer) + 1)
        ]

    def _likely_track_count(self, sources: list[Source]) -> int:
        count = 0
        for source in sources:
            if source.kind == "camera":
                continue
            clip = self.clips[source.clips[0]]
            if clip.channels > 2 or (clip.channels == 2 and clip.independent_channels):
                count += clip.channels
            else:
                count += 1
        return count

    # --- tracks and microphones ---

    def _assign_tracks(self, sources: list[Source]) -> None:
        """Decide which audio is usable as microphones, per source."""
        for source in sources:
            clip = self.clips[source.clips[0]]
            if not clip.has_audio:
                continue
            is_camera = source.kind == "camera"
            named_in_toml = self._channels_are_tracks_in_toml(clip)
            if clip.channels > 2 or named_in_toml:
                source.tracks = _channel_tracks(clip) if clip.channels > 1 else [clip.path]
            elif clip.channels == 2 and clip.independent_channels:
                if self._channels_answer(source, is_camera) == "tracks":
                    source.tracks = _channel_tracks(clip)
                elif not is_camera:
                    source.tracks = [clip.path]
            elif not is_camera:
                source.tracks = [clip.path]

    def _channels_answer(self, source: Source, is_camera: bool) -> str:
        """Ask if two different channels are two microphones. A camera defaults to one mix."""
        mix_confidence, tracks_confidence = (0.7, 0.3) if is_camera else (0.3, 0.7)
        return self._question(
            f"setup.channels.{source.id}",
            "setup",
            f"{source.id} are canale stânga/dreapta diferite. Sunt microfoane separate?",
            [
                ("mix", "Nu, e un singur sunet", mix_confidence),
                ("tracks", "Da, câte un microfon pe canal", tracks_confidence),
            ],
        )

    def _assign_mics(self, sources: list[Source], speakers: list[Speaker]) -> None:
        tracks = [track for source in sources for track in source.tracks]
        requested = {s.id: s.mic for s in self.episode.speakers if s.mic}
        if requested:
            for speaker in speakers:
                mic = requested.get(speaker.id)
                if mic is None:
                    continue
                if self._mic_exists(mic):
                    speaker.mic = mic
                else:
                    self._warn("MIC_NOT_FOUND", f"Nu găsesc microfonul {mic} ({speaker.name}).")
            return
        if not tracks:
            return
        if len(tracks) == 1:
            # One file for several speakers is a mix; it is a microphone only for a single speaker.
            if len(speakers) == 1:
                speakers[0].mic = tracks[0]
            return
        for index, speaker in enumerate(speakers):
            default = tracks[index] if index < len(tracks) else "none"
            options = [(t, t, 0.6 if t == default else 0.2) for t in tracks]
            options.append(("none", "Niciun microfon", 0.6 if default == "none" else 0.1))
            answer = self._question(
                f"mapping.mic.{speaker.id}",
                "mapping",
                f"Care e microfonul lui {speaker.name}?",
                options,
            )
            speaker.mic = None if answer == "none" else answer

    def _mic_exists(self, mic: str) -> bool:
        path, _, channel = mic.partition("#")
        clip = self.clips.get(path)
        if clip is None or not clip.has_audio:
            return False
        if not channel:
            return True
        return channel.isdecimal() and 1 <= int(channel) <= clip.channels

    # --- cameras ---

    def _mark_excluded_cameras(self, sources: list[Source]) -> None:
        cameras_have_timecode = "timecode" in self.config.setup.sync_methods and all(
            self.clips[path].timecode for source in sources for path in source.clips
        )
        for source in sources:
            if source.kind != "camera" or source.has_audio:
                continue
            if source.id in self.offsets or cameras_have_timecode:
                continue
            source.excluded_reason = "fără sunet și fără timecode"
            self._warn(
                "CAMERA_EXCLUDED",
                f"{source.id} nu are sunet nici timecode: o exclud. Pune offset_seconds în "
                "episode.toml.",
            )

    def _resolve_shows(self, sources: list[Source], speakers: list[Speaker]) -> None:
        names = [speaker.id for speaker in speakers]
        cameras = [source for source in sources if source.kind == "camera"]
        pointing: dict[str, list[str]] = {}
        for speaker in self.episode.speakers:
            if speaker.camera:
                pointing.setdefault(speaker.camera, []).append(speaker.id)

        usable = [source for source in cameras if source.excluded_reason is None]
        ordered = sorted(usable, key=self._camera_rank, reverse=True)
        guess = {source.id: index for index, source in enumerate(ordered)}
        for source in cameras:
            override = self.episode.sources.get(source.id)
            role = override.role if override else None
            if role == "wide":
                source.shows = list(names)
            elif source.id in pointing:
                source.shows = pointing[source.id]
            elif (
                len(names) == 1
                or len(usable) == 1
                and role is None
                or role == "two-shot"
                and len(names) == 2
            ):
                source.shows = list(names)
            elif source.excluded_reason is None:
                source.shows = self._ask_shows(source, speakers, guess[source.id])

    def _camera_rank(self, source: Source) -> tuple[int, Fraction]:
        """The camera most likely to be the wide: the largest image, then the longest."""
        pixels = (source.width or 0) * (source.height or 0)
        return pixels, self._total_duration(source)

    def _ask_shows(self, source: Source, speakers: list[Speaker], guess: int) -> list[str]:
        """The first camera is probably the wide; the others probably film one speaker each."""
        default = ALL_SPEAKERS if guess == 0 else None
        if guess > 0 and guess <= len(speakers):
            default = speakers[guess - 1].id
        default = default or ALL_SPEAKERS
        options = [(ALL_SPEAKERS, "Pe toți (wide)", 0.6 if default == ALL_SPEAKERS else 0.2)]
        options += [(s.id, s.name, 0.6 if default == s.id else 0.2) for s in speakers]
        answer = self._question(
            f"setup.shows.{source.id}", "setup", f"Pe cine arată camera {source.id}?", options
        )
        return [s.id for s in speakers] if answer == ALL_SPEAKERS else [answer]

    # --- reference, capabilities, limits ---

    def _reference_audio(
        self, sources: list[Source], speakers: list[Speaker], audio_mode: AudioMode
    ) -> str | None:
        with_audio = [
            source for source in sources if source.has_audio and source.excluded_reason is None
        ]
        wanted = self.episode.reference_audio or self.config.setup.reference_audio
        if wanted != "auto":
            if wanted == MIXDOWN or any(source.id == wanted for source in with_audio):
                origin = "episode.toml" if self.episode.reference_audio else "studio.toml"
                self.reference_choice = ReferenceChoice(reason=f"Aleasă în {origin}.")
                return wanted
            self._warn("REFERENCE_NOT_FOUND", f"Referința audio {wanted} nu există: aleg automat.")
        if not with_audio:
            self._warn("NO_AUDIO", "Nicio sursă nu are sunet: nu pot sincroniza nici transcrie.")
            return None
        if audio_mode == "HYBRID":
            # Microphones miss whoever has none, so a sound that hears the whole room goes first.
            room = [s for s in with_audio if not self._carries_microphones(s, speakers)]
            if room:
                recorders = [source for source in room if source.kind == "recorder"]
                if not recorders and len(room) > 1 and self.measure is not None:
                    return self._best_sounding(room, self.measure)
                return max(recorders or room, key=self._reference_rank).id
        mics = [source for source in with_audio if source.kind == "mic"]
        if len(mics) >= 2:
            return MIXDOWN
        if mics:
            return mics[0].id
        recorders = [source for source in with_audio if source.kind == "recorder"]
        pool = recorders or with_audio
        if not recorders and len(pool) > 1 and self.measure is not None:
            return self._best_sounding(pool, self.measure)
        return max(pool, key=self._reference_rank).id

    def _best_sounding(self, cameras: list[Source], measure: MeasureAudio) -> str:
        """The camera that sounds best; scores too close to call are a question."""
        longest = max(self._reference_rank(camera) for camera in cameras)
        scores: list[ReferenceScore] = []
        for camera in cameras:
            try:
                measured = measure(camera)
            except media.MediaToolError:
                raise
            except media.MediaError as exc:
                self._warn("REFERENCE_UNMEASURED", f"Nu pot asculta {camera.id}: {exc}")
                continue
            coverage = float(self._reference_rank(camera) / longest) if longest else 0.0
            scores.append(score_reference(camera.id, measured, coverage))
        if not scores:
            return max(cameras, key=self._reference_rank).id

        scores.sort(key=lambda item: item.score, reverse=True)
        best = scores[0]
        reason = f"Cel mai bun scor: {best.score:.2f}."
        if len(scores) > 1:
            second = scores[1]
            reason = (
                f"Cel mai bun scor: {best.score:.2f}, față de {second.score:.2f} ({second.source})."
            )
            if best.score - second.score <= self.config.setup.reference_close_margin:
                chosen = self._question(
                    "setup.reference_audio",
                    "setup",
                    "Sunetele camerelor sunt apropiate. Pe care îl folosesc ca referință?",
                    [(s.source, f"{s.source} (scor {s.score:.2f})", s.score) for s in scores],
                )
                reason = f"Scoruri apropiate ({best.score:.2f} și {second.score:.2f}): întrebare."
                self.reference_choice = ReferenceChoice(reason=reason, scores=scores)
                return chosen
        self.reference_choice = ReferenceChoice(reason=reason, scores=scores)
        return best.source

    def _carries_microphones(self, source: Source, speakers: list[Speaker]) -> bool:
        """A source that is itself a speaker's microphone, also when only one of its channels is."""
        used = {speaker.mic.partition("#")[0] for speaker in speakers if speaker.mic}
        return source.kind == "mic" or any(path in used for path in source.clips)

    def _reference_is_only_mics(
        self, reference: str | None, sources: list[Source], speakers: list[Speaker]
    ) -> bool:
        if reference == MIXDOWN:
            return True
        chosen = next((source for source in sources if source.id == reference), None)
        return chosen is not None and self._carries_microphones(chosen, speakers)

    def _reference_rank(self, source: Source) -> Fraction:
        """Total duration, with a penalty if its files make its timing uncertain."""
        total = self._total_duration(source)
        if self._has_real_gap(source):
            return total * GAPPED_REFERENCE_PENALTY
        return total * SPLIT_REFERENCE_PENALTY if len(source.clips) > 1 else total

    def _total_duration(self, source: Source) -> Fraction:
        return sum((parse_time(self.clips[path].duration) for path in source.clips), Fraction(0))

    def _has_real_gap(self, source: Source) -> bool:
        clips = [self.clips[path] for path in source.clips]
        return any(gap_between(earlier, later) > 0 for earlier, later in pairwise(clips))

    def _limit_warnings(
        self,
        usable: list[Source],
        names: list[str],
        audio_mode: AudioMode,
        video_mode: VideoMode | None,
        capabilities: Capabilities,
    ) -> None:
        if not usable:
            self._warn("NO_VIDEO", "N-am găsit nicio cameră utilizabilă: doar sunet.")
        if audio_mode == "MIX" and len(names) > self.config.diarize.max_reliable_speakers:
            self._warn(
                "TOO_MANY_SPEAKERS",
                f"{len(names)} vorbitori pe un singur sunet: încredere redusă. Recomand "
                "microfoane separate.",
            )
        fps_values = [Fraction(source.fps) for source in usable if source.fps]
        if fps_values and max(fps_values) - min(fps_values) > min(fps_values) * FPS_MISMATCH_RATIO:
            self._warn(
                "FPS_MISMATCH",
                f"Camere cu fps diferit ({float(min(fps_values)):g} și "
                f"{float(max(fps_values)):g}): Final Cut le va conforma.",
            )
        shown = {speaker for source in usable for speaker in source.shows}
        for name in names:
            if usable and name not in shown:
                self._warn("UNCOVERED_SPEAKER", f"Nicio cameră nu îl arată pe {name}.")
        if video_mode in ("WIDE_ONLY", "PARTIAL"):
            self._wide_crop_warnings(usable, names, capabilities)

    def _wide_crop_warnings(
        self, usable: list[Source], names: list[str], capabilities: Capabilities
    ) -> None:
        if not capabilities.vision:
            self._warn(
                "VISION_UNAVAILABLE",
                "Fără vision nu pot face unghiuri virtuale din wide (instalează extra vision).",
            )
        wides = [source for source in usable if set(names) <= set(source.shows)]
        for source in wides:
            long_side = max(source.width or 0, source.height or 0)
            if long_side < FOUR_K_LONG_SIDE:
                self._warn(
                    "LOW_RES_WIDE_CROP",
                    f"{source.id} are {source.width}×{source.height}: crop virtual limitat la "
                    f"{self.config.vision.max_upscale}×. Recomand 4K.",
                )

    def _question(
        self,
        request_id: str,
        kind: ApprovalKind,
        question: str,
        options: list[tuple[str, str, float]],
    ) -> str:
        return self.ask(
            ApprovalRequest(
                id=request_id,
                kind=kind,
                question=question,
                options=[
                    ApprovalOption(value=value, label=label, confidence=confidence)
                    for value, label, confidence in options
                ],
            )
        )


class SetupStep(Step):
    def __init__(self) -> None:
        self.name = "setup"
        self.agent: AgentId = "reception"
        self.requires: list[str] = []
        self.produces = ["inventory.json", "setup.json"]
        self.reads_source = True

    def run(self, ctx: JobContext) -> None:
        inventory = build_inventory(ctx.source, ctx.emit, self.agent)
        write_model(ctx.work_dir / "inventory.json", inventory)
        setup = detect_setup(
            inventory,
            ctx.episode,
            ctx.config,
            lambda request: ctx.ask(self.agent, request),
            vision_available=vision_backend_installed(),
            measure=lambda source: self._measure(ctx, inventory, source),
        )
        for warning in setup.warnings:
            ctx.emit(self.agent, "warning", warning.message)
        ctx.emit(self.agent, "log", f"Setup: {_describe(setup)}")
        if setup.reference_audio and setup.reference_choice:
            ctx.emit(self.agent, "log", f"Sunet de referință: {setup.reference_audio}")
        write_model(ctx.work_dir / "setup.json", setup)

    def _measure(self, ctx: JobContext, inventory: Inventory, source: Source) -> AudioMeasure:
        ctx.emit(self.agent, "log", f"Ascult sunetul: {source.id}")
        with_audio = {clip.path for clip in inventory.clips if clip.has_audio}
        parts = [
            media.decode_audio(ctx.source / path, MEASURE_RATE)
            for path in source.clips
            if path in with_audio
        ]
        return measure_audio(np.concatenate(parts))


def build_inventory(source: Path, emit: Callable[..., object], agent: AgentId) -> Inventory:
    """Probe every media file in the episode folder. A broken file is noted, not fatal.

    A broken ffprobe is: it would make every file look unreadable, so MediaToolError goes through
    and stops the job with the real cause.
    """
    paths = sorted(path for path in source.rglob("*") if _is_media_file(path, source))
    clips = []
    unreadable = {}
    for index, path in enumerate(paths):
        emit(agent, "progress", f"Citesc {path.name}", progress=index / len(paths))
        relative = path.relative_to(source).as_posix()
        try:
            clip = media.probe(path, source)
        except media.MediaToolError:
            raise
        except media.MediaError as exc:
            unreadable[relative] = str(exc)
            continue
        if clip is not None:
            clips.append(clip)
    return Inventory(clips=clips, unreadable=unreadable)


def _unreadable_warnings(inventory: Inventory) -> list[SetupWarning]:
    return [
        _warning("UNREADABLE_FILE", f"Nu pot citi {path}: {error}")
        for path, error in inventory.unreadable.items()
    ]


def gap_between(earlier: ClipInfo, later: ClipInfo) -> Fraction:
    """The real hole between two consecutive files, from creation_time; 0 if they follow directly.

    creation_time has a resolution of one second, so a non-zero result is only approximate.
    """
    if _relation(earlier, later) != "gap":
        return Fraction(0)
    return Fraction(round(_gap_seconds(earlier, later)))


def vision_backend_installed() -> bool:
    return any(importlib.util.find_spec(name) for name in ("mediapipe", "Vision"))


def _is_media_file(path: Path, root: Path) -> bool:
    """Hidden files (including macOS's "._*") and camera sidecars like .LRV or .THM don't count."""
    if not path.is_file() or path.suffix.lower() not in MEDIA_SUFFIXES:
        return False
    return not is_hidden(path, root)


def _name_parts(path: str) -> tuple[str, int]:
    """A file's recording prefix and its position in the recording."""
    stem = PurePosixPath(path).stem
    gopro = GOPRO_NAME.match(stem)
    if gopro:
        return f"{gopro.group(1)}:{gopro.group(3)}".upper(), int(gopro.group(2))
    dji = DJI_NAME.match(stem)
    if dji:
        return f"{dji.group(1)}:{dji.group(3)}".upper(), int(dji.group(2))
    numbered = NUMBERED_NAME.match(stem)
    if numbered:
        return numbered.group(1), int(numbered.group(2))
    return stem, 0


def _group_to_continue(
    groups: list[list[ClipInfo]], clip: ClipInfo, ask: Ask
) -> list[ClipInfo] | None:
    """The group this clip continues; a sure match wins before anything is asked."""
    for group in groups:
        if _relation(group[-1], clip) == "continues":
            return group
    for group in groups:
        relation = _relation(group[-1], clip)
        if relation in ("gap", "unknown") and _ask_same_source(group[-1], clip, relation, ask):
            return group
    return None


def _relation(earlier: ClipInfo, later: ClipInfo) -> str:
    """How two files of a likely-same camera relate in time, from their creation_time."""
    start, end = _timestamp(earlier.creation_time), _timestamp(later.creation_time)
    if start is None or end is None:
        return "unknown"
    delta = end - start
    tolerance = CREATION_TIME_TOLERANCE_SECONDS
    # Some cameras stamp the start of a file, others its end.
    if abs(delta - float(parse_time(earlier.duration))) <= tolerance:
        return "continues"
    if abs(delta - float(parse_time(later.duration))) <= tolerance:
        return "continues"
    return "overlaps" if delta < float(parse_time(earlier.duration)) else "gap"


def _ask_same_source(earlier: ClipInfo, later: ClipInfo, relation: str, ask: Ask) -> bool:
    first_name = PurePosixPath(earlier.path).stem
    second_name = PurePosixPath(later.path).stem
    same_confidence = _same_source_confidence(earlier, later, relation)
    answer = ask(
        ApprovalRequest(
            id=f"setup.group.{first_name}.{second_name}",
            kind="setup",
            question=f"{first_name} și {second_name}: aceeași cameră (fișier împărțit)?",
            options=[
                ApprovalOption(value="same", label="Da, aceeași", confidence=same_confidence),
                ApprovalOption(
                    value="different", label="Nu, surse diferite", confidence=1 - same_confidence
                ),
            ],
        )
    )
    return answer == "same"


def _same_source_confidence(earlier: ClipInfo, later: ClipInfo, relation: str) -> float:
    if relation == "gap":
        gap = _gap_seconds(earlier, later)
        return 0.7 if gap <= LIKELY_SAME_RECORDING_GAP_SECONDS else 0.3
    # Without dates, only the file name can tell: real camera counters have several digits.
    digits = NUMBERED_NAME.match(PurePosixPath(later.path).stem)
    has_counter = bool(digits) and len(digits.group(2)) >= CAMERA_COUNTER_MIN_DIGITS
    return 0.6 if has_counter else 0.3


def _gap_seconds(earlier: ClipInfo, later: ClipInfo) -> float:
    start, end = _timestamp(earlier.creation_time), _timestamp(later.creation_time)
    if start is None or end is None:
        return float("inf")
    return end - start - float(parse_time(earlier.duration))


def _timestamp(text: str | None) -> float | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def _channel_tracks(clip: ClipInfo) -> list[str]:
    return [f"{clip.path}#{channel}" for channel in range(1, clip.channels + 1)]


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", text).strip("_") or "source"


def _unique_id(base: str, used: set[str]) -> str:
    if base not in used:
        return base
    suffix = 2
    while f"{base}_{suffix}" in used:
        suffix += 1
    return f"{base}_{suffix}"


def _warning(code: str, message: str) -> SetupWarning:
    return SetupWarning(code=code, message=message)


def _describe(setup: Setup) -> str:
    cameras = sum(1 for source in setup.sources if source.kind == "camera")
    audio_mode = setup.audio_mode or "nedetectat"
    video_mode = setup.video_mode or "nedetectat"
    return f"{cameras} camere, {len(setup.speakers)} vorbitori, {audio_mode} × {video_mode}"
