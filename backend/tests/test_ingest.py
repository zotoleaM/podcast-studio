"""setup + ingest on real files: the synthetic matrix from docs/SETUP_DETECTION.md §8."""

import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import pytest
from conftest import FIXTURES_DIR, Scenario

from studio import media
from studio.approvals import Approvals
from studio.config import EpisodeConfig, StudioConfig, load_episode
from studio.events import EventBus, read_events
from studio.models import Setup, Sync
from studio.orchestrator import run_single_step
from studio.pipeline.base import JobContext
from studio.pipeline.ingest import IngestStep
from studio.pipeline.setup import SetupStep
from studio.timeutil import parse_time

if str(FIXTURES_DIR) not in sys.path:
    sys.path.insert(0, str(FIXTURES_DIR))

from make_fixtures import SCENARIOS

ALL_SCENARIOS = sorted(SCENARIOS)
# The message each warning code leaves in the event log.
WARNING_TEXT = {
    "CAMERA_EXCLUDED": "exclud",
    "COVERAGE_GAP": "n-are imagine",
    "VFR_COPY": "copie CFR",
    "DRIFT": "drift",
    "FPS_MISMATCH": "fps diferit",
    "LOW_RES_WIDE_CROP": "crop virtual",
    "TOO_MANY_SPEAKERS": "vorbitori pe un singur sunet",
    "TIMECODE_MISMATCH": "nu se potrivește cu sunetul",
}


@dataclass
class Result:
    scenario: Scenario
    setup: Setup
    sync: Sync
    work_dir: Path
    warnings: list[str]


@pytest.fixture(scope="session")
def ingested(
    make_scenario: Callable[[str], Scenario], tmp_path_factory: pytest.TempPathFactory
) -> Callable[[str], Result]:
    cache: dict[str, Result] = {}

    def run(name: str) -> Result:
        if name in cache:
            return cache[name]
        scenario = make_scenario(name)
        work_dir = tmp_path_factory.mktemp(name)
        bus = EventBus.for_file(name, work_dir / "events.jsonl")
        config = StudioConfig()
        ctx = JobContext(
            job_id=name,
            work_dir=work_dir,
            source=scenario.episode,
            episode=load_episode(scenario.episode),
            config=config,
            emit=bus.emit,
            ask=Approvals(work_dir, bus, config, yes=True).ask,
        )
        steps = [SetupStep(), IngestStep()]
        run_single_step(ctx, steps, "setup")
        run_single_step(ctx, steps, "ingest")
        events = read_events(work_dir / "events.jsonl")
        cache[name] = Result(
            scenario,
            Setup.model_validate_json((work_dir / "setup.json").read_text("utf-8")),
            Sync.model_validate_json((work_dir / "sync.json").read_text("utf-8")),
            work_dir,
            [event.message for event in events if event.type == "warning"],
        )
        return cache[name]

    return run


def offset_by_clip(result: Result) -> dict[str, Fraction]:
    return {key.partition("/")[2]: parse_time(value) for key, value in result.sync.offsets.items()}


def frame_of(result: Result, clip: str) -> Fraction:
    fps = result.scenario.truth["clips"][clip].get("fps")
    return 1 / Fraction(fps) if fps else Fraction(1, 30)


def excluded_clips(result: Result) -> set[str]:
    return {key.partition("/")[2] for key in result.sync.excluded}


@pytest.mark.parametrize("name", ALL_SCENARIOS)
def test_modes_match_the_truth(name: str, ingested: Callable[[str], Result]) -> None:
    result = ingested(name)
    expected = result.scenario.truth["expected"]
    assert result.setup.audio_mode == expected["audio_mode"]
    assert result.setup.video_mode == expected["video_mode"]
    assert result.setup.label == expected["label"]


@pytest.mark.parametrize("name", ALL_SCENARIOS)
def test_grouping_matches_the_truth(name: str, ingested: Callable[[str], Result]) -> None:
    result = ingested(name)
    truth = {
        source_id: sorted(source["clips"])
        for source_id, source in result.scenario.truth["sources"].items()
    }
    found = {source.id: sorted(source.clips) for source in result.setup.sources}
    assert found == truth


@pytest.mark.parametrize("name", ALL_SCENARIOS)
def test_offsets_are_under_one_frame(name: str, ingested: Callable[[str], Result]) -> None:
    """Compared as differences, because the timeline's zero is the start of the reference."""
    result = ingested(name)
    truth = result.scenario.truth["clips"]
    offsets = offset_by_clip(result)
    expected_excluded = set(result.scenario.truth["expected"].get("excluded", []))
    assert set(offsets) == set(truth) - expected_excluded - excluded_clips(result)
    if not offsets:
        return
    anchor = min(offsets)
    shift = offsets[anchor] - parse_time(truth[anchor]["offset"])
    for clip, offset in offsets.items():
        error = abs(offset - shift - parse_time(truth[clip]["offset"]))
        assert error < frame_of(result, clip), (clip, float(error))


@pytest.mark.parametrize("name", ALL_SCENARIOS)
def test_expected_warnings_are_given(name: str, ingested: Callable[[str], Result]) -> None:
    result = ingested(name)
    joined = "\n".join(result.warnings)
    for code in result.scenario.truth["expected"]["warnings"]:
        assert WARNING_TEXT[code] in joined, (code, result.warnings)


@pytest.mark.parametrize("name", ALL_SCENARIOS)
def test_no_unexpected_warnings(name: str, ingested: Callable[[str], Result]) -> None:
    result = ingested(name)
    expected = set(result.scenario.truth["expected"]["warnings"])
    for code, text in WARNING_TEXT.items():
        # A partial setup also crops from the wide for whoever has no camera.
        low_res_partial = code == "LOW_RES_WIDE_CROP" and result.setup.video_mode == "PARTIAL"
        if code not in expected and not low_res_partial:
            assert not any(text in message for message in result.warnings), (code, result.warnings)


@pytest.mark.parametrize("name", ALL_SCENARIOS)
def test_reference_audio_is_a_valid_mono_16k_wav(
    name: str, ingested: Callable[[str], Result]
) -> None:
    result = ingested(name)
    info = media.probe(result.work_dir / "audio.wav", result.work_dir)
    assert info is not None
    assert info.channels == 1
    assert info.sample_rate == 16000


@pytest.mark.parametrize("name", ALL_SCENARIOS)
def test_reference_kind_matches_the_truth(name: str, ingested: Callable[[str], Result]) -> None:
    result = ingested(name)
    expected = result.scenario.truth["expected"]["reference_kind"]
    reference = result.setup.reference_audio
    source = next((s for s in result.setup.sources if s.id == reference), None)
    if reference == "mixdown":
        assert expected == "mic"
    elif expected == "mic":
        # a single file with one channel per speaker is a mixdown of microphones in one file
        assert source is not None and source.kind in ("mic", "recorder")
    else:
        assert source is not None and source.kind == expected


def test_drift_is_measured(ingested: Callable[[str], Result]) -> None:
    result = ingested("drift")
    expected = result.scenario.truth["expected"]["drift_frames"]["cam_guest"]
    assert result.sync.drift_frames["cam_guest"] == pytest.approx(expected, abs=0.5)


def test_no_drift_without_a_clock_difference(ingested: Callable[[str], Result]) -> None:
    result = ingested("cam2_mix_spk2")
    assert all(abs(frames) < 0.5 for frames in result.sync.drift_frames.values())


def test_vfr_gets_a_cfr_copy(ingested: Callable[[str], Result]) -> None:
    result = ingested("vfr_clip")
    assert len(result.sync.cfr_copies) == 1
    relative = next(iter(result.sync.cfr_copies.values()))
    info = media.probe(result.work_dir / relative, result.work_dir)
    assert info is not None
    assert info.vfr is False


def test_a_regular_clip_with_differing_rates_gets_no_copy(
    ingested: Callable[[str], Result],
) -> None:
    result = ingested("cfr_rounded_rates")
    assert result.sync.cfr_copies == {}
    assert not any(source.vfr for source in result.setup.sources)
    assert not (result.work_dir / "media").exists()


def test_camera_without_audio_is_excluded_in_sync_too(ingested: Callable[[str], Result]) -> None:
    result = ingested("camera_no_audio")
    assert any(key.startswith("cam_guest/") for key in result.sync.excluded)


def test_manual_offset_is_used_exactly(ingested: Callable[[str], Result]) -> None:
    result = ingested("camera_no_audio_manual")
    assert "manual" in result.sync.clip_methods.values()
    assert result.sync.method == "manual"


def test_timecode_is_used_when_it_agrees_with_the_sound(ingested: Callable[[str], Result]) -> None:
    result = ingested("timecode_ok")
    assert result.sync.method == "timecode"


def test_sound_wins_when_timecode_disagrees(ingested: Callable[[str], Result]) -> None:
    result = ingested("timecode_wrong")
    assert result.sync.method == "audio"


def test_a_split_camera_is_synced_clip_by_clip(ingested: Callable[[str], Result]) -> None:
    result = ingested("split_gap")
    gaps = result.sync.coverage_gaps
    assert any(
        parse_time(gap.end) - parse_time(gap.start) >= 2
        for source in gaps.values()
        for gap in source
    )


def test_a_join_in_the_reference_is_placed_by_its_sound(ingested: Callable[[str], Result]) -> None:
    """creation_time shows the two files back to back; the sound finds the 0.25 s between them."""
    result = ingested("split_hidden_gap")
    assert result.setup.reference_audio == "cam_wide"
    offsets = offset_by_clip(result)
    found = offsets["C0002.MP4"] - offsets["C0001.MP4"]
    assert abs(found - Fraction(57, 4)) < Fraction(1, 30)  # 14 s of file + 0.25 s
    assert not any("aproximativ" in warning for warning in result.warnings)


def test_a_join_nobody_else_hears_is_placed_by_the_file_time_with_a_warning(
    make_scenario: Callable[[str], Scenario], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from studio.pipeline import ingest

    monkeypatch.setattr(ingest._Ingest, "_measured_step", lambda *_: None)
    scenario = make_scenario("split_hidden_gap")
    bus = EventBus.for_file("split_hidden_gap", tmp_path / "events.jsonl")
    config = StudioConfig()
    ctx = JobContext(
        job_id="split_hidden_gap",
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
    warnings = [e.message for e in read_events(tmp_path / "events.jsonl") if e.type == "warning"]
    assert any("C0002.MP4" in w and "aproximativă" in w for w in warnings)
    sync = Sync.model_validate_json((tmp_path / "sync.json").read_text("utf-8"))
    assert {key.partition("/")[2] for key in sync.offsets} >= {"C0001.MP4", "C0002.MP4"}


def test_the_camera_that_stops_early_has_its_gap_recorded(
    ingested: Callable[[str], Result],
) -> None:
    result = ingested("camera_stops_early")
    guest_gaps = result.sync.coverage_gaps["cam_guest"]
    last = guest_gaps[-1]
    assert parse_time(last.end) - parse_time(last.start) == pytest.approx(10, abs=0.5)


def test_a_late_start_is_recorded_but_not_warned_about(ingested: Callable[[str], Result]) -> None:
    result = ingested("big_offset")
    assert not any("n-are imagine" in message for message in result.warnings)


def test_stereo_with_two_mics_is_asked_about(ingested: Callable[[str], Result]) -> None:
    result = ingested("stereo_two_mics")
    answers = json.loads((result.work_dir / "answers.json").read_text("utf-8"))
    assert any(key.startswith("setup.channels.") for key in answers)
    assert result.setup.audio_mode == "MIX"


def test_stereo_dual_mono_is_not_asked_about(ingested: Callable[[str], Result]) -> None:
    result = ingested("stereo_dual_mono")
    answers = (result.work_dir / "answers.json").read_text(encoding="utf-8")
    assert "setup.channels" not in answers


@pytest.mark.parametrize(
    "name",
    ["cam2_mix_spk2", "cam2_mics_spk2", "cam2_multichannel_spk2", "split_files", "timecode_wrong"],
)
def test_without_episode_toml_the_defaults_still_sync(
    name: str, make_scenario: Callable[[str], Scenario], tmp_path: Path
) -> None:
    """No names, no roles: everything comes from the files and from --yes."""
    scenario = make_scenario(name)
    bus = EventBus.for_file(name, tmp_path / "events.jsonl")
    config = StudioConfig()
    ctx = JobContext(
        job_id=name,
        work_dir=tmp_path,
        source=scenario.episode,
        episode=EpisodeConfig(),
        config=config,
        emit=bus.emit,
        ask=Approvals(tmp_path, bus, config, yes=True).ask,
    )
    steps = [SetupStep(), IngestStep()]
    run_single_step(ctx, steps, "setup")
    run_single_step(ctx, steps, "ingest")
    setup = Setup.model_validate_json((tmp_path / "setup.json").read_text("utf-8"))
    sync = Sync.model_validate_json((tmp_path / "sync.json").read_text("utf-8"))
    truth = scenario.truth
    assert setup.audio_mode == truth["expected"]["audio_mode"]
    assert sorted(sorted(source.clips) for source in setup.sources) == sorted(
        sorted(source["clips"]) for source in truth["sources"].values()
    )
    offsets = {key.partition("/")[2]: parse_time(value) for key, value in sync.offsets.items()}
    assert set(offsets) == set(truth["clips"])
    anchor = min(offsets)
    shift = offsets[anchor] - parse_time(truth["clips"][anchor]["offset"])
    for clip, offset in offsets.items():
        assert abs(offset - shift - parse_time(truth["clips"][clip]["offset"])) < Fraction(1, 30)


def test_the_reference_is_the_camera_with_the_good_sound(
    ingested: Callable[[str], Result],
) -> None:
    result = ingested("reference_choice")
    assert result.setup.reference_audio == "cam_clean"
    choice = result.setup.reference_choice
    assert choice is not None
    scores = {score.source: score for score in choice.scores}
    assert set(scores) == {"cam_noisy", "cam_clipped", "cam_close", "cam_clean"}
    assert scores["cam_noisy"].snr_db < scores["cam_clean"].snr_db - 10
    assert scores["cam_clipped"].clipping_percent > 0.5
    assert scores["cam_close"].balance_db > scores["cam_clean"].balance_db + 5
    assert "apropiate" not in choice.reason
