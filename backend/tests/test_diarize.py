"""diarize: the strategy per audio_mode, on real fixture files, with a mock for the model.

As in docs/SETUP_DETECTION.md section 8, the mock returns the ground truth from the fixtures.
"""

import sys
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path

import pytest
from conftest import FIXTURES_DIR, FakeWhisperX, Scenario
from conftest import timeline_zero as reference_zero

from studio.approvals import Approvals
from studio.config import StudioConfig, load_episode
from studio.events import EventBus, read_events
from studio.models import (
    Capabilities,
    ConfidenceFile,
    Setup,
    SetupRefined,
    Speaker,
    SpeakersFile,
    SpeakerTurn,
    Sync,
)
from studio.orchestrator import run_single_step
from studio.pipeline.base import JobContext
from studio.pipeline.diarize import (
    DIARIZATION_CONFIDENCE,
    UNRELIABLE_CONFIDENCE,
    DiarizedTurn,
    DiarizeStep,
    choose_strategy,
    confidence_of,
    describe_capability_changes,
    label_time,
    match_labels_to_mics,
    merge_turns,
    refine_modes,
)
from studio.pipeline.ingest import IngestStep
from studio.pipeline.setup import SetupStep, compute_capabilities
from studio.timeutil import parse_time

if str(FIXTURES_DIR) not in sys.path:
    sys.path.insert(0, str(FIXTURES_DIR))


def f(value: float) -> Fraction:
    return Fraction(str(value))


def mic(speaker: str, start: float, end: float) -> SpeakerTurn:
    return SpeakerTurn(speaker=speaker, start=f(start), end=f(end), source="mic")


def dia(label: str, start: float, end: float) -> DiarizedTurn:
    return DiarizedTurn(label, f(start), f(end))


# --- choosing the strategy ---


@pytest.mark.parametrize(
    ("mode", "mics", "speakers", "has_diarizer", "expected"),
    [
        ("PER_MIC", 2, 2, True, "mics"),
        ("PER_MIC", 2, 2, False, "mics"),
        ("PER_MIC", 1, 1, False, "mics"),
        ("MIX", 0, 2, True, "diarization"),
        ("MIX", 0, 2, False, "none"),
        ("HYBRID", 2, 3, True, "hybrid"),
        ("HYBRID", 2, 3, False, "mics"),
        # What really synced decides, not what the mode promised.
        ("PER_MIC", 1, 2, True, "hybrid"),
        ("PER_MIC", 1, 2, False, "mics"),
        ("PER_MIC", 0, 2, True, "diarization"),
        ("HYBRID", 0, 3, True, "diarization"),
        ("HYBRID", 0, 3, False, "none"),
        (None, 0, 0, True, "none"),
    ],
)
def test_choose_strategy(
    mode: str | None, mics: int, speakers: int, has_diarizer: bool, expected: str
) -> None:
    assert choose_strategy(mode, mics, speakers, has_diarizer) == expected  # type: ignore[arg-type]


# --- merging microphones and diarization ---


def test_label_time_puts_the_longest_first_with_a_stable_order() -> None:
    assert list(label_time([dia("B", 0, 5), dia("A", 5, 10), dia("C", 10, 30)])) == ["C", "A", "B"]


def test_a_label_speaking_mostly_with_a_microphone_is_its_owner() -> None:
    diarized = [dia("S0", 0, 10), dia("S1", 10, 20), dia("S2", 20, 30)]
    mics = [mic("host", 0.2, 9.8), mic("guest", 10.2, 19.8)]
    assert match_labels_to_mics(diarized, mics) == {"S0": "host", "S1": "guest"}


def test_a_label_that_only_touches_a_microphone_is_someone_else() -> None:
    diarized = [dia("S0", 0, 10), dia("S2", 10, 20)]
    mics = [mic("host", 0, 12)]
    assert match_labels_to_mics(diarized, mics) == {"S0": "host"}


def test_without_microphones_nothing_matches() -> None:
    assert match_labels_to_mics([dia("S0", 0, 10)], []) == {}


def test_merge_replaces_matched_labels_with_the_microphone() -> None:
    mics = [mic("host", 0, 10)]
    diarized = [dia("S0", 0.5, 9.5), dia("S1", 10, 20)]
    merged = merge_turns(mics, diarized, {"S1": "guest2"})
    assert [(t.speaker, t.start, t.end, t.source) for t in merged] == [
        ("host", f(0), f(10), "mic"),
        ("guest2", f(10), f(20), "diarization"),
    ]


def test_merge_keeps_what_a_matched_label_said_while_the_mic_was_not_recording() -> None:
    """Otherwise a microphone that starts late silently loses its owner's first lines."""
    merged = merge_turns(
        [mic("guest", 5, 10)],
        [dia("S0", 1, 10)],
        {},
        {"S0": "guest"},
        {"guest": [(f(4), f(20))]},
    )
    assert [(t.start, t.end, t.source) for t in merged] == [
        (f(1), f(4), "diarization"),
        (f(5), f(10), "mic"),
    ]


def test_merge_keeps_both_sides_of_the_recording_of_a_mic() -> None:
    spans = {"g": [(f(5), f(10)), (f(15), f(20))]}
    merged = merge_turns([], [dia("S0", 0, 30)], {}, {"S0": "g"}, spans)
    assert [(t.start, t.end) for t in merged] == [(f(0), f(5)), (f(10), f(15)), (f(20), f(30))]


def test_merge_keeps_a_real_overlap_between_mic_and_diarization() -> None:
    merged = merge_turns([mic("host", 0, 10)], [dia("S1", 8, 20)], {"S1": "guest2"})
    assert merged[0].end > merged[1].start


# --- confidence ---


def test_only_diarized_turns_have_a_limited_confidence() -> None:
    turns = merge_turns([mic("host", 0, 5)], [dia("S1", 5, 9)], {"S1": "guest"})
    assert [i.start for i in confidence_of(turns, True)] == [f(5)]
    assert confidence_of(turns, True)[0].confidence == DIARIZATION_CONFIDENCE
    assert confidence_of(turns, False)[0].confidence == UNRELIABLE_CONFIDENCE


def test_unreliable_confidence_falls_under_the_threshold_of_the_cuts() -> None:
    config = StudioConfig()
    assert UNRELIABLE_CONFIDENCE < config.edit.confidence_min <= DIARIZATION_CONFIDENCE


# --- refining the modes ---


def setup_of(audio: str, video: str | None, speakers: int = 2, cameras: int = 1) -> Setup:
    """A setup as detection would leave it, capabilities included."""
    return Setup(
        audio_mode=audio,  # type: ignore[arg-type]
        video_mode=video,  # type: ignore[arg-type]
        speakers=[Speaker(id=f"s{i}", name=f"S{i}") for i in range(speakers)],
        capabilities=compute_capabilities(cameras, speakers, video, vision=False),  # type: ignore[arg-type]
    )


def test_nothing_to_refine_writes_nothing() -> None:
    refined = refine_modes(
        setup_of("MIX", "WIDE_ONLY"),
        "diarization",
        [mic("s0", 0, 1), mic("s1", 1, 2)],
        0,
        1,
    )
    assert refined == SetupRefined()


def test_one_voice_on_one_camera_is_single() -> None:
    refined = refine_modes(setup_of("MIX", "WIDE_ONLY"), "diarization", [mic("s0", 0, 1)], 0, 1)
    assert refined.video_mode == "SINGLE"
    assert refined.label == "D"
    assert refined.audio_mode is None


def test_several_voices_on_a_single_setup_become_a_wide() -> None:
    refined = refine_modes(
        setup_of("MIX", "SINGLE", 1), "diarization", [mic("s0", 0, 1), mic("s1", 1, 2)], 0, 1
    )
    assert refined.video_mode == "WIDE_ONLY"
    assert refined.label == "C"


def test_one_voice_on_several_cameras_keeps_the_modes_but_has_nothing_to_split() -> None:
    setup = setup_of("MIX", "DEDICATED", cameras=2)
    assert setup.capabilities.split_screen
    refined = refine_modes(setup, "diarization", [mic("s0", 0, 1)], 0, 2)
    assert (refined.audio_mode, refined.video_mode, refined.label) == (None, None, None)
    assert refined.capabilities == setup.capabilities.model_copy(update={"split_screen": False})


def test_a_camera_lost_at_sync_stops_the_shot_changes() -> None:
    setup = setup_of("MIX", "PARTIAL", cameras=2)
    turns = [mic("s0", 0, 1), mic("s1", 1, 2)]
    refined = refine_modes(setup, "diarization", turns, 0, 1)
    assert refined.video_mode is None
    assert refined.capabilities == Capabilities()


def test_several_voices_on_a_single_setup_can_use_virtual_angles_with_vision() -> None:
    setup = setup_of("MIX", "SINGLE", 1)
    setup.capabilities.vision = True
    refined = refine_modes(setup, "diarization", [mic("s0", 0, 1), mic("s1", 1, 2)], 0, 1)
    assert refined.video_mode == "WIDE_ONLY"
    assert refined.capabilities == Capabilities(
        switching=True, virtual_angles=True, vision=True, split_screen=True
    )


def test_one_voice_on_a_wide_needs_no_virtual_angles_even_with_vision() -> None:
    setup = setup_of("MIX", "WIDE_ONLY")
    setup.capabilities = compute_capabilities(1, 2, "WIDE_ONLY", vision=True)
    assert setup.capabilities.virtual_angles
    refined = refine_modes(setup, "diarization", [mic("s0", 0, 1)], 0, 1)
    assert refined.video_mode == "SINGLE"
    assert refined.capabilities == Capabilities(vision=True)


def test_vision_is_not_turned_on_by_refining() -> None:
    refined = refine_modes(
        setup_of("MIX", "SINGLE", 1), "diarization", [mic("s0", 0, 1), mic("s1", 1, 2)], 0, 1
    )
    assert refined.capabilities is None or not refined.capabilities.vision


def test_without_turns_the_speaker_count_comes_from_the_setup() -> None:
    setup = setup_of("MIX", "PARTIAL", cameras=2)
    assert refine_modes(setup, "none", [], 0, 2) == SetupRefined()


def test_refined_capabilities_are_a_model_over_the_setup_and_survive_the_file() -> None:
    setup = setup_of("MIX", "PARTIAL", cameras=2)
    refined = SetupRefined.model_validate_json(
        SetupRefined(capabilities=Capabilities(vision=True)).model_dump_json()
    )
    applied = refined.apply_to(setup)
    assert isinstance(applied.capabilities, Capabilities)
    assert applied.capabilities.vision
    assert applied.video_mode == "PARTIAL"
    assert SetupRefined().apply_to(setup) == setup


def test_describing_changes_names_only_what_changed() -> None:
    before = Capabilities(switching=True, split_screen=True)
    after = Capabilities(switching=True, virtual_angles=True)
    assert (
        describe_capability_changes(before, after)
        == "unghiurile virtuale pornit, split screen oprit"
    )


def test_a_mic_that_did_not_sync_changes_the_audio_mode() -> None:
    refined = refine_modes(
        setup_of("PER_MIC", "WIDE_ONLY"), "mics", [mic("s0", 0, 1), mic("s0", 2, 3)], 1, 2
    )
    assert refined.audio_mode == "HYBRID"
    assert refined.label == "C"


def test_hybrid_where_nobody_without_a_mic_was_heard_is_per_mic() -> None:
    turns = [mic("s0", 0, 1), mic("s1", 1, 2)]
    refined = refine_modes(setup_of("HYBRID", "PARTIAL", 3), "hybrid", turns, 2, 2)
    assert refined.audio_mode == "PER_MIC"
    assert refined.label == "A"


def test_without_turns_the_speakers_are_not_refined() -> None:
    assert refine_modes(setup_of("MIX", "WIDE_ONLY"), "none", [], 0, 1) == SetupRefined()


# --- the step, on real files ---


class Job:
    def __init__(self, ctx: JobContext) -> None:
        self.ctx = ctx
        self.work_dir = ctx.work_dir

    @property
    def speakers(self) -> SpeakersFile:
        return SpeakersFile.model_validate_json(
            (self.work_dir / "speakers.json").read_text("utf-8")
        )

    @property
    def confidence(self) -> ConfidenceFile:
        return ConfidenceFile.model_validate_json(
            (self.work_dir / "confidence.json").read_text("utf-8")
        )

    @property
    def refined(self) -> SetupRefined:
        return SetupRefined.model_validate_json(
            (self.work_dir / "setup_refined.json").read_text("utf-8")
        )

    @property
    def warnings(self) -> list[str]:
        events = read_events(self.work_dir / "events.jsonl")
        return [event.message for event in events if event.type == "warning"]

    @property
    def sync(self) -> Sync:
        return Sync.model_validate_json((self.work_dir / "sync.json").read_text("utf-8"))

    def diarize(self, diarizer=None) -> None:  # type: ignore[no-untyped-def]
        step = DiarizeStep(requires=["sync.json"], diarizer=diarizer)
        run_single_step(self.ctx, [step], "diarize", force=True)


@pytest.fixture
def job(
    make_scenario: Callable[[str], Scenario], tmp_path: Path
) -> Callable[[str], tuple[Job, Scenario]]:
    def build(name: str) -> tuple[Job, Scenario]:
        scenario = make_scenario(name)
        bus = EventBus.for_file(name, tmp_path / "events.jsonl")
        config = StudioConfig()
        ctx = JobContext(
            job_id=name,
            work_dir=tmp_path,
            source=scenario.episode,
            episode=load_episode(scenario.episode),
            config=config,
            emit=bus.emit,
            ask=Approvals(tmp_path, bus, config, yes=True).ask,
        )
        steps = [SetupStep(), IngestStep()]
        run_single_step(ctx, steps, "setup")
        run_single_step(ctx, steps, "ingest")
        return Job(ctx), scenario

    return build


def timeline_zero(job: Job, scenario: Scenario) -> Fraction:
    return reference_zero(job.sync, scenario)


def agreement(
    turns: list[SpeakerTurn], scenario: Scenario, speaker: str, zero: Fraction, duration: Fraction
) -> float:
    """Share of a speaker's time, in the schedule, where the turns have them speaking."""
    step = Fraction(1, 10)
    hits = total = 0
    for item in scenario.truth["schedule"]:
        if item["speaker"] != speaker:
            continue
        time = parse_time(item["start"]) - zero
        end = parse_time(item["end"]) - zero
        while time < end:
            if 0 <= time < duration:
                total += 1
                hits += any(t.speaker == speaker and t.start <= time < t.end for t in turns)
            time += step
    return hits / total if total else 1.0


def test_per_mic_uses_the_microphones_and_never_the_model(job) -> None:  # type: ignore[no-untyped-def]
    current, scenario = job("cam1_mics_spk2")
    fake = FakeWhisperX(scenario)
    current.diarize(fake)
    speakers = current.speakers
    assert speakers.strategy == "mics"
    assert fake.calls == []
    assert {t.source for t in speakers.turns} == {"mic"}
    assert current.confidence.intervals == []
    assert current.refined == SetupRefined()
    zero = timeline_zero(current, scenario)
    for name in ("host", "guest"):
        assert agreement(speakers.turns, scenario, name, zero, speakers.duration) >= 0.85


def test_multichannel_reads_each_speaker_from_their_channel(job) -> None:  # type: ignore[no-untyped-def]
    current, scenario = job("cam1_multichannel_spk3")
    current.diarize()
    speakers = current.speakers
    assert speakers.strategy == "mics"
    assert {t.speaker for t in speakers.turns} == set(scenario.truth["speakers"])
    zero = timeline_zero(current, scenario)
    for name in scenario.truth["speakers"]:
        assert agreement(speakers.turns, scenario, name, zero, speakers.duration) >= 0.85


def test_mix_uses_the_model_and_lets_me_name_the_voices(job) -> None:  # type: ignore[no-untyped-def]
    current, scenario = job("cam1_mix_spk2")
    fake = FakeWhisperX(scenario, timeline_zero(current, scenario))
    current.diarize(fake)
    speakers = current.speakers
    assert speakers.strategy == "diarization"
    assert fake.calls == [(current.work_dir / "audio.wav", 1, 4)]
    assert {t.speaker for t in speakers.turns} == {"host", "guest"}
    assert {t.source for t in speakers.turns} == {"diarization"}
    assert all(i.confidence == DIARIZATION_CONFIDENCE for i in current.confidence.intervals)
    assert len(current.confidence.intervals) == len(speakers.turns)
    approvals = (current.work_dir / "approvals.json").read_text("utf-8")
    assert "mapping.diarize.SPEAKER_" in approvals


def test_mix_without_the_model_continues_with_a_warning(job) -> None:  # type: ignore[no-untyped-def]
    current, _ = job("cam1_mix_spk2")
    current.diarize()
    assert current.speakers.strategy == "none"
    assert current.speakers.turns == []
    assert current.speakers.duration > 0
    assert any("Diarizarea nu e disponibilă" in w for w in current.warnings)
    assert current.refined == SetupRefined()


def test_hybrid_takes_the_mics_and_gives_the_rest_to_who_has_none(job) -> None:  # type: ignore[no-untyped-def]
    current, scenario = job("cam2_hybrid_spk3")
    fake = FakeWhisperX(scenario, timeline_zero(current, scenario))
    current.diarize(fake)
    speakers = current.speakers
    assert speakers.strategy == "hybrid"
    by_source = {
        name: {t.source for t in speakers.turns if t.speaker == name}
        for name in ("host", "guest", "guest2")
    }
    # The guest's mic starts late, so the model covers only what it missed.
    assert by_source == {
        "host": {"mic"},
        "guest": {"mic", "diarization"},
        "guest2": {"diarization"},
    }
    zero = timeline_zero(current, scenario)
    for name in ("host", "guest", "guest2"):
        assert agreement(speakers.turns, scenario, name, zero, speakers.duration) >= 0.8
    assert current.refined == SetupRefined()
    # The only voice left has only one person it can be, so nothing was asked about it.
    approvals = current.work_dir / "approvals.json"
    assert not approvals.exists() or "mapping.diarize" not in approvals.read_text("utf-8")


def test_a_mic_that_starts_late_is_reported_and_the_model_fills_in(job) -> None:  # type: ignore[no-untyped-def]
    """In this fixture the guest's mic starts at 2.44 s and the guest is already speaking."""
    current, scenario = job("cam2_hybrid_spk3")
    current.diarize(FakeWhisperX(scenario, timeline_zero(current, scenario)))
    expected = "Microfonul lui Guest n-a înregistrat în: 00:00–00:02"
    assert any(expected in warning for warning in current.warnings)
    first = current.speakers.turns[0]
    assert (first.speaker, first.source) == ("guest", "diarization")
    assert first.end <= f(2.5)


def test_hybrid_without_the_model_uses_the_mics_and_says_so(job) -> None:  # type: ignore[no-untyped-def]
    current, _ = job("cam2_hybrid_spk3")
    current.diarize()
    speakers = current.speakers
    assert speakers.strategy == "mics"
    assert {t.speaker for t in speakers.turns} == {"host", "guest"}
    assert any("folosesc doar microfoanele" in w for w in current.warnings)


def test_too_many_voices_on_one_sound_lower_the_confidence(job) -> None:  # type: ignore[no-untyped-def]
    current, scenario = job("five_speakers")
    current.diarize(FakeWhisperX(scenario, timeline_zero(current, scenario)))
    assert all(i.confidence == UNRELIABLE_CONFIDENCE for i in current.confidence.intervals)
    assert any("confidență redusă" in w for w in current.warnings)


def test_one_voice_found_on_one_camera_refines_to_single(job) -> None:  # type: ignore[no-untyped-def]
    current, _ = job("cam1_mix_spk2")

    def only_one(audio: Path, *, min_speakers: int, max_speakers: int) -> list[DiarizedTurn]:
        return [DiarizedTurn("SPEAKER_00", Fraction(1), Fraction(5))]

    current.diarize(only_one)
    assert current.refined.video_mode == "SINGLE"
    assert current.ctx.setup is not None
    assert current.ctx.setup.video_mode == "SINGLE"
    assert current.ctx.setup.label == "D"
    assert any("Video corectat" in w for w in current.warnings)
    assert isinstance(current.ctx.setup.capabilities, Capabilities)


def test_a_rerun_decides_from_setup_json_not_from_its_own_refinement(job) -> None:  # type: ignore[no-untyped-def]
    current, scenario = job("cam1_mix_spk2")

    def only_one(audio: Path, *, min_speakers: int, max_speakers: int) -> list[DiarizedTurn]:
        return [DiarizedTurn("SPEAKER_00", Fraction(1), Fraction(5))]

    current.diarize(only_one)
    assert current.refined.video_mode == "SINGLE"
    current.diarize(FakeWhisperX(scenario, timeline_zero(current, scenario)))
    assert current.refined == SetupRefined()
    assert current.ctx.setup is not None
    assert current.ctx.setup.video_mode == "WIDE_ONLY"


def test_more_voices_than_speakers_keep_their_label_and_warn(job) -> None:  # type: ignore[no-untyped-def]
    current, _ = job("cam1_mix_spk1")

    def two(audio: Path, *, min_speakers: int, max_speakers: int) -> list[DiarizedTurn]:
        return [
            DiarizedTurn("SPEAKER_00", Fraction(1), Fraction(5)),
            DiarizedTurn("SPEAKER_01", Fraction(6), Fraction(8)),
        ]

    current.diarize(two)
    assert {t.speaker for t in current.speakers.turns} == {"host", "SPEAKER_01"}
    assert any("SPEAKER_01" in w for w in current.warnings)


def test_a_model_that_finds_nobody_is_reported(job) -> None:  # type: ignore[no-untyped-def]
    current, _ = job("cam1_mix_spk2")

    def nobody(audio: Path, *, min_speakers: int, max_speakers: int) -> list[DiarizedTurn]:
        return []

    current.diarize(nobody)
    assert current.speakers.turns == []
    assert any("n-a găsit pe nimeni" in w for w in current.warnings)


def test_a_mic_that_did_not_sync_is_left_out_with_a_warning(job, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    current, scenario = job("cam1_mics_spk2")
    sync = current.sync
    guest_key = next(
        k for k in sync.offsets if scenario.truth["tracks"].get(k.partition("/")[2]) == "guest"
    )
    del sync.offsets[guest_key]
    (tmp_path / "sync.json").write_text(sync.model_dump_json(), encoding="utf-8")
    current.diarize()
    assert current.speakers.strategy == "mics"
    assert {t.speaker for t in current.speakers.turns} == {"host"}
    assert any("nu e sincronizat" in w for w in current.warnings)
    assert current.refined.audio_mode == "HYBRID"


def test_a_camera_that_did_not_sync_changes_what_the_job_can_do(job, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    current, scenario = job("cam2_mix_spk2")
    assert current.ctx.setup.capabilities.switching
    sync = current.sync
    del sync.offsets["cam_guest/cam_guest.mp4"]
    (tmp_path / "sync.json").write_text(sync.model_dump_json(), encoding="utf-8")
    current.diarize(FakeWhisperX(scenario, timeline_zero(current, scenario)))
    assert not current.ctx.setup.capabilities.switching
    assert not current.ctx.setup.capabilities.split_screen
    assert any("schimbarea cadrelor oprit" in w for w in current.warnings)
    # setup.json itself stays as it was: the steps before diarize don't become stale.
    original = Setup.model_validate_json((tmp_path / "setup.json").read_text("utf-8"))
    assert original.capabilities.switching


def test_no_reference_audio_gives_an_empty_result_with_a_warning(job, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    current, _ = job("cam1_mics_spk2")
    (tmp_path / "audio.wav").unlink()
    current.diarize()
    assert current.speakers.strategy == "none"
    assert current.speakers.duration == 0
    assert any("sunet de referință" in w for w in current.warnings)


def test_files_have_rational_times_on_disk(job) -> None:  # type: ignore[no-untyped-def]
    current, _ = job("cam1_mics_spk2")
    current.diarize()
    text = (current.work_dir / "speakers.json").read_text("utf-8")
    assert '"start": "' in text
    for turn in current.speakers.turns:
        assert isinstance(turn.start, Fraction)


def test_a_mic_that_no_source_has_is_left_out_with_a_warning(job, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    current, _ = job("cam1_mics_spk2")
    setup = Setup.model_validate_json((tmp_path / "setup.json").read_text("utf-8"))
    setup.speakers[1].mic = "nowhere.wav"
    (tmp_path / "setup.json").write_text(setup.model_dump_json(), encoding="utf-8")
    current.diarize()
    assert {t.speaker for t in current.speakers.turns} == {setup.speakers[0].id}
    assert any("nu e sincronizat" in w for w in current.warnings)


# --- loading the model and caching its result ---


class NamedFake(FakeWhisperX):
    """A diarizer with a name, like the real one: only those are cached."""

    name = "fake pyannote"


def test_a_named_diarizer_is_not_run_twice_on_the_same_sound(job) -> None:  # type: ignore[no-untyped-def]
    current, scenario = job("cam1_mix_spk2")
    fake = NamedFake(scenario)
    current.diarize(fake)
    first = current.speakers
    current.diarize(fake)
    assert len(fake.calls) == 1
    assert current.speakers == first


def test_a_diarizer_without_a_name_is_never_cached(job) -> None:  # type: ignore[no-untyped-def]
    current, scenario = job("cam1_mix_spk2")
    fake = FakeWhisperX(scenario)
    current.diarize(fake)
    current.diarize(fake)
    assert len(fake.calls) == 2


def test_without_a_token_the_reason_names_it(job, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    from studio.pipeline import diarize, whisperx_backend

    monkeypatch.delenv("STUDIO_NO_MODELS")
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.setattr(whisperx_backend, "missing_reason", lambda: None)
    current, _ = job("cam1_mix_spk2")
    diarizer, reason = diarize.load_diarizer(current.ctx)
    assert diarizer is None
    assert reason is not None and "HF_TOKEN" in reason
    current.diarize("auto")
    assert any("HF_TOKEN" in warning for warning in current.warnings)


def test_tests_never_load_the_real_diarizer(job) -> None:  # type: ignore[no-untyped-def]
    from studio.pipeline import diarize

    current, _ = job("cam1_mix_spk2")
    diarizer, reason = diarize.load_diarizer(current.ctx)
    assert diarizer is None
    assert reason is not None and "STUDIO_NO_MODELS" in reason
