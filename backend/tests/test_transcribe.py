"""The transcriber without a model: WhisperX's output → transcript.json, the cache, the limits."""

from collections.abc import Mapping
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from studio import media
from studio.approvals import Approvals
from studio.config import EpisodeConfig, StudioConfig
from studio.events import EventBus, read_events
from studio.fsutil import write_model
from studio.models import Setup, Source, Transcript
from studio.orchestrator import run_single_step
from studio.pipeline import whisperx_backend
from studio.pipeline.base import JobContext
from studio.pipeline.transcribe import (
    TranscribeStep,
    load_transcriber,
    place_words,
    transcript_from_whisperx,
)

F = Fraction


def word(text: str, start: float | None = None, end: float | None = None, score: float = 0.9):
    found: dict[str, Any] = {"word": text}
    if start is not None:
        found.update(start=start, end=end, score=score)
    return found


def segment(text: str, start: float, end: float, words: list[dict[str, Any]]) -> dict[str, Any]:
    return {"text": text, "start": start, "end": end, "words": words}


# --- WhisperX's output → transcript.json ---


def test_aligned_words_keep_their_times_to_the_millisecond() -> None:
    words, interpolated = place_words(
        [word("Bună", 1.2004, 1.5), word("ziua", 1.6, 2.0)], F(1), F(2)
    )
    assert interpolated == 0
    assert [(w.text, w.start, w.end) for w in words] == [
        ("Bună", F(6, 5), F(3, 2)),
        ("ziua", F(8, 5), F(2)),
    ]
    assert all(w.score == 0.9 for w in words)


def test_a_word_without_a_time_shares_the_gap_between_its_neighbours() -> None:
    words, interpolated = place_words(
        [word("am", 1.0, 1.2), word("2026"), word("de", 1.8, 2.0)], F(1), F(2)
    )
    assert interpolated == 1
    assert (words[1].start, words[1].end, words[1].score) == (F(6, 5), F(9, 5), None)


def test_untimed_words_at_the_edges_use_the_segment_bounds() -> None:
    words, interpolated = place_words([word("5"), word("la", 1.5, 2.0), word("sută")], F(1), F(3))
    assert interpolated == 2
    assert (words[0].start, words[0].end) == (F(1), F(3, 2))
    assert (words[2].start, words[2].end) == (F(2), F(3))


def test_a_run_of_untimed_words_is_spread_evenly() -> None:
    words, _ = place_words([word("a"), word("b"), word("c"), word("d")], F(0), F(2))
    assert [(w.start, w.end) for w in words] == [
        (F(0), F(1, 2)),
        (F(1, 2), F(1)),
        (F(1), F(3, 2)),
        (F(3, 2), F(2)),
    ]


def test_a_segment_the_alignment_missed_gets_its_words_from_the_text() -> None:
    result = {"segments": [segment(" Ce mai faci? ", 4.0, 5.5, [])], "language": "ro"}
    transcript, interpolated = transcript_from_whisperx(result, language="ro", model="m")
    only = transcript.segments[0]
    assert only.text == "Ce mai faci?"
    assert [w.text for w in only.words] == ["Ce", "mai", "faci?"]
    assert (only.words[0].start, only.words[-1].end) == (F(4), F(11, 2))
    assert interpolated == 3


def test_empty_or_untimed_segments_are_dropped() -> None:
    result = {
        "segments": [
            segment("  ", 0.0, 1.0, []),
            {"text": "fără timp", "words": []},
            segment("da", 2.0, 2.3, [word("da", 2.0, 2.3)]),
        ]
    }
    transcript, _ = transcript_from_whisperx(result, language="ro", model="m")
    assert [s.text for s in transcript.segments] == ["da"]
    assert transcript.language == "ro"
    assert transcript.model == "m"


def test_times_on_disk_are_rational_never_float(tmp_path: Path) -> None:
    result = {"segments": [segment("da", 0.1, 0.3, [word("da", 0.1, 0.3)])]}
    transcript, _ = transcript_from_whisperx(result, language="ro", model="m")
    write_model(tmp_path / "transcript.json", transcript)
    text = (tmp_path / "transcript.json").read_text("utf-8")
    assert '"start": "1/10s"' in text
    assert Transcript.model_validate_json(text) == transcript


# --- the step ---


class FakeTranscriber:
    name = "fake 1.0"

    def __init__(self, result: Mapping[str, Any]) -> None:
        self.result = result
        self.calls: list[dict[str, Any]] = []

    def __call__(
        self, audio: Path, *, language: str, initial_prompt: str | None, progress: Any
    ) -> Mapping[str, Any]:
        self.calls.append({"audio": audio, "language": language, "prompt": initial_prompt})
        for done in (0.001, 0.002, 0.5, 1.0):
            progress(done)
        return self.result


RESULT = {
    "language": "ro",
    "segments": [
        segment("Bună ziua.", 0.5, 1.4, [word("Bună", 0.5, 0.8), word("ziua.", 0.9, 1.4)]),
    ],
}


@pytest.fixture
def make_ctx(tmp_path: Path):  # type: ignore[no-untyped-def]
    work_dir = tmp_path / "work"

    def make(
        *, glossary: list[str] | None = None, audio: bool = True, language: str | None = None
    ) -> JobContext:
        if audio and not (work_dir / "audio.wav").exists():
            media.write_wav(work_dir / "audio.wav", np.zeros(16000, dtype=np.float32), 16000)
        work_dir.mkdir(parents=True, exist_ok=True)
        (work_dir / "sync.json").write_text("{}", encoding="utf-8")
        bus = EventBus.for_file("ep", work_dir / "events.jsonl")
        config = StudioConfig()
        return JobContext(
            job_id="ep",
            work_dir=work_dir,
            source=tmp_path,
            episode=EpisodeConfig(glossary=glossary or [], language=language),
            config=config,
            emit=bus.emit,
            ask=Approvals(work_dir, bus, config, yes=True).ask,
        )

    return make


def run(ctx: JobContext, transcriber: Any, *, force: bool = True) -> None:
    run_single_step(ctx, [TranscribeStep(transcriber=transcriber)], "transcribe", force=force)


def messages(ctx: JobContext, kind: str) -> list[str]:
    return [e.message for e in read_events(ctx.work_dir / "events.jsonl") if e.type == kind]


def transcript_of(ctx: JobContext) -> Transcript:
    return Transcript.model_validate_json((ctx.work_dir / "transcript.json").read_text("utf-8"))


def test_the_step_writes_the_transcript_with_the_model_name(make_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = make_ctx()
    fake = FakeTranscriber(RESULT)
    run(ctx, fake)
    transcript = transcript_of(ctx)
    assert transcript.model == "fake 1.0"
    assert [w.text for w in transcript.segments[0].words] == ["Bună", "ziua."]
    assert fake.calls[0]["language"] == "ro"
    assert fake.calls[0]["prompt"] is None


def test_the_glossary_is_the_hint_for_the_model(make_ctx) -> None:  # type: ignore[no-untyped-def]
    fake = FakeTranscriber(RESULT)
    run(make_ctx(glossary=["Zomed", "LSAC"]), fake)
    assert fake.calls[0]["prompt"] == "Nume și termeni: Zomed, LSAC."


def test_the_same_sound_is_not_transcribed_twice(make_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = make_ctx()
    fake = FakeTranscriber(RESULT)
    run(ctx, fake)
    audio = ctx.work_dir / "audio.wav"
    audio.write_bytes(audio.read_bytes())  # ingest rewrote it: same content, newer file
    run(ctx, fake)
    assert len(fake.calls) == 1
    assert any("transcrierea salvată" in m for m in messages(ctx, "log"))


def test_a_new_glossary_transcribes_again(make_ctx) -> None:  # type: ignore[no-untyped-def]
    fake = FakeTranscriber(RESULT)
    run(make_ctx(), fake)
    run(make_ctx(glossary=["Zomed"]), fake)
    assert len(fake.calls) == 2


def test_without_a_model_the_reason_is_a_warning_and_the_transcript_is_empty(make_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = make_ctx()
    run(ctx, None)
    assert any("Transcrierea nu e disponibilă" in m for m in messages(ctx, "warning"))
    assert transcript_of(ctx).segments == []
    assert transcript_of(ctx).model is None


def test_without_reference_audio_it_says_so(make_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = make_ctx(audio=False)
    source = Source(id="cam", kind="camera", clips=["cam.mp4"], has_audio=False)
    write_model(ctx.work_dir / "setup.json", Setup(sources=[source]))
    fake = FakeTranscriber(RESULT)
    run(ctx, fake)
    assert fake.calls == []
    assert any("Nu există sunet de referință" in m for m in messages(ctx, "warning"))


def test_many_interpolated_words_are_a_warning(make_ctx) -> None:  # type: ignore[no-untyped-def]
    result = {
        "segments": [segment("unu doi trei", 0.0, 1.5, [word("unu"), word("doi"), word("trei")])]
    }
    ctx = make_ctx()
    run(ctx, FakeTranscriber(result))
    assert any("3 din 3 cuvinte" in m for m in messages(ctx, "warning"))


def test_silence_is_a_warning(make_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = make_ctx()
    run(ctx, FakeTranscriber({"segments": []}))
    assert any("n-a găsit vorbire" in m for m in messages(ctx, "warning"))


def test_a_model_that_becomes_available_reruns_the_step(make_ctx) -> None:  # type: ignore[no-untyped-def]
    ctx = make_ctx()
    run(ctx, None, force=False)
    fake = FakeTranscriber(RESULT)
    run(ctx, fake, force=False)  # the outputs are newer than the inputs, but the backend changed
    assert len(fake.calls) == 1
    run(ctx, fake, force=False)  # now nothing changed
    assert len(fake.calls) == 1


# --- loading the backend ---


def test_tests_never_load_the_real_model(make_ctx) -> None:  # type: ignore[no-untyped-def]
    transcriber, reason = load_transcriber(make_ctx())
    assert transcriber is None
    assert reason is not None and "STUDIO_NO_MODELS" in reason


def test_without_the_extra_the_reason_says_how_to_install_it(
    make_ctx, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("STUDIO_NO_MODELS")
    monkeypatch.setattr(whisperx_backend.importlib.util, "find_spec", lambda _name: None)
    transcriber, reason = load_transcriber(make_ctx())
    assert transcriber is None
    assert reason is not None and "--extra ml" in reason


def test_a_models_dir_on_a_missing_disk_stops_instead_of_filling_the_laptop(
    tmp_path: Path,
) -> None:
    config = StudioConfig()
    config.paths.models_dir = str(tmp_path / "not-mounted" / "models")
    with pytest.raises(whisperx_backend.ModelsDirMissing):
        whisperx_backend.models_dir(config)
    assert not (tmp_path / "not-mounted").exists()


def test_diarization_columns_become_plain_turns() -> None:
    turns = whisperx_backend.turns_from_columns(
        ["SPEAKER_00", "SPEAKER_01"], [0.5, 2.25], [2.0, 3.0]
    )
    assert turns == [("SPEAKER_00", 0.5, 2.0), ("SPEAKER_01", 2.25, 3.0)]


def test_an_episode_in_another_language_is_transcribed_in_it(make_ctx) -> None:  # type: ignore[no-untyped-def]
    fake = FakeTranscriber(RESULT)
    run(make_ctx(language="en"), fake)
    assert fake.calls[0]["language"] == "en"


def test_a_new_episode_language_transcribes_again(make_ctx) -> None:  # type: ignore[no-untyped-def]
    fake = FakeTranscriber(RESULT)
    run(make_ctx(), fake, force=False)
    run(make_ctx(language="en"), fake, force=False)  # the files are up to date, the language isn't
    assert [call["language"] for call in fake.calls] == ["ro", "en"]


def test_the_glossary_hint_is_a_sentence_in_the_episode_language(make_ctx) -> None:  # type: ignore[no-untyped-def]
    """Whisper copies the hint's style: a bare list of names made ep03 lose its punctuation."""
    fake = FakeTranscriber(RESULT)
    run(make_ctx(glossary=["Oskan Baikal", "  "], language="en"), fake)
    assert fake.calls[0]["prompt"] == "Names and terms: Oskan Baikal."


def test_a_new_form_of_the_hint_transcribes_again(make_ctx, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from studio.pipeline import transcribe

    fake = FakeTranscriber(RESULT)
    run(make_ctx(glossary=["Zomed"]), fake, force=False)
    monkeypatch.setitem(transcribe.GLOSSARY_LABELS, "ro", "Glosar")
    run(make_ctx(glossary=["Zomed"]), fake, force=False)
    assert [call["prompt"] for call in fake.calls] == [
        "Nume și termeni: Zomed.",
        "Glosar: Zomed.",
    ]
