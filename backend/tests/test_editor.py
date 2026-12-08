"""editor_main: inputs from the job's files to cuts.json. First on hand-written files, then on the
whole synthetic matrix, compared with the ground truth instead of with sync.json.
"""

import sys
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise
from pathlib import Path

import pytest
from conftest import FIXTURES_DIR, FakeWhisperX, Scenario, timeline_zero

from studio.approvals import Approvals
from studio.config import EpisodeConfig, EpisodeSource, StudioConfig, load_episode
from studio.events import EventBus, read_events
from studio.fsutil import write_model
from studio.models import (
    ApprovalRequest,
    Capabilities,
    ClipInfo,
    ConfidenceFile,
    ConfidenceInterval,
    CutsFile,
    Inventory,
    MarkersFile,
    Setup,
    Source,
    Speaker,
    SpeakersFile,
    SpeakerTurn,
    Sync,
    TightFile,
    Transcript,
    TranscriptSegment,
    TranscriptWord,
)
from studio.orchestrator import run_single_step
from studio.pipeline.base import JobContext
from studio.pipeline.diarize import DiarizeStep
from studio.pipeline.editor import (
    EditorMainStep,
    build_coverage,
    camera_role,
    project_frame_duration,
)
from studio.pipeline.ingest import IngestStep
from studio.pipeline.setup import SetupStep, usable_cameras
from studio.pipeline.timeline import (
    check_angles,
    check_spine,
    media_resolver,
    plan_angle,
    plan_spine,
)
from studio.timeutil import is_frame_aligned, parse_time

if str(FIXTURES_DIR) not in sys.path:
    sys.path.insert(0, str(FIXTURES_DIR))

from make_fixtures import SCENARIOS

ALL_SCENARIOS = sorted(SCENARIOS)
REQUIRES = ["setup.json", "inventory.json", "sync.json", "speakers.json", "confidence.json"]
HOST = Speaker(id="host", name="Host")
GUEST = Speaker(id="guest", name="Guest")


def camera(name: str, shows: list[str], *, fps: str | None = "30", clips: int = 1) -> Source:
    files = [f"{name}{i}.mp4" for i in range(clips)]
    return Source(id=name, kind="camera", clips=files, fps=fps, shows=shows)


def clip_info(path: str, duration: str) -> ClipInfo:
    return ClipInfo(path=path, kind="video", duration=duration)


def turn(speaker: str, start: int, end: int) -> SpeakerTurn:
    return SpeakerTurn(speaker=speaker, start=Fraction(start), end=Fraction(end), source="mic")


# --- the inputs of plan_cuts ---


@pytest.mark.parametrize(
    ("shows", "speakers", "requested", "expected"),
    [
        (["host"], ["host", "guest"], None, "single"),
        (["host", "guest"], ["host", "guest"], None, "wide"),
        (["a", "b"], ["a", "b", "c"], None, "two-shot"),
        (["a", "b", "c"], ["a", "b", "c"], None, "wide"),
        (["host"], ["host"], None, "single"),
        ([], ["host", "guest"], None, "single"),
        (["host"], ["host"], "wide", "wide"),
        (["host", "guest"], ["host", "guest"], "two-shot", "two-shot"),
    ],
)
def test_camera_role(
    shows: list[str], speakers: list[str], requested: str | None, expected: str
) -> None:
    source = camera("cam", shows)
    assert camera_role(source, speakers, requested) == expected  # type: ignore[arg-type]


def test_a_camera_is_usable_only_if_it_was_placed_on_the_timeline() -> None:
    placed = camera("placed", [])
    unplaced = camera("unplaced", [])
    excluded = camera("excluded", []).model_copy(update={"excluded_reason": "fără sunet"})
    mic = Source(id="mic", kind="mic", clips=["mic.wav"])
    setup = Setup(sources=[placed, unplaced, excluded, mic])
    sync = Sync(
        offsets={"placed/placed0.mp4": "0s", "excluded/excluded0.mp4": "0s", "mic/mic.wav": "0s"}
    )
    assert usable_cameras(setup, sync) == [placed]


def test_coverage_joins_files_up_to_a_frame_apart_and_keeps_real_holes() -> None:
    source = camera("cam", [], clips=3)
    sync = Sync(
        offsets={
            "cam/cam0.mp4": "0s",
            "cam/cam1.mp4": "1001/100s",  # 10 ms after the first ends: under a frame
            "cam/cam2.mp4": "30s",
        }
    )
    clips = {name: clip_info(name, "10s") for name in ("cam0.mp4", "cam1.mp4", "cam2.mp4")}
    coverage = build_coverage([source], sync, clips, Fraction(1, 30))
    assert coverage.intervals["cam"] == [
        (Fraction(0), Fraction(2001, 100)),
        (Fraction(30), Fraction(40)),
    ]


def test_coverage_leaves_out_clips_that_did_not_sync() -> None:
    source = camera("cam", [], clips=2)
    sync = Sync(offsets={"cam/cam1.mp4": "5s"})
    clips = {name: clip_info(name, "10s") for name in ("cam0.mp4", "cam1.mp4")}
    assert build_coverage([source], sync, clips, Fraction(1, 30)).intervals["cam"] == [
        (Fraction(5), Fraction(15))
    ]


def test_the_project_takes_the_fps_of_the_reference_camera() -> None:
    cameras = [camera("a", [], fps="25"), camera("b", [], fps="30000/1001")]
    assert project_frame_duration(cameras, "b") == Fraction(1001, 30000)
    assert project_frame_duration(cameras, "mixdown") == Fraction(1, 25)


def test_without_any_fps_the_project_has_a_default() -> None:
    assert project_frame_duration([], None) == Fraction(1, 30)
    assert project_frame_duration([camera("a", [], fps=None)], "a") == Fraction(1, 30)


# --- the step, on hand-written files ---


@dataclass
class Written:
    ctx: JobContext

    @property
    def cuts(self) -> CutsFile:
        return CutsFile.model_validate_json((self.ctx.work_dir / "cuts.json").read_text("utf-8"))

    @property
    def warnings(self) -> list[str]:
        events = read_events(self.ctx.work_dir / "events.jsonl")
        return [event.message for event in events if event.type == "warning"]

    @property
    def logs(self) -> list[str]:
        events = read_events(self.ctx.work_dir / "events.jsonl")
        return [event.message for event in events if event.type == "log"]

    @property
    def tight(self) -> TightFile:
        return TightFile.model_validate_json((self.ctx.work_dir / "tight.json").read_text("utf-8"))

    @property
    def markers(self) -> MarkersFile:
        path = self.ctx.work_dir / "markers.json"
        return MarkersFile.model_validate_json(path.read_text("utf-8"))


def run_step(
    work_dir: Path,
    *,
    sources: list[Source],
    offsets: dict[str, str],
    durations: dict[str, str],
    turns: list[SpeakerTurn],
    duration: Fraction,
    confidence: list[ConfidenceInterval] | None = None,
    capabilities: Capabilities | None = None,
    episode: EpisodeConfig | None = None,
    transcript: Transcript | None = None,
    config: StudioConfig | None = None,
) -> Written:
    setup = Setup(
        sources=sources,
        speakers=[HOST, GUEST],
        capabilities=capabilities or Capabilities(),
    )
    write_model(work_dir / "setup.json", setup)
    write_model(work_dir / "sync.json", Sync(offsets=offsets))
    clips = [clip_info(path, value) for path, value in durations.items()]
    write_model(work_dir / "inventory.json", Inventory(clips=clips))
    write_model(
        work_dir / "speakers.json", SpeakersFile(strategy="mics", duration=duration, turns=turns)
    )
    write_model(work_dir / "confidence.json", ConfidenceFile(intervals=confidence or []))
    if transcript is not None:
        write_model(work_dir / "transcript.json", transcript)
    bus = EventBus.for_file("ep", work_dir / "events.jsonl")
    config = config or StudioConfig()
    ctx = JobContext(
        job_id="ep",
        work_dir=work_dir,
        source=work_dir,
        episode=episode or EpisodeConfig(),
        config=config,
        emit=bus.emit,
        ask=Approvals(work_dir, bus, config, yes=True).ask,
    )
    run_single_step(ctx, [EditorMainStep(REQUIRES)], "editor_main", force=True)
    return Written(ctx)


TWO_CAMERAS = {
    "sources": [camera("cam_host", ["host"]), camera("cam_guest", ["guest"])],
    "offsets": {"cam_host/cam_host0.mp4": "0s", "cam_guest/cam_guest0.mp4": "0s"},
    "durations": {"cam_host0.mp4": "20s", "cam_guest0.mp4": "20s"},
}


def test_the_cuts_follow_the_speakers_and_are_rational_on_disk(tmp_path: Path) -> None:
    job = run_step(
        tmp_path,
        **TWO_CAMERAS,
        turns=[turn("host", 0, 10), turn("guest", 10, 20)],
        duration=Fraction(20),
    )
    cuts = job.cuts
    assert [cut.angle for cut in cuts.cuts] == ["cam_host", "cam_guest"]
    assert cuts.frame_duration == Fraction(1, 30)
    assert cuts.duration == 20
    text = (tmp_path / "cuts.json").read_text("utf-8")
    assert '"frame_duration": "1/30s"' in text
    assert '"duration": "20s"' in text
    assert job.warnings == []


def test_low_confidence_reaches_the_cuts(tmp_path: Path) -> None:
    wide = camera("wide", ["host", "guest"])
    job = run_step(
        tmp_path,
        sources=[*TWO_CAMERAS["sources"], wide],
        offsets={**TWO_CAMERAS["offsets"], "wide/wide0.mp4": "0s"},
        durations={**TWO_CAMERAS["durations"], "wide0.mp4": "20s"},
        turns=[turn("host", 0, 20)],
        duration=Fraction(20),
        confidence=[ConfidenceInterval(start=Fraction(5), end=Fraction(10), confidence=0.3)],
    )
    shot = next(cut for cut in job.cuts.cuts if cut.reason == "low_confidence")
    assert (shot.angle, shot.start, shot.end, shot.review) == ("wide", 5, 10, True)


def test_a_role_from_episode_toml_counts(tmp_path: Path) -> None:
    """The only thing telling this camera is a wide: it stands in for a long pause."""
    episode = EpisodeConfig(sources={"cam_guest": EpisodeSource(role="wide")})
    job = run_step(
        tmp_path,
        **TWO_CAMERAS,
        turns=[turn("host", 0, 5), turn("host", 15, 20)],
        duration=Fraction(20),
        episode=episode,
    )
    assert [cut.angle for cut in job.cuts.cuts] == ["cam_host", "cam_guest", "cam_host"]


def test_time_without_image_is_a_cut_without_an_angle_and_a_warning(tmp_path: Path) -> None:
    job = run_step(
        tmp_path,
        sources=[camera("cam", ["host"], clips=2)],
        offsets={"cam/cam0.mp4": "0s", "cam/cam1.mp4": "90s"},
        durations={"cam0.mp4": "30s", "cam1.mp4": "30s"},
        turns=[turn("host", 0, 120)],
        duration=Fraction(120),
    )
    holes = [cut for cut in job.cuts.cuts if cut.angle is None]
    assert [(cut.start, cut.end, cut.reason) for cut in holes] == [(30, 90, "no_coverage")]
    assert job.warnings == ["Nicio cameră n-are imagine în: 00:30–01:30."]


def test_sound_without_any_camera_is_said_once(tmp_path: Path) -> None:
    job = run_step(
        tmp_path,
        sources=[Source(id="mic", kind="mic", clips=["mic.wav"])],
        offsets={"mic/mic.wav": "0s"},
        durations={"mic.wav": "20s"},
        turns=[turn("host", 0, 20)],
        duration=Fraction(20),
    )
    assert [cut.angle for cut in job.cuts.cuts] == [None]
    assert job.warnings == ["Nicio cameră utilizabilă: proiectul n-are imagine."]


def test_without_a_sound_the_project_lasts_as_long_as_the_image(tmp_path: Path) -> None:
    job = run_step(
        tmp_path,
        sources=[camera("cam", ["host"])],
        offsets={"cam/cam0.mp4": "2s"},
        durations={"cam0.mp4": "10s"},
        turns=[],
        duration=Fraction(0),
    )
    assert job.cuts.duration == 12


def test_an_empty_job_writes_an_empty_file_quietly(tmp_path: Path) -> None:
    job = run_step(tmp_path, sources=[], offsets={}, durations={}, turns=[], duration=Fraction(0))
    assert job.cuts.cuts == []
    assert job.cuts.duration == 0
    assert job.warnings == []


def test_virtual_angles_without_faces_are_not_invented(tmp_path: Path) -> None:
    job = run_step(
        tmp_path,
        sources=[camera("wide", ["host", "guest"])],
        offsets={"wide/wide0.mp4": "0s"},
        durations={"wide0.mp4": "20s"},
        turns=[turn("host", 0, 10), turn("guest", 10, 20)],
        duration=Fraction(20),
        capabilities=Capabilities(switching=True, virtual_angles=True, vision=True),
    )
    assert [cut.angle for cut in job.cuts.cuts] == ["wide"]
    assert any("Unghiurile virtuale" in warning for warning in job.warnings)


# --- the whole matrix ---


@dataclass
class Edited:
    scenario: Scenario
    work_dir: Path
    setup: Setup
    sync: Sync
    cuts: CutsFile
    zero: Fraction


def transcript_of(scenario: Scenario, zero: Fraction) -> Transcript:
    """Words of 0.4 s with 0.1 s between them over every stretch of speech in the schedule."""
    segments = []
    for item in scenario.truth["schedule"]:
        start = parse_time(item["start"]) - zero
        end = parse_time(item["end"]) - zero
        words = []
        position = max(start, Fraction(0))
        while position + Fraction(2, 5) <= end:
            words.append(
                TranscriptWord(
                    text="cuvânt", start=position, end=position + Fraction(2, 5), score=0.9
                )
            )
            position += Fraction(1, 2)
        if words:
            text = " ".join(word.text for word in words)
            segments.append(
                TranscriptSegment(start=words[0].start, end=words[-1].end, text=text, words=words)
            )
    return Transcript(language="ro", model="test", segments=segments)


def run_matrix_job(scenario: Scenario, work_dir: Path, *, with_model: bool) -> Edited:
    bus = EventBus.for_file(scenario.name, work_dir / "events.jsonl")
    config = StudioConfig()
    approvals = Approvals(work_dir, bus, config, yes=True)
    fake = FakeWhisperX(scenario)
    names = {label: name for name, label in fake.labels.items()}

    def ask(agent: str, request: ApprovalRequest) -> str:
        """The voices are named as they are in the schedule; the rest as with --yes."""
        label = request.id.removeprefix("mapping.diarize.")
        values = [option.value for option in request.options]
        if names.get(label) in values:
            return names[label]
        return approvals.ask(agent, request)  # type: ignore[arg-type]

    ctx = JobContext(
        job_id=scenario.name,
        work_dir=work_dir,
        source=scenario.episode,
        episode=load_episode(scenario.episode),
        config=config,
        emit=bus.emit,
        ask=ask,
    )
    before = [SetupStep(), IngestStep()]
    run_single_step(ctx, before, "setup")
    run_single_step(ctx, before, "ingest")
    sync = Sync.model_validate_json((work_dir / "sync.json").read_text("utf-8"))
    zero = timeline_zero(sync, scenario) if sync.offsets else Fraction(0)
    fake.zero = zero
    run_single_step(ctx, [DiarizeStep(["sync.json"], fake if with_model else None)], "diarize")
    write_model(work_dir / "transcript.json", transcript_of(scenario, zero))
    run_single_step(ctx, [EditorMainStep(REQUIRES)], "editor_main")
    assert ctx.setup is not None
    return Edited(
        scenario,
        work_dir,
        ctx.setup,
        sync,
        CutsFile.model_validate_json((work_dir / "cuts.json").read_text("utf-8")),
        zero,
    )


@pytest.fixture(scope="session")
def edited(
    make_scenario: Callable[[str], Scenario], tmp_path_factory: pytest.TempPathFactory
) -> Callable[[str], Edited]:
    cache: dict[str, Edited] = {}

    def run(name: str) -> Edited:
        if name not in cache:
            work_dir = tmp_path_factory.mktemp(f"edit_{name}")
            cache[name] = run_matrix_job(make_scenario(name), work_dir, with_model=True)
        return cache[name]

    return run


def image_in_truth(result: Edited, source: str) -> list[tuple[Fraction, Fraction]]:
    """Where a camera has image according to how the fixture was made, on the reference timeline."""
    spans = []
    for clip in result.scenario.truth["sources"][source]["clips"]:
        info = result.scenario.truth["clips"][clip]
        start = parse_time(info["offset"]) - result.zero
        spans.append((start, start + parse_time(info["duration"])))
    return sorted(spans)


def is_inside(start: Fraction, end: Fraction, spans: list, tolerance: Fraction) -> bool:
    """Inside the spans, taking files that follow each other as continuous."""
    position = start
    for span_start, span_end in spans:
        if span_start - tolerance <= position < span_end + tolerance:
            position = max(position, span_end)
    return position + tolerance >= end


@pytest.mark.parametrize("name", ALL_SCENARIOS)
def test_the_cuts_cover_the_project_on_frame_boundaries(
    name: str, edited: Callable[[str], Edited]
) -> None:
    result = edited(name)
    cuts, fd = result.cuts.cuts, result.cuts.frame_duration
    assert cuts, "every scenario has sound or image"
    assert cuts[0].start == 0
    assert cuts[-1].end == result.cuts.duration
    for earlier, later in pairwise(cuts):
        assert earlier.end == later.start
        assert earlier.angle != later.angle
    for cut in cuts:
        assert is_frame_aligned(cut.start, fd), cut
        assert is_frame_aligned(cut.end, fd), cut
        assert cut.end > cut.start


@pytest.mark.parametrize("name", ALL_SCENARIOS)
def test_no_cut_shows_a_camera_without_image(name: str, edited: Callable[[str], Edited]) -> None:
    """Against the ground truth: sync.json could be wrong in the same way as the coverage."""
    result = edited(name)
    # Sync is good to a frame, and a drifting camera slips by more over its length.
    tolerance = 3 * result.cuts.frame_duration
    usable = {source.id for source in usable_cameras(result.setup, result.sync)}
    for cut in result.cuts.cuts:
        if cut.angle is None:
            continue
        assert cut.angle in usable, cut
        spans = image_in_truth(result, cut.angle)
        assert is_inside(cut.start, cut.end, spans, tolerance), (cut, spans)


@pytest.mark.parametrize("name", ALL_SCENARIOS)
def test_a_shot_under_the_minimum_only_where_the_image_forces_it(
    name: str, edited: Callable[[str], Edited]
) -> None:
    result = edited(name)
    clips = {
        clip.path: clip
        for clip in Inventory.model_validate_json(
            (result.work_dir / "inventory.json").read_text("utf-8")
        ).clips
    }
    cameras = usable_cameras(result.setup, result.sync)
    coverage = build_coverage(cameras, result.sync, clips, result.cuts.frame_duration)
    minimum = Fraction(str(StudioConfig().edit.min_shot))
    cuts = result.cuts.cuts
    fd = result.cuts.frame_duration
    for index, cut in enumerate(cuts):
        if cut.end - cut.start >= minimum or len(cuts) == 1:
            continue
        neighbors = [cuts[i] for i in (index - 1, index + 1) if 0 <= i < len(cuts)]
        # Compared half a frame inside the shot: its boundaries have been snapped.
        assert not any(
            coverage.covers(other.angle, cut.start + fd / 2, cut.end - fd / 2)
            for other in neighbors
        ), (cut, neighbors)


@pytest.mark.parametrize("name", ALL_SCENARIOS)
def test_a_long_solo_turn_is_on_the_speakers_camera(
    name: str, edited: Callable[[str], Edited]
) -> None:
    result = edited(name)
    truth = result.scenario.truth
    dedicated = {
        source.shows[0]: source.id
        for source in usable_cameras(result.setup, result.sync)
        if truth["sources"][source.id]["role"] == "single" and len(source.shows) == 1
    }
    low = result.cuts.cuts and any(cut.review for cut in result.cuts.cuts)
    if low or not dedicated:
        pytest.skip("no dedicated camera, or nothing here can be trusted")
    schedule = truth["schedule"]
    checked = 0
    for item in schedule:
        start = parse_time(item["start"]) - result.zero
        end = parse_time(item["end"]) - result.zero
        others = [
            other
            for other in schedule
            if other is not item
            and parse_time(other["start"]) - result.zero < end
            and parse_time(other["end"]) - result.zero > start
        ]
        camera_id = dedicated.get(item["speaker"])
        middle = (start + end) / 2
        if camera_id is None or others or end - start < 4 or not 0 < middle < result.cuts.duration:
            continue
        if not is_inside(middle - 1, middle + 1, image_in_truth(result, camera_id), Fraction(0)):
            continue
        shot = next(cut for cut in result.cuts.cuts if cut.start <= middle < cut.end)
        assert shot.angle == camera_id or shot.reason == "variation", (item, shot)
        checked += 1
    if name == "cam2_dedicated_mix_spk2":
        assert checked > 0, "the check must really run on the plain dedicated setup"


def test_a_camera_that_stops_is_replaced_after_it_stops(edited: Callable[[str], Edited]) -> None:
    result = edited("camera_stops_early")
    stop = image_in_truth(result, "cam_guest")[-1][1]
    tolerance = 3 * result.cuts.frame_duration
    late = [cut for cut in result.cuts.cuts if cut.end > stop + tolerance]
    assert late
    assert all(cut.angle != "cam_guest" for cut in late)


def test_too_many_voices_go_to_the_wide_for_checking(edited: Callable[[str], Edited]) -> None:
    assert any(cut.review for cut in edited("five_speakers").cuts.cuts)


def test_without_the_model_a_shared_sound_gives_one_general_shot(
    make_scenario: Callable[[str], Scenario], tmp_path: Path
) -> None:
    result = run_matrix_job(make_scenario("cam2_mix_spk2"), tmp_path, with_model=False)
    assert [cut.angle for cut in result.cuts.cuts] == ["cam_wide"]


# --- the tight project and the markers (EDIT_RULES §4, §5) ---


def said(*items: tuple[str, float, float] | tuple[str, float, float, float | None]) -> Transcript:
    words = [
        TranscriptWord(
            text=item[0],
            start=Fraction(str(item[1])),
            end=Fraction(str(item[2])),
            score=item[3] if len(item) > 3 else 0.9,  # type: ignore[misc]
        )
        for item in items
    ]
    segment = TranscriptSegment(
        start=words[0].start, end=words[-1].end, text=" ".join(w.text for w in words), words=words
    )
    return Transcript(language="ro", model="test", segments=[segment])


def diarized(speaker: str, start: int, end: int) -> SpeakerTurn:
    return SpeakerTurn(
        speaker=speaker, start=Fraction(start), end=Fraction(end), source="diarization"
    )


DIARIZED = [diarized("host", 0, 10), diarized("guest", 10, 20)]


def test_the_step_writes_the_tight_project_and_the_markers(tmp_path: Path) -> None:
    transcript = said(
        ("Bună", 0, 1), ("ziua,", 1, 2), ("deci", 5, 6), ("ăă", 6.5, 7), ("gata", 10, 20)
    )
    job = run_step(
        tmp_path, **TWO_CAMERAS, turns=DIARIZED, duration=Fraction(20), transcript=transcript
    )
    tight = job.tight
    assert tight.source_duration == Fraction(20)
    removed = sum((b - a for a, b in tight.removed), Fraction(0))
    assert tight.duration == Fraction(20) - removed and removed > 4
    assert {cut.angle for cut in tight.cuts} == {"cam_host", "cam_guest"}
    kinds = [(m.kind, m.note) for m in job.markers.markers]
    assert kinds == [
        ("pause", "Pauză 3,0 s"),
        ("filler", "deci"),
        ("filler", "ăă"),
        ("pause", "Pauză 3,0 s"),
    ]
    assert any(message.startswith("Tight: 00:1") for message in job.logs)
    assert "Marcaje: 0 verifică, 2 filler, 2 pauză" in job.logs
    assert job.warnings == []


def test_without_a_transcript_the_tight_project_is_the_main_one(tmp_path: Path) -> None:
    job = run_step(tmp_path, **TWO_CAMERAS, turns=DIARIZED, duration=Fraction(20))
    assert [(c.angle, c.start, c.end) for c in job.tight.cuts] == [
        (c.angle, c.start, c.end) for c in job.cuts.cuts
    ]
    assert job.tight.removed == [] and job.markers.markers == []
    assert "Fără transcript: proiectul tight nu taie nimic." in job.logs
    assert job.warnings == []


def test_a_transcript_without_words_is_a_warning(tmp_path: Path) -> None:
    empty = Transcript(language="ro", model="test")
    job = run_step(tmp_path, **TWO_CAMERAS, turns=DIARIZED, duration=Fraction(20), transcript=empty)
    assert any("n-are cuvinte" in message for message in job.warnings)


def test_a_pause_next_to_a_guessed_word_is_kept_and_marked(tmp_path: Path) -> None:
    transcript = said(("a", 0, 1), ("b", 4, 5, None), ("c", 5, 20))
    job = run_step(
        tmp_path, **TWO_CAMERAS, turns=DIARIZED, duration=Fraction(20), transcript=transcript
    )
    assert job.tight.removed == []
    first = job.markers.markers[0]
    assert (first.kind, first.start) == ("check", Fraction(1))
    assert any("timp ghicit" in message for message in job.warnings)


def test_the_microphones_keep_what_they_hear(tmp_path: Path) -> None:
    transcript = said(("a", 0, 1), ("b", 9, 20))
    heard = [turn("host", 0, 9), turn("guest", 9, 20)]  # mic turns: someone is heard throughout
    job = run_step(
        tmp_path, **TWO_CAMERAS, turns=heard, duration=Fraction(20), transcript=transcript
    )
    assert job.tight.removed == []


def test_new_jumpcut_settings_change_the_fingerprint() -> None:
    step = EditorMainStep(REQUIRES)

    def fingerprint(config: StudioConfig) -> str:
        ctx = JobContext("ep", Path("."), Path("."), EpisodeConfig(), config, None, None)  # type: ignore[arg-type]
        return step.fingerprint(ctx)

    changed = StudioConfig()
    changed.jumpcut.max_pause = 0.8
    words = StudioConfig()
    words.extras.marker_words = ["deci"]
    assert len({fingerprint(StudioConfig()), fingerprint(changed), fingerprint(words)}) == 3


def test_the_tight_project_keeps_every_rule_on_the_matrix(
    edited: Callable[[str], Edited],
) -> None:
    for name in ALL_SCENARIOS:
        result = edited(name)
        tight = TightFile.model_validate_json((result.work_dir / "tight.json").read_text("utf-8"))
        markers = MarkersFile.model_validate_json(
            (result.work_dir / "markers.json").read_text("utf-8")
        )
        words = [
            (w.start, w.end)
            for segment in transcript_of(result.scenario, result.zero).segments
            for w in segment.words
        ]
        fd = result.cuts.frame_duration
        removed = sum((b - a for a, b in tight.removed), Fraction(0))
        assert tight.source_duration == result.cuts.duration, name
        assert tight.duration == result.cuts.duration - removed, name
        for a, b in tight.removed:
            assert all(b <= start or a >= end for start, end in words), (name, a, b)
            assert is_frame_aligned(a, fd) and (
                is_frame_aligned(b, fd) or b == tight.source_duration
            )
        for piece in tight.cuts:
            assert any(c.start <= piece.start and piece.end <= c.end for c in result.cuts.cuts), (
                name,
                piece,
            )
        assert all(is_frame_aligned(m.start, fd) for m in markers.markers), name


@pytest.mark.parametrize("name", ALL_SCENARIOS)
def test_the_timeline_for_the_fcpxml_passes_its_checks_on_the_matrix(
    name: str, edited: Callable[[str], Edited]
) -> None:
    """Angles from sync.json and spines from cuts.json/tight.json: on frames, contiguous, and
    never on an angle where the planned files have no image."""
    result = edited(name)
    fd = result.cuts.frame_duration
    inventory = Inventory.model_validate_json(
        (result.work_dir / "inventory.json").read_text("utf-8")
    )
    clips = {info.path: info for info in inventory.clips}
    resolve = media_resolver(str(result.scenario.episode), str(result.work_dir), result.sync)
    angles = {
        source.id: plan_angle(source, result.sync, clips, resolve, fd)
        for source in usable_cameras(result.setup, result.sync)
    }
    assert check_angles(angles, fd) == [], name
    for item in (item for items in angles.values() for item in items):
        assert abs(item.sync_error) <= fd / 2, (name, item)
        assert item.padded <= fd, (name, item)
        assert item.media.startswith("/"), (name, item)
    tight = TightFile.model_validate_json((result.work_dir / "tight.json").read_text("utf-8"))
    for cuts, duration in [
        (result.cuts.cuts, result.cuts.duration),
        (tight.cuts, tight.duration),
    ]:
        spine = plan_spine(cuts, fd)
        end = spine[-1].end if spine else Fraction(0)
        assert duration - fd < end <= duration, name
        assert check_spine(spine, angles, fd, end) == [], name
