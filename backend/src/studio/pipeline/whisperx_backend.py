"""The WhisperX adapters (extra `ml`), written against whisperx 3.8.6 and pyannote.audio 4.0.

Nothing here imports whisperx unless it is installed and used: `missing_reason()` says why it
can't be. Models download on first use, into `paths.models_dir` when it is set, so a laptop with
little space can keep them on an external disk.

- Transcription: faster-whisper (`transcribe.model`, int8 on CPU), with whisperx's own pyannote
  VAD, whose weights ship inside the package, so no token is needed.
- Word times: the wav2vec2 alignment model whisperx picks for the language
  (`gigant/romanian-wav2vec2` for Romanian).
- Diarization: `pyannote/speaker-diarization-community-1`, a gated model, so it needs `HF_TOKEN`.

The results are returned as plain data (floats, strings): converting them to the rational times
of transcript.json and speakers.json is the pipeline's job, and is tested without the models.
"""

import gc
import importlib.metadata
import importlib.util
import math
import os
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from studio.config import StudioConfig, find_root

Progress = Callable[[float], None]  # 0..1
WHISPERX_PACKAGE = "whisperx"
# How the progress bar splits between the two passes of a transcription.
TRANSCRIPTION_SHARE = 0.7
PERCENT = 100


class ModelsDirMissing(RuntimeError):
    """paths.models_dir points to a disk that isn't connected: a stop, not a fallback."""


def missing_reason() -> str | None:
    """Why WhisperX can't run here, or None if it can."""
    if importlib.util.find_spec(WHISPERX_PACKAGE) is None:
        return "lipsește extra-ul ml (uv sync --extra ml)"
    return None


def backend_version() -> str:
    try:
        return f"whisperx {importlib.metadata.version(WHISPERX_PACKAGE)}"
    except importlib.metadata.PackageNotFoundError:
        return "whisperx ?"


def models_dir(config: StudioConfig) -> Path | None:
    """The folder for downloaded models, created if its parent exists; None = library defaults.

    Its parent must exist: creating the whole path would put gigabytes on the laptop when the
    external disk isn't mounted.
    """
    if config.paths.models_dir is None:
        return None
    folder = Path(config.paths.models_dir).expanduser()
    if not folder.is_absolute():
        folder = find_root() / folder
    if not folder.parent.is_dir():
        raise ModelsDirMissing(
            f"Folderul pentru modele {folder} nu e accesibil (discul e conectat?). "
            "Schimbă paths.models_dir în config/studio.toml."
        )
    folder.mkdir(exist_ok=True)
    # Whatever a library downloads on its own (pyannote's sub-models, torch hub) goes there too.
    os.environ.setdefault("HF_HOME", str(folder / "huggingface"))
    os.environ.setdefault("TORCH_HOME", str(folder / "torch"))
    return folder


def _subfolder(folder: Path | None, name: str) -> str | None:
    return str(folder / name) if folder is not None else None


class WhisperXTranscriber:
    """Transcription + word alignment, as whisperx returns them (floats, in seconds)."""

    def __init__(self, config: StudioConfig) -> None:
        self.config = config.transcribe
        self.models = models_dir(config)
        self.name = f"{backend_version()} {self.config.model} {self.config.compute_type}"

    def __call__(
        self, audio: Path, *, language: str, initial_prompt: str | None, progress: Progress
    ) -> dict[str, Any]:
        import whisperx

        settings = self.config
        threads = settings.threads or os.cpu_count() or 4
        samples = whisperx.load_audio(str(audio))
        model = whisperx.load_model(
            settings.model,
            settings.device,
            compute_type=settings.compute_type,
            language=language,
            asr_options={"initial_prompt": initial_prompt} if initial_prompt else None,
            download_root=_subfolder(self.models, "whisper"),
            threads=threads,
        )
        result = model.transcribe(
            samples,
            batch_size=settings.batch_size,
            language=language,
            progress_callback=lambda pct: progress(TRANSCRIPTION_SHARE * pct / PERCENT),
        )
        del model  # the alignment model needs the memory
        gc.collect()

        align_model, metadata = whisperx.load_align_model(
            language, settings.device, model_dir=_subfolder(self.models, "align")
        )
        aligned = whisperx.align(
            result["segments"],
            align_model,
            metadata,
            samples,
            settings.device,
            return_char_alignments=False,
            progress_callback=lambda pct: progress(
                TRANSCRIPTION_SHARE + (1 - TRANSCRIPTION_SHARE) * pct / PERCENT
            ),
        )
        return {
            "language": result.get("language") or language,
            "segments": [_plain_segment(segment) for segment in aligned["segments"]],
        }


class WhisperXDiarizer:
    """pyannote through whisperx: (label, start, end) in seconds, in the order pyannote gives."""

    def __init__(self, config: StudioConfig, token: str) -> None:
        self.device = config.diarize.device
        self.token = token
        self.models = models_dir(config)

    def __call__(
        self, audio: Path, *, min_speakers: int, max_speakers: int
    ) -> list[tuple[str, float, float]]:
        import whisperx
        from whisperx.diarize import DiarizationPipeline

        pipeline = DiarizationPipeline(
            token=self.token, device=self.device, cache_dir=_subfolder(self.models, "pyannote")
        )
        frame = pipeline(
            whisperx.load_audio(str(audio)), min_speakers=min_speakers, max_speakers=max_speakers
        )
        return turns_from_columns(frame["speaker"], frame["start"], frame["end"])


def turns_from_columns(
    labels: Iterable[Any], starts: Iterable[Any], ends: Iterable[Any]
) -> list[tuple[str, float, float]]:
    """The columns of whisperx's diarization table as plain tuples."""
    return [
        (str(label), float(start), float(end))
        for label, start, end in zip(labels, starts, ends, strict=True)
    ]


def _plain_segment(segment: dict[str, Any]) -> dict[str, Any]:
    """Only the fields transcript.json uses, as JSON types (whisperx may hand back numpy floats)."""
    plain: dict[str, Any] = {
        "start": _number(segment.get("start")),
        "end": _number(segment.get("end")),
        "text": str(segment.get("text", "")),
        "words": [],
    }
    for word in segment.get("words", []):
        plain["words"].append(
            {
                "word": str(word.get("word", "")),
                "start": _number(word.get("start")),
                "end": _number(word.get("end")),
                "score": _number(word.get("score")),
            }
        )
    return plain


def _number(value: Any) -> float | None:
    if value is None:
        return None
    number = float(value)
    return None if math.isnan(number) else number  # NaN = no value
