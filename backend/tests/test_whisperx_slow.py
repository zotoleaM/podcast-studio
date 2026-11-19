"""The real WhisperX on a fragment of a real episode (`pytest -m slow`).

Needs the `ml` extra and the episode on disk; skipped otherwise. Uses config/studio.toml, so the
models load from `paths.models_dir`, where the first run downloads them (about 4 GB).
"""

import subprocess
from pathlib import Path

import pytest

from studio.config import find_root, load_config
from studio.pipeline import whisperx_backend
from studio.pipeline.transcribe import transcript_from_whisperx

pytestmark = pytest.mark.slow

EPISODE = "ep03"
# 10 s into ep03 the host starts the introduction: one voice, clear speech.
FRAGMENT_START = "10"
FRAGMENT_SECONDS = "30"


@pytest.fixture(scope="module")
def fragment(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if whisperx_backend.missing_reason() is not None:
        pytest.skip("WhisperX isn't installed (uv sync --extra ml)")
    root = find_root()
    config = load_config(root)
    episode = root / config.paths.samples_dir / EPISODE
    videos = sorted(episode.glob("*.MP4")) if episode.is_dir() else []
    if not videos:
        pytest.skip(f"{episode} isn't on this machine")
    out = tmp_path_factory.mktemp("whisperx") / "fragment.wav"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-ss", FRAGMENT_START, "-t", FRAGMENT_SECONDS,
            "-i", str(videos[0]), "-vn", "-ac", "1", "-ar", "16000", str(out),
        ],
        check=True,
    )  # fmt: skip
    return out


def test_transcribes_romanian_with_word_times(fragment: Path) -> None:
    config = load_config(find_root())
    transcriber = whisperx_backend.WhisperXTranscriber(config)
    raw = transcriber(fragment, language="ro", initial_prompt=None, progress=lambda _: None)
    transcript, interpolated = transcript_from_whisperx(raw, language="ro", model=transcriber.name)

    words = [word for segment in transcript.segments for word in segment.words]
    assert len(words) >= 30, "half a minute of speech has more words than this"
    assert interpolated <= len(words) * 0.05
    text = " ".join(word.text for word in words).lower()
    assert any(letter in text for letter in "ăâîșț"), "Romanian text keeps its diacritics"
    starts = [word.start for word in words]
    assert starts == sorted(starts)
    assert all(0 <= word.start <= word.end <= int(FRAGMENT_SECONDS) + 1 for word in words)
