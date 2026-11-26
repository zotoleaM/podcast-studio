"""The transcriber agent: what is said and when, on the reference timeline (transcript.json).

The model sits behind the `Transcriber` protocol (the WhisperX adapter is in whisperx_backend.py),
so everything here is tested without it. The result is cached by the content of audio.wav and
the settings: rerunning ingest rewrites the same sound, and that must not redo an hour of work.

Word times come from the alignment model. A word it couldn't place (numbers, names it has no
letters for) gets a time spread evenly between its neighbours, with `score` None, and a warning
if there are many of them. Nothing here changes the text: diacritics and the glossary are applied
by the captioner (docs/SUBTITLES.md).
"""

import json
import os
from collections.abc import Callable, Mapping, Sequence
from fractions import Fraction
from pathlib import Path
from typing import Any, Literal, Protocol

from studio.fsutil import atomic_write_text, cache_key, write_model
from studio.models import AgentId, Transcript, TranscriptSegment, TranscriptWord
from studio.pipeline import whisperx_backend
from studio.pipeline.base import JobContext, Step

MILLISECONDS = 1000
# Above this share of words placed by interpolation, the word times are worth a warning.
INTERPOLATED_WARNING_RATIO = 0.05
NO_MODELS_ENV = "STUDIO_NO_MODELS"
GLOSSARY_LABELS = {"ro": "Nume și termeni", "en": "Names and terms"}
DEFAULT_GLOSSARY_LABEL = "Glossary"

Progress = Callable[[float], None]
AUTO: Literal["auto"] = "auto"


class Transcriber(Protocol):
    name: str  # model and version: part of the cache key and of transcript.json

    def __call__(
        self, audio: Path, *, language: str, initial_prompt: str | None, progress: Progress
    ) -> Mapping[str, Any]: ...


def load_transcriber(ctx: JobContext) -> tuple[Transcriber | None, str | None]:
    """The WhisperX transcriber, or None and the reason it can't run here."""
    if os.environ.get(NO_MODELS_ENV):
        return None, f"modelele sunt oprite ({NO_MODELS_ENV})"
    reason = whisperx_backend.missing_reason()
    if reason is not None:
        return None, reason
    return whisperx_backend.WhisperXTranscriber(ctx.config), None


def glossary_prompt(ctx: JobContext) -> str | None:
    """The glossary as Whisper's hint: a written sentence, because Whisper copies its style.

    A bare "Oskan Baikal" made ep03 come out almost without punctuation or capitals (1 % of the
    words ended in a mark, against 14-17 % in the episodes without a glossary).
    """
    terms = [term.strip() for term in ctx.episode.glossary if term.strip()]
    if not terms:
        return None
    label = GLOSSARY_LABELS.get(spoken_language(ctx), DEFAULT_GLOSSARY_LABEL)
    return f"{label}: {', '.join(terms)}."


def spoken_language(ctx: JobContext) -> str:
    """The episode's own language wins over the default: one episode may be in English."""
    return ctx.episode.language or ctx.config.transcribe.language


def transcript_from_whisperx(
    result: Mapping[str, Any], *, language: str, model: str
) -> tuple[Transcript, int]:
    """transcript.json from what WhisperX returns, and how many word times were interpolated."""
    segments: list[TranscriptSegment] = []
    interpolated = 0
    for raw in result.get("segments", []):
        text = str(raw.get("text", "")).strip()
        if not text or raw.get("start") is None or raw.get("end") is None:
            continue
        start = _milliseconds(raw["start"])
        end = max(_milliseconds(raw["end"]), start)
        raw_words = [word for word in raw.get("words", []) if str(word.get("word", "")).strip()]
        if not raw_words:  # the alignment gave nothing for this segment
            raw_words = [{"word": word} for word in text.split()]
        words, count = place_words(raw_words, start, end)
        interpolated += count
        segments.append(TranscriptSegment(start=start, end=end, text=text, words=words))
    found = str(result.get("language") or language)
    return Transcript(language=found, model=model, segments=segments), interpolated


def place_words(
    raw_words: Sequence[Mapping[str, Any]], start: Fraction, end: Fraction
) -> tuple[list[TranscriptWord], int]:
    """Words with their times; a run of untimed words shares the gap between its neighbours."""
    timed = [
        (_milliseconds(word["start"]), _milliseconds(word["end"]))
        if word.get("start") is not None and word.get("end") is not None
        else None
        for word in raw_words
    ]
    words: list[TranscriptWord] = []
    interpolated = 0
    index = 0
    while index < len(raw_words):
        if timed[index] is not None:
            word_start, word_end = timed[index]  # type: ignore[misc]
            score = raw_words[index].get("score")
            words.append(
                TranscriptWord(
                    text=str(raw_words[index]["word"]).strip(),
                    start=word_start,
                    end=max(word_end, word_start),
                    score=None if score is None else float(score),
                )
            )
            index += 1
            continue
        run_end = index
        while run_end < len(raw_words) and timed[run_end] is None:
            run_end += 1
        after = words[-1].end if words else start
        before = timed[run_end][0] if run_end < len(raw_words) else end  # type: ignore[index]
        before = max(before, after)
        step = (before - after) / (run_end - index)
        for position in range(index, run_end):
            offset = position - index
            words.append(
                TranscriptWord(
                    text=str(raw_words[position]["word"]).strip(),
                    start=_round(after + step * offset),
                    end=_round(after + step * (offset + 1)),
                )
            )
        interpolated += run_end - index
        index = run_end
    return words, interpolated


class TranscribeStep(Step):
    def __init__(
        self,
        requires: list[str] | None = None,
        transcriber: Transcriber | Literal["auto"] | None = None,
    ) -> None:
        """`transcriber`: None = no model (tests), "auto" = WhisperX if it can run here."""
        self.name = "transcribe"
        self.agent: AgentId = "transcriber"
        self.requires = requires or ["sync.json"]
        self.produces = ["transcript.json"]
        self.transcriber = transcriber

    def fingerprint(self, ctx: JobContext) -> str:
        """What else decides the result: a model installed later or a new glossary means rerun."""
        transcriber, reason = self._load(ctx)
        backend = transcriber.name if transcriber is not None else f"none: {reason}"
        return "\n".join([backend, spoken_language(ctx), glossary_prompt(ctx) or ""])

    def run(self, ctx: JobContext) -> None:
        _Transcribe(ctx, self.agent, *self._load(ctx)).run()

    def _load(self, ctx: JobContext) -> tuple[Transcriber | None, str | None]:
        if self.transcriber == AUTO:
            return load_transcriber(ctx)
        if self.transcriber is None:
            return None, "niciun model configurat"
        return self.transcriber, None  # type: ignore[return-value]


class _Transcribe:
    def __init__(
        self,
        ctx: JobContext,
        agent: AgentId,
        transcriber: Transcriber | None,
        reason: str | None,
    ) -> None:
        self.ctx = ctx
        self.agent = agent
        self.transcriber = transcriber
        self.reason = reason
        self.language = spoken_language(ctx)

    def run(self) -> None:
        audio = self.ctx.work_dir / "audio.wav"
        if not audio.exists():
            # With no media at all, setup has already said so.
            setup = self.ctx.setup
            report = self._warn if setup is not None and setup.sources else self._log
            report("Nu există sunet de referință: nu am ce transcrie.")
            self._write(Transcript(language=self.language))
            return
        if self.transcriber is None:
            self._warn(f"Transcrierea nu e disponibilă: {self.reason}.")
            self._write(Transcript(language=self.language))
            return

        raw = self._raw(audio, self.transcriber)
        transcript, interpolated = transcript_from_whisperx(
            raw, language=self.language, model=self.transcriber.name
        )
        self._write(transcript)
        words = sum(len(segment.words) for segment in transcript.segments)
        self._log(f"Transcris: {len(transcript.segments)} segmente, {words} cuvinte")
        if words == 0:
            self._warn("Transcrierea n-a găsit vorbire în sunetul de referință.")
        elif interpolated / words > INTERPOLATED_WARNING_RATIO:
            self._warn(
                f"{interpolated} din {words} cuvinte n-au timp exact de la aliniere: "
                "le-am pus între vecini, aproximativ."
            )

    def _raw(self, audio: Path, transcriber: Transcriber) -> Mapping[str, Any]:
        prompt = glossary_prompt(self.ctx)
        key = cache_key(audio, transcriber.name, self.language, prompt or "")
        cached = self.ctx.work_dir / "cache" / "transcribe" / f"{key}.json"
        if cached.exists():
            self._log("Folosesc transcrierea salvată: același sunet, aceleași setări.")
            return json.loads(cached.read_text(encoding="utf-8"))
        self._progress(0.0)
        raw = transcriber(
            audio, language=self.language, initial_prompt=prompt, progress=self._progress
        )
        atomic_write_text(cached, json.dumps(raw, ensure_ascii=False))
        return raw

    def _progress(self, done: float) -> None:
        # WhisperX reports after every segment; the event bus keeps one a second.
        self.ctx.emit(self.agent, "progress", "Transcriu sunetul de referință", progress=done)

    def _write(self, transcript: Transcript) -> None:
        write_model(self.ctx.work_dir / "transcript.json", transcript)

    def _warn(self, message: str) -> None:
        self.ctx.emit(self.agent, "warning", message)

    def _log(self, message: str) -> None:
        self.ctx.emit(self.agent, "log", message)


def _milliseconds(value: Any) -> Fraction:
    return Fraction(round(float(value) * MILLISECONDS), MILLISECONDS)


def _round(value: Fraction) -> Fraction:
    return Fraction(round(value * MILLISECONDS), MILLISECONDS)
