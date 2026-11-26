"""Configuration: config/studio.toml + episodes/<ep>.toml + work/<job>/answers.json.

Everything is optional. The defaults here are the values in config/studio.example.toml (a test
keeps the two identical). Unknown keys are errors, so a typo doesn't silently change nothing.
"""

import os
import tomllib
from pathlib import Path
from typing import Literal, TypeVar

from pydantic import BaseModel, Field, ValidationError

from studio.models import AnswersFile, StrictModel

ModelT = TypeVar("ModelT", bound=BaseModel)

ROOT_MARKER = Path("config") / "studio.example.toml"
EPISODES_DIR = "episodes"
EPISODE_FILE = "episode.toml"


class ConfigError(Exception):
    """A configuration file exists but can't be used."""


class PathsConfig(StrictModel):
    samples_dir: str = "samples"
    work_dir: str = "work"
    media_root_map: dict[str, str] = Field(default_factory=dict)
    # Where downloaded models go (Whisper, alignment, pyannote); None = each library's cache.
    models_dir: str | None = None


class SetupConfig(StrictModel):
    reference_audio: str = "auto"
    reference_close_margin: float = 0.05
    sync_methods: list[Literal["timecode", "audio", "manual"]] = Field(
        default_factory=lambda: ["timecode", "audio", "manual"]
    )
    sync_sample_rate: int = 8000
    max_offset_seconds: float = 300
    max_drift_frames: float = 1
    transcode_vfr: bool = True
    ask_when_ambiguous: bool = True


class MicsConfig(StrictModel):
    activity_db: float = 10
    bleed_margin_db: float = 6
    own_voice_margin_db: float = 15
    window_ms: int = 50
    hold_ms: int = 300
    min_turn_ms: int = 250


class TranscribeConfig(StrictModel):
    language: str = "ro"
    model: str = "large-v3"
    device: str = "cpu"
    compute_type: str = "int8"
    batch_size: int = 8
    threads: int = 0  # 0 = every CPU core


class DiarizeConfig(StrictModel):
    device: str = "cpu"
    min_speakers: int = 1
    max_speakers: int = 4
    max_reliable_speakers: int = 4


class VisionConfig(StrictModel):
    enabled: bool = True
    backend: Literal["auto", "apple", "mediapipe"] = "auto"
    sample_fps: float = 8
    mapping_min_margin: float = 0.25
    relabel_threshold: float = 0.6
    max_upscale: float = 1.2
    virtual_framing: Literal["close", "medium", "wide"] = "medium"
    dead_zone: float = 0.06
    max_pan_speed: float = 0.25


class EditConfig(StrictModel):
    silence_to_wide: float = 1.5
    overlap_to_wide: float = 0.8
    confidence_min: float = 0.5
    min_turn: float = 1.0
    min_shot: float = 2.0
    max_closeup: float = 25.0
    wide_insert: float = 3.0
    lead_in: float = 0.15


class PunchinConfig(StrictModel):
    enabled: bool = True
    max_scale: float = 1.5
    energy_db: float = 8
    min_gap: float = 30.0
    min_duration: float = 2.0
    max_duration: float = 5.0
    style: Literal["cut", "zoom"] = "cut"


class SplitConfig(StrictModel):
    enabled: bool = True
    min_overlap: float = 1.2
    max_ratio: float = 0.3


class JumpcutConfig(StrictModel):
    max_pause: float = 0.6
    padding: float = 0.12
    remove_fillers: bool = False


class FormatsConfig(StrictModel):
    shorts: list[Literal["9:16", "4:5", "1:1"]] = Field(default_factory=lambda: ["9:16"])


class ShortsConfig(StrictModel):
    min_count: int = 3
    max_count: int = 8
    min_seconds: float = 20
    max_seconds: float = 60
    # A silence this long ends a sentence for the clipper, even without a full stop (an English
    # transcript may come with little punctuation).
    sentence_pause: float = 0.8
    require_approval: bool = True


class SubtitlesConfig(StrictModel):
    default_preset: str = "bold-pop"
    llm_proofread: bool = False
    pause_split: float = 0.3
    # For Romanian and for any language without a list of its own in fillers_by_language.
    fillers: list[str] = Field(default_factory=lambda: ["ăă", "ăăm", "îî", "mm", "hmm"])
    fillers_by_language: dict[str, list[str]] = Field(
        default_factory=lambda: {"en": ["uh", "um", "uhm", "er", "erm", "hmm", "mm"]}
    )
    fcp_mode: Literal["titles", "captions"] = "titles"
    fcp_title_name: str = "Studio Caption"


class ExtrasConfig(StrictModel):
    marker_words: list[str] = Field(default_factory=lambda: ["deci", "practic", "gen"])
    long_pause: float = 2.0
    loudness_lufs: float = -14
    youtube_title_options: int = 10
    thumbnail_candidates: int = 6


class EvalConfig(StrictModel):
    tolerance: float = 0.5
    min_episodes_for_tune: int = 3


class LlmConfig(StrictModel):
    model: str = "claude-sonnet-5-5"
    # Thinking counts against it too: too low and the JSON gets cut off.
    max_tokens: int = Field(default=16000, gt=0)
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None  # None = the model's
    # Ignored: current models reject sampling parameters (a 400). Kept so old configs still load.
    temperature: float | None = None


class ServerConfig(StrictModel):
    host: str = "127.0.0.1"
    port: int = 8000


class StudioConfig(StrictModel):
    paths: PathsConfig = Field(default_factory=PathsConfig)
    setup: SetupConfig = Field(default_factory=SetupConfig)
    mics: MicsConfig = Field(default_factory=MicsConfig)
    transcribe: TranscribeConfig = Field(default_factory=TranscribeConfig)
    diarize: DiarizeConfig = Field(default_factory=DiarizeConfig)
    vision: VisionConfig = Field(default_factory=VisionConfig)
    edit: EditConfig = Field(default_factory=EditConfig)
    punchin: PunchinConfig = Field(default_factory=PunchinConfig)
    split: SplitConfig = Field(default_factory=SplitConfig)
    jumpcut: JumpcutConfig = Field(default_factory=JumpcutConfig)
    formats: FormatsConfig = Field(default_factory=FormatsConfig)
    shorts: ShortsConfig = Field(default_factory=ShortsConfig)
    subtitles: SubtitlesConfig = Field(default_factory=SubtitlesConfig)
    extras: ExtrasConfig = Field(default_factory=ExtrasConfig)
    eval: EvalConfig = Field(default_factory=EvalConfig)
    llm: LlmConfig = Field(default_factory=LlmConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)


class EpisodeSpeaker(StrictModel):
    id: str
    name: str | None = None
    mic: str | None = None
    camera: str | None = None


class EpisodeSource(StrictModel):
    files: list[str] = Field(default_factory=list)
    role: Literal["wide", "single", "two-shot"] | None = None
    offset_seconds: float | None = None
    crop_x: float | None = None


class EpisodeConfig(StrictModel):
    title: str | None = None
    language: str | None = None  # what is spoken ("en", "ro"...); None = transcribe.language
    subtitle_preset: str | None = None
    reference_audio: str | None = None
    glossary: list[str] = Field(default_factory=list)
    speakers: list[EpisodeSpeaker] = Field(default_factory=list)
    sources: dict[str, EpisodeSource] = Field(default_factory=dict)


def spoken_language(config: "StudioConfig", episode: EpisodeConfig) -> str:
    """The episode's own language wins over the default: one episode may be in English."""
    return episode.language or config.transcribe.language


def episode_fillers(config: "StudioConfig", episode: EpisodeConfig) -> list[str]:
    """The fillers of the language spoken in the episode: „ăă” in Romanian, "um" in English."""
    subtitles = config.subtitles
    return subtitles.fillers_by_language.get(spoken_language(config, episode), subtitles.fillers)


def find_root() -> Path:
    """The repo root: $STUDIO_ROOT, or the nearest folder above this file with config/."""
    override = os.environ.get("STUDIO_ROOT")
    if override:
        return Path(override).resolve()
    for parent in Path(__file__).resolve().parents:
        if (parent / ROOT_MARKER).is_file():
            return parent
    return Path.cwd()


def load_config(root: Path) -> StudioConfig:
    return _load_toml(root / "config" / "studio.toml", StudioConfig)


def episode_file(source: Path, root: Path | None = None) -> Path:
    """The file with an episode's settings: episodes/<folder>.toml, or else the folder's own.

    The original footage stays untouched, so the settings can live in the repo. One file wins as a
    whole: nothing is mixed from the other.
    """
    if root is not None:
        in_repo = root / EPISODES_DIR / f"{source.name}.toml"
        if in_repo.exists():
            return in_repo
    return source / EPISODE_FILE


def load_episode(source: Path, root: Path | None = None) -> EpisodeConfig:
    return _load_toml(episode_file(source, root), EpisodeConfig)


def load_answers(work_dir: Path) -> dict[str, str]:
    path = work_dir / "answers.json"
    if not path.exists():
        return {}
    return AnswersFile.model_validate_json(path.read_text(encoding="utf-8")).root


def job_dir(config: StudioConfig, root: Path, job_id: str) -> Path:
    """work/<job_id>/; a relative `work_dir` is relative to the repo, not the current folder."""
    return root / config.paths.work_dir / job_id


def _load_toml(path: Path, model: type[ModelT]) -> ModelT:
    if not path.exists():
        return model()
    try:
        with path.open("rb") as file:
            return model.model_validate(tomllib.load(file))
    except (tomllib.TOMLDecodeError, ValidationError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc
