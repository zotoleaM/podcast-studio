"""`studio subtitle-preview`: a few seconds of a real episode with a preset burned in.

A tool for choosing and tuning a preset (docs/SUBTITLES.md, "Preview"), not a pipeline step:
no cache, and nothing another step reads. One camera clip covers the whole interval, cropped in
the middle to the format; that is enough to judge the style and the timing, not the edit.
Only media.py runs FFmpeg; the choices here are pure functions.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from studio import media
from studio.config import EpisodeConfig, StudioConfig
from studio.fsutil import atomic_write_text
from studio.models import (
    CaptionCard,
    CaptionsFile,
    ClipInfo,
    CutsFile,
    Inventory,
    JobInfo,
    Setup,
    SetupRefined,
    Sync,
)
from studio.pipeline.ass import build_ass
from studio.pipeline.captions import Word, group_cards
from studio.pipeline.edit_rules import AngleRole
from studio.pipeline.editor import camera_role
from studio.pipeline.setup import usable_cameras
from studio.presets import SubtitlePreset, font_files
from studio.timeutil import parse_time

FORMATS: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "4:5": (1080, 1350),
    "1:1": (1080, 1080),
}
DEFAULT_FORMAT = "9:16"
DEFAULT_SECONDS = Fraction(20)
PREVIEWS_DIR = Path("previews") / "subtitles"

ModelT = TypeVar("ModelT", bound=BaseModel)


class PreviewError(Exception):
    """Something the command can't work around: the message (in Romanian) says what to do."""


@dataclass(frozen=True)
class Shot:
    """The clip shown, and where in its own time the preview starts."""

    source: str
    clip: Path
    clip_start: Fraction


@dataclass
class Preview:
    path: Path
    subtitles: Path
    start: Fraction
    end: Fraction
    shot: Shot | None
    warnings: list[str] = field(default_factory=list)


def preview_interval(
    start: Fraction | None,
    seconds: Fraction,
    cards: Sequence[CaptionCard],
    audio_duration: Fraction,
) -> tuple[Fraction, Fraction]:
    """From `start` (default: the first card) for `seconds`, cut at the end of audio.wav."""
    if seconds <= 0:
        raise PreviewError(f"--seconds trebuie să fie pozitiv, nu {float(seconds):g}.")
    begin = start if start is not None else (cards[0].start if cards else Fraction(0))
    if begin < 0 or begin >= audio_duration:
        raise PreviewError(
            f"--start {float(begin):g} e în afara audio.wav (0–{float(audio_duration):g} s)."
        )
    return begin, min(begin + seconds, audio_duration)


def camera_order(
    setup: Setup,
    sync: Sync,
    episode: EpisodeConfig,
    cuts: CutsFile | None,
    start: Fraction,
    end: Fraction,
) -> list[str]:
    """The angle with the most time in cuts.json over the interval, then the wides, then the rest."""
    cameras = usable_cameras(setup, sync)
    ids = [camera.id for camera in cameras]
    screen_time: dict[str, Fraction] = {}
    for cut in cuts.cuts if cuts else []:
        overlap = min(cut.end, end) - max(cut.start, start)
        if cut.angle in ids and overlap > 0:
            screen_time[cut.angle] = screen_time.get(cut.angle, Fraction(0)) + overlap
    by_time = sorted(screen_time, key=lambda angle: (-screen_time[angle], ids.index(angle)))
    speakers = [speaker.id for speaker in setup.speakers]
    wides = [
        camera.id
        for camera in cameras
        if camera_role(camera, speakers, _role(episode, camera.id)) == "wide"
    ]
    return list(dict.fromkeys([*by_time, *wides, *ids]))


def choose_shot(
    order: Sequence[str],
    setup: Setup,
    sync: Sync,
    clips: dict[str, ClipInfo],
    source_dir: Path,
    work_dir: Path,
    start: Fraction,
    end: Fraction,
) -> tuple[Shot | None, list[str]]:
    """The first clip, in camera order, that covers the whole interval and is on this computer."""
    warnings: list[str] = []
    sources = {source.id: source for source in setup.sources}
    for source_id in order:
        source = sources[source_id]
        for clip in source.clips:
            key = f"{source.id}/{clip}"
            if key in sync.excluded or key not in sync.offsets or clip not in clips:
                continue
            offset = parse_time(sync.offsets[key])
            if not (offset <= start and end <= offset + parse_time(clips[clip].duration)):
                continue
            path = work_dir / sync.cfr_copies[key] if key in sync.cfr_copies else source_dir / clip
            if not path.is_file():
                warnings.append(f"Clipul {clip} ({source.id}) nu e pe acest calculator.")
                continue
            return Shot(source.id, path, start - offset), warnings
    warnings.append(
        "Nicio cameră nu acoperă tot intervalul: fundal negru, doar sunet și subtitrări."
    )
    return None, warnings


def cards_for(
    captions: CaptionsFile, preset: SubtitlePreset, pause_split: Fraction
) -> tuple[list[CaptionCard], list[str]]:
    """The cards of captions.json, or its words grouped again for another preset (in memory)."""
    if captions.preset == preset.name:
        return list(captions.cards), []
    words = [
        Word(word.text, word.start, word.end, card.speaker)
        for card in captions.cards
        for word in card.words
    ]
    cards, too_long = group_cards(words, preset, pause_split)
    warnings = [f"Cuvânt prea lung pentru o linie la {preset.name}: {word}" for word in too_long]
    return cards, warnings


def output_name(preset: str, aspect: str, start: Fraction) -> str:
    """bold-pop_9x16_754.5s.mp4"""
    seconds = f"{float(start):.3f}".rstrip("0").rstrip(".")
    return f"{preset}_{aspect.replace(':', 'x')}_{seconds}s.mp4"


def missing_font_warnings(preset: SubtitlePreset, fonts_dir: Path) -> list[str]:
    if font_files(preset.font, fonts_dir):
        return []
    return [
        (
            f"FONT_MISSING: fontul {preset.font} lipsește din assets/fonts; "
            "libass va folosi un font de sistem."
        )
    ]


def substitution_warnings(choices: Sequence[media.FontChoice]) -> list[str]:
    return [
        f"libass a folosit {Path(choice.chosen).name} pentru {choice.family}, "
        "nu un font din assets/fonts."
        for choice in choices
        if not choice.from_fontsdir
    ]


def make_preview(
    work_dir: Path,
    fonts_dir: Path,
    config: StudioConfig,
    episode: EpisodeConfig,
    preset: SubtitlePreset,
    *,
    start: Fraction | None = None,
    seconds: Fraction = DEFAULT_SECONDS,
    aspect: str = DEFAULT_FORMAT,
) -> Preview:
    if aspect not in FORMATS:
        raise PreviewError(f"Format necunoscut: {aspect}. Formate: {', '.join(FORMATS)}")
    width, height = FORMATS[aspect]
    captions = _read(work_dir, "captions.json", CaptionsFile)
    if captions is None:
        raise PreviewError(
            f"Lipsește captions.json: rulează întâi `studio step captions --job {work_dir.name}`."
        )
    audio = work_dir / "audio.wav"
    if not audio.is_file():
        raise PreviewError("Lipsește audio.wav: rulează întâi `studio step ingest`.")
    media.require_libass()

    cards, warnings = cards_for(captions, preset, Fraction(str(config.subtitles.pause_split)))
    begin, end = preview_interval(start, seconds, cards, media.wav_duration(audio))
    warnings += missing_font_warnings(preset, fonts_dir)

    shot = None
    setup = _setup(work_dir)
    sync = _read(work_dir, "sync.json", Sync)
    inventory = _read(work_dir, "inventory.json", Inventory)
    job = _read(work_dir, "job.json", JobInfo)
    if setup is None or sync is None or inventory is None or job is None:
        warnings.append("Lipsesc setup.json/sync.json/inventory.json: fundal negru.")
    else:
        order = camera_order(
            setup, sync, episode, _read(work_dir, "cuts.json", CutsFile), begin, end
        )
        clips = {clip.path: clip for clip in inventory.clips}
        shot, found = choose_shot(order, setup, sync, clips, job.source, work_dir, begin, end)
        warnings += found

    destination = work_dir / PREVIEWS_DIR / output_name(preset.name, aspect, begin)
    subtitles = destination.with_suffix(".ass")
    atomic_write_text(subtitles, build_ass(cards, begin, end, preset, width, height))
    choices = media.render_subtitle_preview(
        video=shot.clip if shot else None,
        video_start=shot.clip_start if shot else Fraction(0),
        audio=audio,
        audio_start=begin,
        duration=end - begin,
        subtitles=subtitles,
        fonts_dir=fonts_dir,
        width=width,
        height=height,
        destination=destination,
    )
    warnings += substitution_warnings(choices)
    return Preview(destination, subtitles, begin, end, shot, warnings)


def _role(episode: EpisodeConfig, source_id: str) -> AngleRole | None:
    override = episode.sources.get(source_id)
    return override.role if override else None


def _setup(work_dir: Path) -> Setup | None:
    setup = _read(work_dir, "setup.json", Setup)
    refined = _read(work_dir, "setup_refined.json", SetupRefined)
    return refined.apply_to(setup) if setup and refined else setup


def _read(work_dir: Path, name: str, model: type[ModelT]) -> ModelT | None:
    path = work_dir / name
    if not path.is_file():
        return None
    return model.model_validate_json(path.read_text(encoding="utf-8"))
