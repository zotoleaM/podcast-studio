"""The diarizer agent: who speaks when, by the strategy the audio setup allows (speakers.json).

The strategy comes from setup.json and from which microphones really synced: separate tracks where
they exist, diarization on the reference audio for the rest. Each result has the same format, so
the following steps don't know which way it was found.

The diarization model sits behind the `Diarizer` protocol; the WhisperX adapter (pyannote) is in
whisperx_backend.py. Where it can't run (no extra, no HF_TOKEN), the job says why in the report
instead of inventing turns. Its result is cached by the content of audio.wav and the settings.
"""

import json
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Literal, Protocol

import numpy as np

from studio import media
from studio.fsutil import atomic_write_text, cache_key, write_model
from studio.models import (
    AgentId,
    ApprovalOption,
    ApprovalRequest,
    AudioMode,
    Capabilities,
    ConfidenceFile,
    ConfidenceInterval,
    Setup,
    SetupRefined,
    Speaker,
    SpeakersFile,
    SpeakerStrategy,
    SpeakerTurn,
    Sync,
    VideoMode,
)
from studio.pipeline import whisperx_backend
from studio.pipeline.base import JobContext, Step
from studio.pipeline.mics import (
    MicParams,
    detect_turns,
    empty_timeline,
    place_on_timeline,
    window_levels,
    windows_to_intervals,
)
from studio.pipeline.setup import (
    classify_audio,
    compute_capabilities,
    mode_label,
    usable_cameras,
)
from studio.pipeline.sync import coverage_gaps
from studio.timeutil import format_clock, format_time, parse_time

Interval = tuple[Fraction, Fraction]

LEVEL_RATE = 16000
# A microphone starts and stops a little apart from the rest: only a real hole gets a warning.
MIC_GAP_WARNING = Fraction(2)
MIC_GAPS_IN_A_MESSAGE = 3
# A diarization label is a microphone's owner if that owner is speaking for this share of its time.
MIC_MATCH_MIN_RATIO = Fraction(1, 2)
# Diarization gives no confidence of its own. Above edit.confidence_min unless it is known to be
# unreliable: with too many speakers on one sound, the cuts fall back to WIDE and „verifică”.
DIARIZATION_CONFIDENCE = 0.7
UNRELIABLE_CONFIDENCE = 0.4
OTHER_SPEAKER = "__other__"
TOKEN_ENV = "HF_TOKEN"
NO_MODELS_ENV = "STUDIO_NO_MODELS"
MILLISECONDS = 1000
AUTO: Literal["auto"] = "auto"
CAPABILITY_TEXT = {
    "switching": "schimbarea cadrelor",
    "virtual_angles": "unghiurile virtuale",
    "split_screen": "split screen",
}


@dataclass(frozen=True)
class DiarizedTurn:
    label: str
    start: Fraction
    end: Fraction


class Diarizer(Protocol):
    def __call__(
        self, audio: Path, *, min_speakers: int, max_speakers: int
    ) -> list[DiarizedTurn]: ...


class _WhisperXDiarizer:
    """The pyannote adapter, with its seconds turned into rational times (to the millisecond)."""

    def __init__(self, ctx: JobContext, token: str) -> None:
        self.backend = whisperx_backend.WhisperXDiarizer(ctx.config, token)
        self.name = f"{whisperx_backend.backend_version()} pyannote {ctx.config.diarize.device}"

    def __call__(self, audio: Path, *, min_speakers: int, max_speakers: int) -> list[DiarizedTurn]:
        turns = []
        for label, start, end in self.backend(
            audio, min_speakers=min_speakers, max_speakers=max_speakers
        ):
            turn = DiarizedTurn(label, _milliseconds(start), _milliseconds(end))
            if turn.end > turn.start:
                turns.append(turn)
        return turns


def load_diarizer(ctx: JobContext) -> tuple[Diarizer | None, str | None]:
    """The WhisperX diarizer, or None and the reason it can't run here."""
    if os.environ.get(NO_MODELS_ENV):
        return None, f"modelele sunt oprite ({NO_MODELS_ENV})"
    reason = whisperx_backend.missing_reason()
    if reason is not None:
        return None, reason
    token = os.environ.get(TOKEN_ENV)
    if not token:
        return None, (
            f"lipsește {TOKEN_ENV} în .env (pyannote cere un token și acceptarea termenilor "
            "modelului pe huggingface.co)"
        )
    return _WhisperXDiarizer(ctx, token), None


def _milliseconds(seconds: float) -> Fraction:
    return Fraction(round(seconds * MILLISECONDS), MILLISECONDS)


def choose_strategy(
    audio_mode: AudioMode | None, usable_mics: int, speaker_count: int, has_diarizer: bool
) -> SpeakerStrategy:
    """What can really be done, whatever audio_mode promised."""
    if audio_mode is None:
        return "none"
    if usable_mics == 0:
        return "diarization" if has_diarizer else "none"
    if usable_mics >= speaker_count:
        return "mics"
    return "hybrid" if has_diarizer else "mics"


def label_time(turns: Iterable[DiarizedTurn]) -> dict[str, Fraction]:
    """How long each label speaks; the longest first, ties by label so the order is stable."""
    totals: dict[str, Fraction] = {}
    for turn in turns:
        totals[turn.label] = totals.get(turn.label, Fraction(0)) + turn.end - turn.start
    return dict(sorted(totals.items(), key=lambda item: (-item[1], item[0])))


def match_labels_to_mics(
    diarized: Sequence[DiarizedTurn], mic_turns: Sequence[SpeakerTurn]
) -> dict[str, str]:
    """The labels that are in fact people with a microphone: label → speaker."""
    matched: dict[str, str] = {}
    for label, total in label_time(diarized).items():
        turns = [turn for turn in diarized if turn.label == label]
        shared: dict[str, Fraction] = {}
        for mic_turn in mic_turns:
            overlap = sum((_overlap(turn, mic_turn) for turn in turns), Fraction(0))
            shared[mic_turn.speaker] = shared.get(mic_turn.speaker, Fraction(0)) + overlap
        best = max(sorted(shared), key=lambda speaker: shared[speaker], default=None)
        if best is not None and shared[best] >= total * MIC_MATCH_MIN_RATIO:
            matched[label] = best
    return matched


def merge_turns(
    mic_turns: Sequence[SpeakerTurn],
    diarized: Sequence[DiarizedTurn],
    names: Mapping[str, str],
    matched: Mapping[str, str] | None = None,
    mic_spans: Mapping[str, Sequence[Interval]] | None = None,
) -> list[SpeakerTurn]:
    """Join both sources. A microphone is the more accurate, but only where it was recording.

    `names` holds label → speaker for people without a microphone: their turns are kept whole.
    `matched` holds label → owner for labels that are a microphone's owner: of their turns, only
    what falls outside that microphone's `mic_spans` is kept, so speech isn't lost.
    """
    matched = matched or {}
    mic_spans = mic_spans or {}
    kept: list[SpeakerTurn] = []
    for turn in diarized:
        if turn.label in names:
            speaker = names[turn.label]
            parts = [(turn.start, turn.end)]
        elif turn.label in matched:
            speaker = matched[turn.label]
            parts = _outside(turn.start, turn.end, mic_spans.get(speaker, ()))
        else:
            continue
        kept += [
            SpeakerTurn(speaker=speaker, start=start, end=end, source="diarization")
            for start, end in parts
        ]
    return sorted([*mic_turns, *kept], key=lambda turn: (turn.start, turn.speaker))


def _outside(start: Fraction, end: Fraction, spans: Iterable[Interval]) -> list[Interval]:
    """What remains of [start, end) after removing the sorted `spans`."""
    parts: list[Interval] = []
    position = start
    for span_start, span_end in spans:
        if span_end <= position or span_start >= end:
            continue
        if span_start > position:
            parts.append((position, span_start))
        position = max(position, span_end)
    if position < end:
        parts.append((position, end))
    return parts


def confidence_of(turns: Sequence[SpeakerTurn], reliable: bool) -> list[ConfidenceInterval]:
    """Only diarized turns have a limited confidence; a microphone is trusted."""
    value = DIARIZATION_CONFIDENCE if reliable else UNRELIABLE_CONFIDENCE
    return [
        ConfidenceInterval(start=turn.start, end=turn.end, confidence=value)
        for turn in turns
        if turn.source == "diarization"
    ]


def refine_modes(
    setup: Setup,
    strategy: SpeakerStrategy,
    turns: Sequence[SpeakerTurn],
    usable_mics: int,
    usable_cameras: int,
) -> SetupRefined:
    """What differs from setup.json now that it is known who really speaks.

    Without turns nothing was learned about the speakers, so only what really synced can refine.
    """
    audio = setup.audio_mode
    video = setup.video_mode
    speakers = {turn.speaker for turn in turns}
    if audio is not None:
        audio = classify_audio(len(setup.speakers), usable_mics)
        if strategy == "hybrid" and all(turn.source == "mic" for turn in turns) and turns:
            audio = "PER_MIC"  # nobody without a microphone was heard
    if usable_cameras == 1 and speakers:
        video = _video_for_one_camera(video, len(speakers))
    capabilities = compute_capabilities(
        usable_cameras,
        len(speakers) or len(setup.speakers),
        video,
        vision=setup.capabilities.vision,
    )
    modes_changed = audio != setup.audio_mode or video != setup.video_mode
    return SetupRefined(
        audio_mode=audio if audio != setup.audio_mode else None,
        video_mode=video if video != setup.video_mode else None,
        label=mode_label(audio, video) if modes_changed else None,
        capabilities=capabilities if capabilities != setup.capabilities else None,
    )


def describe_capability_changes(before: Capabilities, after: Capabilities) -> str:
    """For the warning: what became possible or stopped being possible."""
    return ", ".join(
        f"{text} {'pornit' if getattr(after, name) else 'oprit'}"
        for name, text in CAPABILITY_TEXT.items()
        if getattr(before, name) != getattr(after, name)
    )


def _video_for_one_camera(video: VideoMode | None, speakers: int) -> VideoMode | None:
    if speakers == 1:
        return "SINGLE"
    return "WIDE_ONLY" if video == "SINGLE" else video


def _overlap(turn: DiarizedTurn, mic_turn: SpeakerTurn) -> Fraction:
    return max(min(turn.end, mic_turn.end) - max(turn.start, mic_turn.start), Fraction(0))


class DiarizeStep(Step):
    def __init__(
        self, requires: list[str], diarizer: Diarizer | Literal["auto"] | None = None
    ) -> None:
        """`diarizer`: None = no model (tests), "auto" = WhisperX if it can run here."""
        self.name = "diarize"
        self.agent: AgentId = "diarizer"
        self.requires = requires
        self.produces = ["speakers.json", "confidence.json", "setup_refined.json"]
        self.reads_source = True
        self.diarizer = diarizer

    def fingerprint(self, ctx: JobContext) -> str:
        """A diarizer that becomes available (extra installed, token added) means rerun."""
        diarizer, reason = self._load(ctx)
        backend = _diarizer_name(diarizer) if diarizer is not None else f"none: {reason}"
        settings = ctx.config.diarize
        return f"{backend}\n{settings.min_speakers}-{settings.max_speakers}"

    def run(self, ctx: JobContext) -> None:
        _Diarize(ctx, self.agent, *self._load(ctx)).run()

    def _load(self, ctx: JobContext) -> tuple[Diarizer | None, str | None]:
        if self.diarizer == AUTO:
            return load_diarizer(ctx)
        if self.diarizer is None:
            return None, "niciun model configurat"
        return self.diarizer, None  # type: ignore[return-value]


def _diarizer_name(diarizer: Diarizer) -> str:
    return str(getattr(diarizer, "name", type(diarizer).__name__))


class _Diarize:
    def __init__(
        self,
        ctx: JobContext,
        agent: AgentId,
        diarizer: Diarizer | None,
        reason: str | None = None,
    ) -> None:
        self.ctx = ctx
        self.agent = agent
        self.diarizer = diarizer
        self.reason = reason
        # setup.json itself, not ctx.setup: a rerun must not decide from its own earlier refinement.
        self.setup = Setup.model_validate_json(
            (ctx.work_dir / "setup.json").read_text(encoding="utf-8")
        )
        self.sync = Sync.model_validate_json(
            (ctx.work_dir / "sync.json").read_text(encoding="utf-8")
        )

    def run(self) -> None:
        audio = self.ctx.work_dir / "audio.wav"
        duration = media.wav_duration(audio) if audio.exists() else Fraction(0)
        mics = self._usable_mics() if duration > 0 else {}
        strategy = self._strategy(mics, duration)

        mic_turns: list[SpeakerTurn] = []
        mic_spans: dict[str, list[Interval]] = {}
        if strategy in ("mics", "hybrid"):
            mic_turns, mic_spans = self._listen_to_mics(mics, duration)
            self._warn_about_mic_gaps(mic_spans, duration)
        diarized = self._diarize(audio) if strategy in ("diarization", "hybrid") else []
        if strategy in ("diarization", "hybrid") and not diarized:
            self._warn("Diarizarea n-a găsit pe nimeni: rămân doar microfoanele, dacă există.")
        matched = match_labels_to_mics(diarized, mic_turns)
        names = self._name_labels(diarized, matched, mics)
        turns = merge_turns(mic_turns, diarized, names, matched, mic_spans)

        self._warn_about_silent_mics(mics, turns)
        write_model(
            self.ctx.work_dir / "speakers.json",
            SpeakersFile(strategy=strategy, duration=duration, turns=turns),
        )
        write_model(
            self.ctx.work_dir / "confidence.json",
            ConfidenceFile(intervals=confidence_of(turns, self._is_reliable(turns))),
        )
        refined = refine_modes(
            self.setup, strategy, turns, len(mics), len(usable_cameras(self.setup, self.sync))
        )
        write_model(self.ctx.work_dir / "setup_refined.json", refined)
        self._report_refinement(refined)
        self._log(f"Cine vorbește: {strategy}, {len(turns)} ture")

    # --- the strategy ---

    def _strategy(self, mics: dict[str, list[str]], duration: Fraction) -> SpeakerStrategy:
        if duration == 0:
            # With no media at all, setup has already said so.
            report = self._warn if self.setup.sources else self._log
            report("Nu există sunet de referință: nu pot afla cine vorbește.")
            return "none"
        expected = self.setup.audio_mode
        count = len(self.setup.speakers)
        strategy = choose_strategy(expected, len(mics), count, self.diarizer is not None)
        if self.diarizer is None and len(mics) < count:
            who = "nu știu cine vorbește" if not mics else "folosesc doar microfoanele"
            self._warn(f"Diarizarea nu e disponibilă ({self.reason}): {who}.")
        return strategy

    def _usable_mics(self) -> dict[str, list[str]]:
        """Speaker → the tracks of their microphone, for the microphones that really synced."""
        usable: dict[str, list[str]] = {}
        for speaker in self.setup.speakers:
            if speaker.mic is None:
                continue
            tracks = self._tracks_of(speaker)
            if tracks:
                usable[speaker.id] = tracks
            else:
                self._warn(f"Microfonul lui {speaker.name} nu e sincronizat: nu îl folosesc.")
        return usable

    def _tracks_of(self, speaker: Speaker) -> list[str]:
        assert speaker.mic is not None
        path, _, channel = speaker.mic.partition("#")
        suffix = f"#{channel}" if channel else ""
        for source in self.setup.sources:
            if path in source.clips:
                return [
                    f"{source.id}/{clip}{suffix}"
                    for clip in source.clips
                    if f"{source.id}/{clip}" in self.sync.offsets
                ]
        return []

    # --- microphones ---

    def _listen_to_mics(
        self, mics: dict[str, list[str]], duration: Fraction
    ) -> tuple[list[SpeakerTurn], dict[str, list[Interval]]]:
        """The turns of all microphones, and when each of them was really recording."""
        params = MicParams.from_config(self.ctx.config.mics)
        levels: dict[str, np.ndarray] = {}
        spans: dict[str, list[Interval]] = {}
        for index, (speaker, tracks) in enumerate(mics.items()):
            self.ctx.emit(
                self.agent, "progress", f"Ascult microfonul {speaker}", progress=index / len(mics)
            )
            timeline = empty_timeline(duration, LEVEL_RATE)
            for track in tracks:
                key, _, channel = track.partition("#")
                offset = parse_time(self.sync.offsets[key])
                samples = self._decode(key.partition("/")[2], channel)
                place_on_timeline(timeline, samples, offset, LEVEL_RATE)
            levels[speaker] = window_levels(timeline, LEVEL_RATE, params.window)
            recording = ~np.isnan(levels[speaker])
            spans[speaker] = windows_to_intervals(
                recording, params.window, Fraction(0), Fraction(0)
            )
        return detect_turns(levels, params), spans

    def _decode(self, clip: str, channel: str) -> np.ndarray:
        path = self.ctx.source / clip
        if channel:
            return media.decode_channel(path, int(channel), LEVEL_RATE)
        return media.decode_audio(path, LEVEL_RATE)

    def _warn_about_mic_gaps(self, spans: dict[str, list[Interval]], duration: Fraction) -> None:
        names = {speaker.id: speaker.name for speaker in self.setup.speakers}
        for speaker, recording in spans.items():
            gaps = coverage_gaps(recording, duration, min_gap=MIC_GAP_WARNING)
            if gaps:
                shown = ", ".join(
                    f"{format_clock(start)}–{format_clock(end)}"
                    for start, end in gaps[:MIC_GAPS_IN_A_MESSAGE]
                )
                more = "…" if len(gaps) > MIC_GAPS_IN_A_MESSAGE else ""
                self._warn(f"Microfonul lui {names[speaker]} n-a înregistrat în: {shown}{more}.")

    def _warn_about_silent_mics(self, mics: dict[str, list[str]], turns: list[SpeakerTurn]) -> None:
        heard = {turn.speaker for turn in turns}
        for speaker in self.setup.speakers:
            if speaker.id in mics and speaker.id not in heard:
                self._warn(f"Pe microfonul lui {speaker.name} nu vorbește nimeni: verifică-l.")

    # --- diarization ---

    def _diarize(self, audio: Path) -> list[DiarizedTurn]:
        assert self.diarizer is not None
        config = self.ctx.config.diarize
        self.ctx.emit(self.agent, "progress", "Diarizez sunetul de referință", progress=0.5)
        name = getattr(self.diarizer, "name", None)
        if name is None:  # only a named backend can be cached: the name is part of the key
            return self.diarizer(
                audio, min_speakers=config.min_speakers, max_speakers=config.max_speakers
            )
        key = cache_key(audio, name, f"{config.min_speakers}-{config.max_speakers}")
        cached = self.ctx.work_dir / "cache" / "diarize" / f"{key}.json"
        if cached.exists():
            self._log("Folosesc diarizarea salvată: același sunet, aceleași setări.")
            rows = json.loads(cached.read_text(encoding="utf-8"))
            return [
                DiarizedTurn(label, parse_time(start), parse_time(end))
                for label, start, end in rows
            ]
        turns = self.diarizer(
            audio, min_speakers=config.min_speakers, max_speakers=config.max_speakers
        )
        rows = [[turn.label, format_time(turn.start), format_time(turn.end)] for turn in turns]
        atomic_write_text(cached, json.dumps(rows))
        return turns

    def _name_labels(
        self,
        diarized: list[DiarizedTurn],
        matched: dict[str, str],
        mics: dict[str, list[str]],
    ) -> dict[str, str]:
        """Who each label without a microphone is. What the data can't tell is asked."""
        unnamed = [label for label in label_time(diarized) if label not in matched]
        available = [speaker for speaker in self.setup.speakers if speaker.id not in mics]
        names: dict[str, str] = {}
        for position, label in enumerate(unnamed):
            remaining = len(unnamed) - position
            if not available:
                names[label] = label
                self._warn(f"Vocea {label} nu e în setup: o las sub acest nume.")
            elif len(available) == 1 and remaining == 1:
                names[label] = available.pop().id
            else:
                names[label] = self._ask_who(label, diarized, available)
                available = [s for s in available if s.id != names[label]]
        return names

    def _ask_who(self, label: str, diarized: list[DiarizedTurn], available: list[Speaker]) -> str:
        sample = max(
            (turn for turn in diarized if turn.label == label), key=lambda t: t.end - t.start
        )
        options = [
            ApprovalOption(
                value=speaker.id, label=speaker.name, confidence=0.6 if index == 0 else 0.2
            )
            for index, speaker in enumerate(available)
        ]
        options.append(ApprovalOption(value=OTHER_SPEAKER, label="Altcineva", confidence=0.1))
        answer = self.ctx.ask(
            self.agent,
            ApprovalRequest(
                id=f"mapping.diarize.{label}",
                kind="mapping",
                question=f"Cine vorbește la {format_clock(sample.start)}–{format_clock(sample.end)}?",
                options=options,
            ),
        )
        return label if answer == OTHER_SPEAKER else answer

    def _is_reliable(self, turns: list[SpeakerTurn]) -> bool:
        """Too many voices on one sound: every diarized turn is suspect (§6)."""
        limit = self.ctx.config.diarize.max_reliable_speakers
        speakers = {turn.speaker for turn in turns}
        if len(speakers) <= limit or all(turn.source == "mic" for turn in turns):
            return True
        self._warn(
            f"{len(speakers)} voci pe un singur sunet: confidență redusă, recomand microfoane."
        )
        return False

    # --- what the setup turned out to be ---

    def _report_refinement(self, refined: SetupRefined) -> None:
        if refined.audio_mode:
            self._warn(f"Audio corectat după ce am ascultat: {refined.audio_mode}.")
        if refined.video_mode:
            self._warn(f"Video corectat după vorbitorii găsiți: {refined.video_mode}.")
        if refined.capabilities:
            changes = describe_capability_changes(self.setup.capabilities, refined.capabilities)
            self._warn(f"Posibilități corectate: {changes}.")

    def _warn(self, message: str) -> None:
        self.ctx.emit(self.agent, "warning", message)

    def _log(self, message: str) -> None:
        self.ctx.emit(self.agent, "log", message)
