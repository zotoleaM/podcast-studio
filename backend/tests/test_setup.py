"""Grouping and classification on made-up clips, so the whole matrix from §8 runs without media.

The same step on real files is in test_ingest.py, over the generated scenarios.
"""

from itertools import product
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from studio import media
from studio.config import EpisodeConfig, EpisodeSource, EpisodeSpeaker, StudioConfig
from studio.models import ApprovalRequest, AudioMeasure, ClipInfo, Inventory, Setup, Source
from studio.pipeline.audio_quality import measure_audio, score_reference
from studio.pipeline.setup import (
    build_inventory,
    classify_audio,
    classify_video,
    detect_setup,
    group_clips,
    mode_label,
)


def best_answer(request: ApprovalRequest) -> str:
    """What --yes does: the highest-confidence option."""
    return max(request.options, key=lambda option: option.confidence).value


def video(
    path: str,
    *,
    duration: str = "600s",
    created: str | None = "2026-01-01T10:00:00Z",
    device: str | None = "CamModel",
    has_audio: bool = True,
    channels: int = 1,
    independent: bool | None = None,
    fps: str = "30/1",
    width: int = 3840,
    height: int = 2160,
    timecode: str | None = None,
    vfr: bool = False,
) -> ClipInfo:
    return ClipInfo(
        path=path,
        kind="video",
        duration=duration,
        creation_time=created,
        device=device,
        has_audio=has_audio,
        channels=channels if has_audio else 0,
        independent_channels=independent,
        fps=fps,
        width=width,
        height=height,
        timecode=timecode,
        vfr=vfr,
    )


def audio(
    path: str,
    *,
    duration: str = "600s",
    created: str | None = "2026-01-01T10:00:00Z",
    channels: int = 1,
    independent: bool | None = None,
) -> ClipInfo:
    return ClipInfo(
        path=path,
        kind="audio",
        duration=duration,
        creation_time=created,
        has_audio=True,
        channels=channels,
        independent_channels=independent,
        sample_rate=48000,
    )


def detect(
    clips: list[ClipInfo],
    episode: EpisodeConfig | None = None,
    *,
    answers: dict[str, str] | None = None,
    vision: bool = False,
    config: StudioConfig | None = None,
) -> tuple[Setup, list[ApprovalRequest]]:
    asked: list[ApprovalRequest] = []

    def ask(request: ApprovalRequest) -> str:
        asked.append(request)
        if answers and request.id in answers:
            return answers[request.id]
        return best_answer(request)

    setup = detect_setup(
        Inventory(clips=clips),
        episode or EpisodeConfig(),
        config or StudioConfig(),
        ask,
        vision_available=vision,
    )
    return setup, asked


def speakers(*names: str, **cameras: str) -> list[EpisodeSpeaker]:
    return [EpisodeSpeaker(id=name, name=name, camera=cameras.get(name)) for name in names]


def codes(setup: Setup) -> set[str]:
    return {warning.code for warning in setup.warnings}


# --- pure classification ---


@pytest.mark.parametrize(
    ("speaker_count", "with_mic", "expected"),
    [(2, 0, "MIX"), (2, 1, "HYBRID"), (2, 2, "PER_MIC"), (1, 1, "PER_MIC"), (3, 2, "HYBRID")],
)
def test_classify_audio(speaker_count: int, with_mic: int, expected: str) -> None:
    assert classify_audio(speaker_count, with_mic) == expected


@pytest.mark.parametrize(
    ("shows", "names", "expected"),
    [
        ([], ["a", "b"], None),
        ([["a"]], ["a"], "SINGLE"),
        ([["a", "b"]], ["a", "b"], "WIDE_ONLY"),
        ([["a", "b"], ["a", "b"]], ["a", "b"], "WIDE_ONLY"),
        ([["a", "b"], ["b"]], ["a", "b"], "PARTIAL"),
        ([["a", "b", "c"], ["a"], ["b"]], ["a", "b", "c"], "PARTIAL"),
        ([["a"], ["b"]], ["a", "b"], "DEDICATED"),
        ([["a", "b"], ["a"], ["b"]], ["a", "b"], "DEDICATED"),
        ([["a"], ["a"]], ["a"], "DEDICATED"),  # one speaker, several cameras
        ([["a"]], ["a", "b"], "PARTIAL"),  # a speaker nobody films
    ],
)
def test_classify_video(shows: list[list[str]], names: list[str], expected: str | None) -> None:
    assert classify_video(shows, names) == expected


@pytest.mark.parametrize(
    ("audio_mode", "video_mode", "expected"),
    [
        ("PER_MIC", "DEDICATED", "A"),
        ("PER_MIC", "PARTIAL", "A"),
        ("PER_MIC", "WIDE_ONLY", "A"),
        ("MIX", "DEDICATED", "B"),
        ("MIX", "PARTIAL", "B"),
        ("MIX", "WIDE_ONLY", "C"),
        ("HYBRID", "PARTIAL", "B"),
        ("HYBRID", "DEDICATED", "B"),
        ("HYBRID", "WIDE_ONLY", "C"),
        ("MIX", "SINGLE", "D"),
        ("PER_MIC", "SINGLE", "D"),
        ("PER_MIC", None, "A"),
        ("MIX", None, None),
        (None, None, None),
    ],
)
def test_mode_label(audio_mode: str | None, video_mode: str | None, expected: str | None) -> None:
    assert mode_label(audio_mode, video_mode) == expected


# --- the setup matrix: cameras x audio x speakers ---


def matrix_clips(cameras: int, audio_kind: str, speaker_count: int) -> list[ClipInfo]:
    clips = [video(f"cam_{index}.mp4", device=f"Cam{index}") for index in range(cameras)]
    if audio_kind == "recorder":
        clips.append(audio("recorder.wav"))
    elif audio_kind == "mics":
        clips += [audio(f"mic_{index}.wav") for index in range(speaker_count)]
    elif audio_kind == "multichannel":
        clips.append(
            audio(
                "multi.wav",
                channels=speaker_count,
                independent=True if speaker_count == 2 else None,
            )
        )
    return clips


def expected_audio_mode(audio_kind: str, speaker_count: int) -> str:
    if audio_kind == "mix":
        return "MIX"
    if audio_kind == "recorder":
        return "PER_MIC" if speaker_count == 1 else "MIX"
    if audio_kind == "multichannel" and speaker_count == 1:
        return "PER_MIC"  # a mono "multichannel" file is one track for the one speaker
    return "PER_MIC"


def expected_video_mode(cameras: int, speaker_count: int) -> str:
    if speaker_count == 1:
        return "SINGLE" if cameras == 1 else "DEDICATED"
    if cameras == 1:
        return "WIDE_ONLY"
    # the default answers: the first camera is the wide, the others go to the speakers in order
    return "DEDICATED" if cameras - 1 >= speaker_count else "PARTIAL"


MATRIX = list(product([1, 2, 3], ["mix", "recorder", "mics", "multichannel"], [1, 2, 3]))


@pytest.mark.parametrize(("cameras", "audio_kind", "speaker_count"), MATRIX)
def test_matrix_with_episode_toml_only_speakers(
    cameras: int, audio_kind: str, speaker_count: int
) -> None:
    names = [f"s{index}" for index in range(speaker_count)]
    episode = EpisodeConfig(speakers=speakers(*names))
    setup, _ = detect(matrix_clips(cameras, audio_kind, speaker_count), episode)

    assert setup.audio_mode == expected_audio_mode(audio_kind, speaker_count)
    assert setup.video_mode == expected_video_mode(cameras, speaker_count)
    assert setup.label == mode_label(setup.audio_mode, setup.video_mode)
    assert [speaker.id for speaker in setup.speakers] == names
    camera_sources = [source for source in setup.sources if source.kind == "camera"]
    assert len(camera_sources) == cameras
    assert setup.capabilities.switching is (cameras > 1)
    assert setup.capabilities.virtual_angles is False  # vision isn't available in this test
    if setup.audio_mode == "PER_MIC":
        assert all(speaker.mic for speaker in setup.speakers)
    if setup.audio_mode == "MIX":
        assert not any(speaker.mic for speaker in setup.speakers)


@pytest.mark.parametrize(("cameras", "audio_kind", "speaker_count"), MATRIX)
def test_matrix_without_episode_toml_never_crashes_and_stays_consistent(
    cameras: int, audio_kind: str, speaker_count: int
) -> None:
    """Nothing in episode.toml: everything comes from the files and the default answers."""
    setup, _ = detect(matrix_clips(cameras, audio_kind, speaker_count))
    assert setup.audio_mode in ("MIX", "HYBRID", "PER_MIC")
    assert setup.video_mode in ("SINGLE", "DEDICATED", "PARTIAL", "WIDE_ONLY")
    assert setup.reference_audio is not None
    assert setup.speakers


@pytest.mark.parametrize(("cameras", "audio_kind", "speaker_count"), MATRIX)
def test_matrix_capabilities_with_vision(cameras: int, audio_kind: str, speaker_count: int) -> None:
    names = [f"s{index}" for index in range(speaker_count)]
    episode = EpisodeConfig(speakers=speakers(*names))
    setup, _ = detect(matrix_clips(cameras, audio_kind, speaker_count), episode, vision=True)
    capabilities = setup.capabilities
    assert capabilities.vision is True
    assert capabilities.virtual_angles is (setup.video_mode in ("WIDE_ONLY", "PARTIAL"))
    assert capabilities.switching is (cameras > 1 or capabilities.virtual_angles)
    expected_split = speaker_count > 1 and (cameras > 1 or capabilities.virtual_angles)
    assert capabilities.split_screen is expected_split


# --- the reference audio ---


def test_reference_prefers_a_mixdown_of_microphones_over_everything() -> None:
    clips = [video("cam.mp4"), audio("recorder.wav", channels=1), audio("a.wav"), audio("b.wav")]
    episode = EpisodeConfig(
        speakers=[
            EpisodeSpeaker(id="x", mic="a.wav"),
            EpisodeSpeaker(id="y", mic="b.wav"),
        ]
    )
    setup, _ = detect(clips, episode)
    assert setup.reference_audio == "mixdown"
    kinds = {source.id: source.kind for source in setup.sources}
    assert kinds == {"cam": "camera", "recorder": "recorder", "a": "mic", "b": "mic"}


@pytest.mark.parametrize("name", [".DS_Store", "._cam.mp4", ".hidden.mp4", ".Trashes/old.mp4"])
def test_the_inventory_ignores_hidden_files(tmp_path: Path, name: str) -> None:
    hidden = tmp_path / name
    hidden.parent.mkdir(exist_ok=True)
    hidden.write_bytes(b"not media")
    with patch.object(media, "probe") as probe:
        inventory = build_inventory(tmp_path, lambda *_args, **_kwargs: None, "reception")
    probe.assert_not_called()
    assert inventory.clips == []
    assert inventory.unreadable == {}


def test_reference_prefers_a_recorder_over_a_camera() -> None:
    setup, _ = detect(
        [video("cam.mp4"), audio("zoom.wav")], EpisodeConfig(speakers=speakers("a", "b"))
    )
    assert setup.reference_audio == "zoom"


def test_reference_falls_back_on_the_longest_camera() -> None:
    clips = [video("short.mp4", duration="100s", device="A"), video("long.mp4", device="B")]
    setup, _ = detect(clips, EpisodeConfig(speakers=speakers("a", "b")))
    assert setup.reference_audio == "long"


def test_reference_avoids_a_camera_with_a_real_gap_between_its_files() -> None:
    clips = [
        video("C0001.mp4", duration="400s", created="2026-01-01T10:00:00Z"),
        video("C0002.mp4", duration="400s", created="2026-01-01T10:06:50Z"),
        video("other.mp4", duration="700s", device="Other"),
    ]
    episode = EpisodeConfig(
        speakers=speakers("a", "b"),
        sources={
            "cam_split": EpisodeSource(files=["C0001.mp4", "C0002.mp4"], role="wide"),
            "cam_guest": EpisodeSource(files=["other.mp4"], role="single"),
        },
    )
    setup, _ = detect(clips, episode)
    assert setup.reference_audio == "cam_guest"


def test_reference_honours_the_config() -> None:
    config = StudioConfig()
    config.setup.reference_audio = "cam"
    setup, _ = detect(
        [video("cam.mp4"), audio("zoom.wav")],
        EpisodeConfig(speakers=speakers("a", "b")),
        config=config,
    )
    assert setup.reference_audio == "cam"


def test_reference_from_an_unknown_id_warns_and_goes_automatic() -> None:
    config = StudioConfig()
    config.setup.reference_audio = "nope"
    setup, _ = detect(
        [video("cam.mp4"), audio("zoom.wav")],
        EpisodeConfig(speakers=speakers("a", "b")),
        config=config,
    )
    assert setup.reference_audio == "zoom"
    assert "REFERENCE_NOT_FOUND" in codes(setup)


def test_no_audio_anywhere_is_reported_not_guessed() -> None:
    setup, _ = detect(
        [video("cam.mp4", has_audio=False)], EpisodeConfig(speakers=speakers("a", "b"))
    )
    assert setup.reference_audio is None
    assert "NO_AUDIO" in codes(setup)


# --- empty and audio-only folders ---


def test_only_unreadable_files_say_so_instead_of_no_media() -> None:
    inventory = Inventory(unreadable={"cam.mp4": "ffprobe a eșuat pe cam.mp4: Invalid data"})
    setup = detect_setup(
        inventory, EpisodeConfig(), StudioConfig(), lambda _: "", vision_available=False
    )
    assert codes(setup) == {"UNREADABLE_FILE"}
    assert "Invalid data" in setup.warnings[0].message
    assert setup.audio_mode is None


def test_an_unreadable_file_next_to_good_ones_is_only_noted(tmp_path: Path) -> None:
    (tmp_path / "broken.mp4").write_bytes(b"not a video")
    with patch.object(media, "probe", side_effect=media.MediaError("stricat")):
        inventory = build_inventory(tmp_path, lambda *_, **__: None, "reception")
    assert inventory.unreadable == {"broken.mp4": "stricat"}


def test_a_broken_tool_is_not_recorded_as_an_unreadable_file(tmp_path: Path) -> None:
    (tmp_path / "cam.mp4").write_bytes(b"a video")
    with (
        patch.object(media, "probe", side_effect=media.MediaToolError("ffprobe nu pornește")),
        pytest.raises(media.MediaToolError),
    ):
        build_inventory(tmp_path, lambda *_, **__: None, "reception")


def test_empty_folder_warns_and_claims_nothing() -> None:
    setup, asked = detect([])
    assert asked == []
    assert codes(setup) == {"NO_MEDIA"}
    assert setup.audio_mode is None
    assert setup.video_mode is None
    assert setup.label is None
    assert setup.reference_audio is None


def test_audio_only_episode_warns_about_the_missing_image() -> None:
    setup, _ = detect([audio("zoom.wav")], EpisodeConfig(speakers=speakers("a", "b")))
    assert setup.audio_mode == "MIX"
    assert setup.video_mode is None
    assert "NO_VIDEO" in codes(setup)
    assert setup.capabilities.switching is False


# --- grouping ---


def test_group_consecutive_files_of_one_camera() -> None:
    clips = [
        video("C0001.MP4", duration="600s", created="2026-01-01T10:00:00Z"),
        video("C0002.MP4", duration="600s", created="2026-01-01T10:10:00Z"),
        video("C0003.MP4", duration="100s", created="2026-01-01T10:20:01Z"),
    ]
    groups = group_clips(clips, best_answer)
    assert [[clip.path for clip in group] for group in groups] == [
        ["C0001.MP4", "C0002.MP4", "C0003.MP4"]
    ]


def test_group_recognizes_creation_time_stamped_at_the_end_of_the_file() -> None:
    clips = [
        video("C0001.MP4", duration="600s", created="2026-01-01T10:10:00Z"),
        video("C0002.MP4", duration="300s", created="2026-01-01T10:15:00Z"),
    ]
    assert len(group_clips(clips, best_answer)) == 1


def test_group_gopro_chapters_by_the_recording_number() -> None:
    clips = [
        video("GH020123.MP4", duration="600s", created="2026-01-01T10:10:00Z"),
        video("GH010123.MP4", duration="600s", created="2026-01-01T10:00:00Z"),
        video("GH010124.MP4", duration="100s", created="2026-01-01T10:00:00Z"),
    ]
    groups = group_clips(clips, best_answer)
    assert [[clip.path for clip in group] for group in groups] == [
        ["GH010123.MP4", "GH020123.MP4"],
        ["GH010124.MP4"],
    ]


def test_group_dji_files_by_the_counter_even_with_a_copy_suffix() -> None:
    """Like ep02: the date in the name changes with every file, and a copy got "-004"."""
    clips = [
        video("DJI_20260607181118_0002_D.MP4", duration="258s", created="2026-06-07T15:11:20Z"),
        video(
            "DJI_20260607171252_0001_D-004.MP4", duration="3505.6s", created="2026-06-07T14:12:53Z"
        ),
    ]
    groups = group_clips(clips, best_answer)
    assert [[clip.path for clip in group] for group in groups] == [
        ["DJI_20260607171252_0001_D-004.MP4", "DJI_20260607181118_0002_D.MP4"]
    ]


def test_group_keeps_two_dji_cameras_filming_together_apart() -> None:
    """Like ep03: two DJI cameras started 8 s apart, so their files overlap."""
    clips = [
        video("DJI_20260830175907_0002_D.MP4", duration="422s", created="2026-08-30T14:59:07Z"),
        video("DJI_20260830175915_0058_D.MP4", duration="417s", created="2026-08-30T14:59:15Z"),
    ]
    assert len(group_clips(clips, best_answer)) == 2


def test_group_keeps_simultaneous_files_apart() -> None:
    clips = [video("cam1.mp4"), video("cam2.mp4")]
    assert len(group_clips(clips, best_answer)) == 2


def test_group_keeps_two_cameras_with_the_same_prefix_apart_while_following_each() -> None:
    clips = [
        video("A0001.MP4", duration="600s", created="2026-01-01T10:00:00Z"),
        video("A0002.MP4", duration="600s", created="2026-01-01T10:00:05Z"),
        video("A0003.MP4", duration="600s", created="2026-01-01T10:10:00Z"),
        video("A0004.MP4", duration="600s", created="2026-01-01T10:10:05Z"),
    ]
    groups = group_clips(clips, best_answer)
    assert [[clip.path for clip in group] for group in groups] == [
        ["A0001.MP4", "A0003.MP4"],
        ["A0002.MP4", "A0004.MP4"],
    ]


def test_group_different_folders_are_different_sources() -> None:
    clips = [video("a/C0001.MP4"), video("b/C0001.MP4")]
    assert len(group_clips(clips, best_answer)) == 2


def test_group_different_devices_are_different_sources() -> None:
    clips = [
        video("C0001.MP4", duration="600s", created="2026-01-01T10:00:00Z", device="A"),
        video("C0002.MP4", duration="600s", created="2026-01-01T10:10:00Z", device="B"),
    ]
    assert len(group_clips(clips, best_answer)) == 2


def test_group_audio_and_video_are_never_grouped() -> None:
    clips = [video("take1.mp4", device=None), audio("take2.wav")]
    assert len(group_clips(clips, best_answer)) == 2


def test_group_asks_about_a_gap_between_files() -> None:
    clips = [
        video("C0001.MP4", duration="600s", created="2026-01-01T10:00:00Z"),
        video("C0002.MP4", duration="600s", created="2026-01-01T10:10:30Z"),
    ]
    asked: list[ApprovalRequest] = []

    def answer(value: str):
        def ask(request: ApprovalRequest) -> str:
            asked.append(request)
            return value

        return ask

    assert len(group_clips(clips, answer("same"))) == 1
    assert asked[0].kind == "setup"
    assert "C0001" in asked[0].id
    assert "C0002" in asked[0].id
    assert len(group_clips(clips, answer("different"))) == 2


def test_group_a_long_break_defaults_to_different_sources() -> None:
    clips = [
        video("C0001.MP4", duration="600s", created="2026-01-01T10:00:00Z"),
        video("C0002.MP4", duration="600s", created="2026-01-01T12:00:00Z"),
    ]
    assert len(group_clips(clips, best_answer)) == 2


def test_group_without_creation_time_asks_and_trusts_camera_style_counters() -> None:
    counters = [video("C0001.MP4", created=None), video("C0002.MP4", created=None)]
    assert len(group_clips(counters, best_answer)) == 1
    short_names = [video("cam1.mp4", created=None), video("cam2.mp4", created=None)]
    assert len(group_clips(short_names, best_answer)) == 2


def test_group_ignores_time_zone_styles_and_never_crashes_on_a_bad_date() -> None:
    clips = [video("C0001.MP4", created="garbage"), video("C0002.MP4", created="2026-01-01T10:10Z")]
    assert len(group_clips(clips, best_answer)) in (1, 2)


# --- episode.toml overrides ---


def test_episode_toml_groups_whatever_it_lists_without_asking() -> None:
    clips = [
        video("x.mp4", duration="600s", created="2026-01-01T10:00:00Z", device="A"),
        video("y.mp4", duration="600s", created="2026-01-01T10:50:00Z", device="B"),
    ]
    episode = EpisodeConfig(
        speakers=speakers("a"),
        sources={"cam": EpisodeSource(files=["x.mp4", "y.mp4"], role="wide")},
    )
    setup, asked = detect(clips, episode)
    assert asked == []
    assert [(source.id, source.clips) for source in setup.sources] == [("cam", ["x.mp4", "y.mp4"])]


def test_episode_toml_source_without_files_matches_by_name() -> None:
    episode = EpisodeConfig(
        speakers=speakers("a", "b"),
        sources={"cam_wide": EpisodeSource(role="wide")},
    )
    setup, _ = detect([video("cam_wide.mp4")], episode)
    assert setup.sources[0].id == "cam_wide"
    assert setup.sources[0].shows == ["a", "b"]


def test_a_role_by_name_keeps_a_split_camera_together() -> None:
    """Like ep02: giving the DJI its role by name split its second file into a camera of its own."""
    episode = EpisodeConfig(
        speakers=speakers("a", "b"),
        sources={"DJI_20260607171252_0001_D-004": EpisodeSource(role="wide")},
    )
    clips = [
        video(
            "DJI_20260607171252_0001_D-004.MP4", duration="3505.6s", created="2026-06-07T14:12:53Z"
        ),
        video("DJI_20260607181118_0002_D.MP4", duration="258s", created="2026-06-07T15:11:20Z"),
    ]
    setup, asked = detect(clips, episode)
    assert [(s.id, s.clips) for s in setup.sources] == [
        (
            "DJI_20260607171252_0001_D-004",
            ["DJI_20260607171252_0001_D-004.MP4", "DJI_20260607181118_0002_D.MP4"],
        )
    ]
    assert setup.sources[0].shows == ["a", "b"]
    assert not [request for request in asked if request.id.startswith("setup.shows")]


def test_episode_toml_missing_file_warns() -> None:
    episode = EpisodeConfig(
        speakers=speakers("a"),
        sources={"cam": EpisodeSource(files=["cam.mp4", "gone.mp4"])},
    )
    setup, _ = detect([video("cam.mp4")], episode)
    assert "SOURCE_FILE_MISSING" in codes(setup)
    assert setup.sources[0].clips == ["cam.mp4"]


def test_episode_toml_roles_define_what_each_camera_shows() -> None:
    clips = [video("wide.mp4", device="A"), video("guest.mp4", device="B")]
    episode = EpisodeConfig(
        speakers=speakers("host", "guest", guest="cam_guest"),
        sources={
            "cam_wide": EpisodeSource(files=["wide.mp4"], role="wide"),
            "cam_guest": EpisodeSource(files=["guest.mp4"], role="single"),
        },
    )
    setup, asked = detect(clips, episode)
    assert asked == []
    shows = {source.id: source.shows for source in setup.sources}
    assert shows == {"cam_wide": ["host", "guest"], "cam_guest": ["guest"]}
    assert setup.video_mode == "PARTIAL"
    assert setup.label == "B"


def test_cameras_without_any_information_are_asked_about() -> None:
    clips = [video("a.mp4", device="A"), video("b.mp4", device="B")]
    setup, asked = detect(
        clips,
        EpisodeConfig(speakers=speakers("host", "guest")),
        answers={"setup.shows.a": "host", "setup.shows.b": "guest"},
    )
    assert {request.id for request in asked} == {"setup.shows.a", "setup.shows.b"}
    assert all(request.kind == "setup" for request in asked)
    assert setup.video_mode == "DEDICATED"


def test_one_camera_is_not_asked_about() -> None:
    _, asked = detect([video("a.mp4")], EpisodeConfig(speakers=speakers("host", "guest")))
    assert asked == []


def test_speaker_count_is_asked_when_nothing_says_it() -> None:
    setup, asked = detect([video("a.mp4")], answers={"setup.speaker_count": "3"})
    assert [request.id for request in asked] == ["setup.speaker_count"]
    assert len(setup.speakers) == 3


def test_speaker_count_defaults_to_the_number_of_microphones() -> None:
    setup, _ = detect([video("a.mp4"), audio("m1.wav"), audio("m2.wav"), audio("m3.wav")])
    assert len(setup.speakers) == 3
    assert setup.audio_mode == "PER_MIC"


def test_mics_are_mapped_through_questions_of_kind_mapping() -> None:
    setup, asked = detect(
        [video("a.mp4"), audio("m1.wav"), audio("m2.wav")],
        EpisodeConfig(speakers=speakers("host", "guest")),
        answers={"mapping.mic.host": "m2.wav", "mapping.mic.guest": "m1.wav"},
    )
    assert {request.kind for request in asked} == {"mapping"}
    assert {speaker.id: speaker.mic for speaker in setup.speakers} == {
        "host": "m2.wav",
        "guest": "m1.wav",
    }


def test_two_mics_for_three_speakers_is_hybrid() -> None:
    setup, _ = detect(
        [video("a.mp4"), audio("m1.wav"), audio("m2.wav")],
        EpisodeConfig(speakers=speakers("a", "b", "c")),
    )
    assert setup.audio_mode == "HYBRID"
    assert [speaker.mic for speaker in setup.speakers] == ["m1.wav", "m2.wav", None]


def hybrid_episode() -> EpisodeConfig:
    return EpisodeConfig(
        speakers=[
            EpisodeSpeaker(id="x", mic="m1.wav"),
            EpisodeSpeaker(id="y", mic="m2.wav"),
            EpisodeSpeaker(id="z"),
        ]
    )


def test_hybrid_reference_prefers_the_recorder_over_the_camera() -> None:
    clips = [video("a.mp4"), audio("m1.wav"), audio("m2.wav"), audio("zoom.wav")]
    setup, _ = detect(clips, hybrid_episode())
    assert setup.audio_mode == "HYBRID"
    assert setup.reference_audio == "zoom"
    assert "HYBRID_REFERENCE" not in codes(setup)


def test_hybrid_reference_uses_the_camera_when_there_is_no_recorder() -> None:
    setup, _ = detect([video("a.mp4"), audio("m1.wav"), audio("m2.wav")], hybrid_episode())
    assert setup.reference_audio == "a"
    assert "HYBRID_REFERENCE" not in codes(setup)
    # the microphones stay assigned, for speaker detection
    assert [speaker.mic for speaker in setup.speakers] == ["m1.wav", "m2.wav", None]


def test_hybrid_with_only_microphones_keeps_the_mixdown_and_warns() -> None:
    setup, _ = detect([audio("m1.wav"), audio("m2.wav")], hybrid_episode())
    assert setup.reference_audio == "mixdown"
    assert "HYBRID_REFERENCE" in codes(setup)


def test_hybrid_camera_without_sound_does_not_count_as_a_reference() -> None:
    clips = [video("a.mp4", has_audio=False, timecode=None), audio("m1.wav"), audio("m2.wav")]
    setup, _ = detect(clips, hybrid_episode())
    assert setup.reference_audio == "mixdown"
    assert "HYBRID_REFERENCE" in codes(setup)


def test_hybrid_recorder_whose_channels_are_the_mics_is_only_microphones() -> None:
    episode = EpisodeConfig(
        speakers=[
            EpisodeSpeaker(id="x", mic="rec.wav#1"),
            EpisodeSpeaker(id="y", mic="rec.wav#2"),
            EpisodeSpeaker(id="z"),
        ]
    )
    setup, _ = detect([audio("rec.wav", channels=2, independent=True)], episode)
    assert setup.reference_audio == "rec"
    assert "HYBRID_REFERENCE" in codes(setup)


def test_hybrid_prefers_the_camera_over_a_recorder_that_only_holds_the_mics() -> None:
    episode = EpisodeConfig(
        speakers=[
            EpisodeSpeaker(id="x", mic="rec.wav#1"),
            EpisodeSpeaker(id="y", mic="rec.wav#2"),
            EpisodeSpeaker(id="z"),
        ]
    )
    clips = [video("a.mp4"), audio("rec.wav", channels=2, independent=True)]
    setup, _ = detect(clips, episode)
    assert setup.reference_audio == "a"


def test_hybrid_mixdown_chosen_in_the_config_still_warns() -> None:
    config = StudioConfig()
    config.setup.reference_audio = "mixdown"
    setup, _ = detect(
        [video("a.mp4"), audio("m1.wav"), audio("m2.wav")], hybrid_episode(), config=config
    )
    assert setup.reference_audio == "mixdown"
    assert "HYBRID_REFERENCE" in codes(setup)


def test_per_mic_keeps_the_mixdown() -> None:
    episode = EpisodeConfig(
        speakers=[EpisodeSpeaker(id="x", mic="m1.wav"), EpisodeSpeaker(id="y", mic="m2.wav")]
    )
    setup, _ = detect([video("a.mp4"), audio("m1.wav"), audio("m2.wav")], episode)
    assert setup.reference_audio == "mixdown"
    assert "HYBRID_REFERENCE" not in codes(setup)


def test_mic_in_toml_is_not_asked_and_may_point_at_a_channel() -> None:
    clips = [video("a.mp4"), audio("rec.wav", channels=4)]
    episode = EpisodeConfig(
        speakers=[EpisodeSpeaker(id="x", mic="rec.wav#3"), EpisodeSpeaker(id="y", mic="rec.wav#1")]
    )
    setup, asked = detect(clips, episode)
    assert asked == []
    assert setup.audio_mode == "PER_MIC"
    recorder = next(source for source in setup.sources if source.id == "rec")
    assert recorder.kind == "recorder"
    assert recorder.tracks == ["rec.wav#1", "rec.wav#2", "rec.wav#3", "rec.wav#4"]


def test_mic_in_toml_for_only_some_speakers_is_hybrid_without_asking() -> None:
    episode = EpisodeConfig(speakers=[EpisodeSpeaker(id="x", mic="m.wav"), EpisodeSpeaker(id="y")])
    setup, asked = detect([video("a.mp4"), audio("m.wav")], episode)
    assert asked == []
    assert setup.audio_mode == "HYBRID"


def test_mic_in_toml_that_does_not_exist_warns_and_is_dropped() -> None:
    episode = EpisodeConfig(speakers=[EpisodeSpeaker(id="x", mic="gone.wav")])
    setup, _ = detect([video("a.mp4")], episode)
    assert "MIC_NOT_FOUND" in codes(setup)
    assert setup.speakers[0].mic is None
    assert setup.audio_mode == "MIX"


def test_mic_channel_past_the_end_of_the_file_warns() -> None:
    episode = EpisodeConfig(speakers=[EpisodeSpeaker(id="x", mic="rec.wav#5")])
    setup, _ = detect([video("a.mp4"), audio("rec.wav", channels=2, independent=True)], episode)
    assert "MIC_NOT_FOUND" in codes(setup)


# --- stereo ---


def test_dual_mono_camera_stays_mix_without_a_question() -> None:
    setup, asked = detect(
        [video("a.mp4", channels=2, independent=False)],
        EpisodeConfig(speakers=speakers("x", "y")),
    )
    assert asked == []
    assert setup.audio_mode == "MIX"


def test_camera_with_different_channels_asks_and_defaults_to_mix() -> None:
    clips = [video("a.mp4", channels=2, independent=True)]
    episode = EpisodeConfig(speakers=speakers("x", "y"))
    setup, asked = detect(clips, episode)
    assert [request.id for request in asked] == ["setup.channels.a"]
    assert setup.audio_mode == "MIX"


def test_camera_with_different_channels_becomes_tracks_when_confirmed() -> None:
    clips = [video("a.mp4", channels=2, independent=True)]
    episode = EpisodeConfig(speakers=speakers("x", "y"))
    setup, _ = detect(clips, episode, answers={"setup.channels.a": "tracks"})
    assert setup.audio_mode == "PER_MIC"
    assert [speaker.mic for speaker in setup.speakers] == ["a.mp4#1", "a.mp4#2"]


def test_camera_channel_named_in_toml_needs_no_question() -> None:
    clips = [video("a.mp4", channels=2, independent=True)]
    episode = EpisodeConfig(
        speakers=[EpisodeSpeaker(id="x", mic="a.mp4#2"), EpisodeSpeaker(id="y", mic="a.mp4#1")]
    )
    setup, asked = detect(clips, episode)
    assert asked == []
    assert setup.audio_mode == "PER_MIC"


def test_stereo_recorder_with_different_channels_defaults_to_tracks() -> None:
    clips = [video("a.mp4"), audio("rec.wav", channels=2, independent=True)]
    setup, asked = detect(clips, EpisodeConfig(speakers=speakers("x", "y")))
    assert "setup.channels.rec" in {request.id for request in asked}
    assert setup.audio_mode == "PER_MIC"


def test_stereo_recorder_dual_mono_is_a_single_track() -> None:
    clips = [video("a.mp4"), audio("rec.wav", channels=2, independent=False)]
    setup, _ = detect(clips, EpisodeConfig(speakers=speakers("x", "y")))
    assert setup.audio_mode == "MIX"


# --- exclusion and warnings (§6) ---


def test_camera_without_audio_and_timecode_is_excluded() -> None:
    clips = [video("wide.mp4", device="A"), video("guest.mp4", device="B", has_audio=False)]
    episode = EpisodeConfig(
        speakers=speakers("host", "guest", guest="guest"),
        sources={
            "wide": EpisodeSource(files=["wide.mp4"], role="wide"),
            "guest": EpisodeSource(files=["guest.mp4"], role="single"),
        },
    )
    setup, _ = detect(clips, episode)
    assert "CAMERA_EXCLUDED" in codes(setup)
    excluded = next(source for source in setup.sources if source.id == "guest")
    assert excluded.excluded_reason
    # the mode describes what can really be used
    assert setup.video_mode == "WIDE_ONLY"
    assert setup.capabilities.switching is False


def test_camera_without_audio_stays_with_a_manual_offset() -> None:
    clips = [video("wide.mp4", device="A"), video("guest.mp4", device="B", has_audio=False)]
    episode = EpisodeConfig(
        speakers=speakers("host", "guest", guest="guest"),
        sources={
            "wide": EpisodeSource(files=["wide.mp4"], role="wide"),
            "guest": EpisodeSource(files=["guest.mp4"], role="single", offset_seconds=2.5),
        },
    )
    setup, _ = detect(clips, episode)
    assert "CAMERA_EXCLUDED" not in codes(setup)
    assert setup.video_mode == "PARTIAL"


def test_camera_without_audio_stays_when_every_source_has_timecode() -> None:
    clips = [
        video("wide.mp4", device="A", timecode="01:00:00:00"),
        video("guest.mp4", device="B", has_audio=False, timecode="01:00:02:00"),
    ]
    setup, _ = detect(clips, EpisodeConfig(speakers=speakers("x", "y")))
    assert "CAMERA_EXCLUDED" not in codes(setup)


def test_low_res_wide_warns_only_where_a_virtual_crop_is_needed() -> None:
    low = [video("a.mp4", width=1920, height=1080)]
    setup, _ = detect(low, EpisodeConfig(speakers=speakers("x", "y")))
    assert "LOW_RES_WIDE_CROP" in codes(setup)
    setup, _ = detect(low, EpisodeConfig(speakers=speakers("x")))
    assert "LOW_RES_WIDE_CROP" not in codes(setup)
    high = [video("a.mp4")]
    setup, _ = detect(high, EpisodeConfig(speakers=speakers("x", "y")))
    assert "LOW_RES_WIDE_CROP" not in codes(setup)


def test_portrait_4k_is_not_low_res() -> None:
    setup, _ = detect(
        [video("a.mp4", width=2160, height=3840)], EpisodeConfig(speakers=speakers("x", "y"))
    )
    assert "LOW_RES_WIDE_CROP" not in codes(setup)


def test_too_many_speakers_on_a_mix_warns() -> None:
    names = [f"s{index}" for index in range(5)]
    setup, _ = detect([video("a.mp4")], EpisodeConfig(speakers=speakers(*names)))
    assert "TOO_MANY_SPEAKERS" in codes(setup)


def test_many_speakers_with_their_own_mics_do_not_warn() -> None:
    names = [f"s{index}" for index in range(5)]
    clips = [video("a.mp4"), *[audio(f"{name}.wav") for name in names]]
    setup, _ = detect(clips, EpisodeConfig(speakers=speakers(*names)))
    assert setup.audio_mode == "PER_MIC"
    assert "TOO_MANY_SPEAKERS" not in codes(setup)


@pytest.mark.parametrize(
    ("first", "second", "warns"),
    [
        ("25/1", "30/1", True),
        ("30/1", "30/1", False),
        ("30000/1001", "30/1", False),
        ("24000/1001", "24/1", False),
        ("30/1", "60/1", True),
    ],
)
def test_fps_mismatch(first: str, second: str, warns: bool) -> None:
    clips = [video("a.mp4", device="A", fps=first), video("b.mp4", device="B", fps=second)]
    setup, _ = detect(clips, EpisodeConfig(speakers=speakers("x", "y")))
    assert ("FPS_MISMATCH" in codes(setup)) is warns


def test_a_speaker_no_camera_shows_warns() -> None:
    clips = [video("a.mp4")]
    episode = EpisodeConfig(
        speakers=speakers("x", "y", x="cam"),
        sources={"cam": EpisodeSource(files=["a.mp4"], role="single")},
    )
    setup, _ = detect(clips, episode)
    assert "UNCOVERED_SPEAKER" in codes(setup)


def test_missing_vision_is_stated_where_it_would_be_used() -> None:
    setup, _ = detect([video("a.mp4")], EpisodeConfig(speakers=speakers("x", "y")))
    assert "VISION_UNAVAILABLE" in codes(setup)
    setup, _ = detect([video("a.mp4")], EpisodeConfig(speakers=speakers("x")))
    assert "VISION_UNAVAILABLE" not in codes(setup)
    setup, _ = detect([video("a.mp4")], EpisodeConfig(speakers=speakers("x", "y")), vision=True)
    assert "VISION_UNAVAILABLE" not in codes(setup)


def test_source_summary_comes_from_its_clips() -> None:
    clips = [
        video(
            "a.mp4",
            fps="30000/1001",
            width=1920,
            height=1080,
            timecode="01:00:00:00",
            vfr=True,
            device="A",
        ),
    ]
    setup, _ = detect(clips, EpisodeConfig(speakers=speakers("x")))
    source = setup.sources[0]
    assert source.fps == "30000/1001"
    assert (source.width, source.height) == (1920, 1080)
    assert source.timecode == "01:00:00:00"
    assert source.vfr is True
    assert source.has_audio is True


def test_two_files_with_the_same_stem_get_different_ids() -> None:
    setup, _ = detect(
        [video("a/take.mp4", device="A"), video("b/take.mp4", device="B")],
        EpisodeConfig(speakers=speakers("x")),
    )
    ids = [source.id for source in setup.sources]
    assert len(set(ids)) == 2


# --- the sound decides among cameras ---

MEASURES = {
    "good": AudioMeasure(snr_db=38, clipping_percent=0, balance_db=9),
    "noisy": AudioMeasure(snr_db=12, clipping_percent=0, balance_db=9),
    "clipped": AudioMeasure(snr_db=38, clipping_percent=2, balance_db=9),
    "close": AudioMeasure(snr_db=38, clipping_percent=0, balance_db=22),
    "also_good": AudioMeasure(snr_db=37, clipping_percent=0, balance_db=9),
}


def detect_by_sound(
    names: list[str],
    episode: EpisodeConfig | None = None,
    answers: dict[str, str] | None = None,
) -> tuple[Setup, list[ApprovalRequest]]:
    asked: list[ApprovalRequest] = []

    def ask(request: ApprovalRequest) -> str:
        asked.append(request)
        return (answers or {}).get(request.id) or best_answer(request)

    clips = [video(f"{name}.mp4", device=name) for name in names]
    episode = episode or EpisodeConfig()
    episode.speakers = speakers("a", "b")
    episode.sources = {name: EpisodeSource(role="wide") for name in names}
    setup = detect_setup(
        Inventory(clips=clips),
        episode,
        StudioConfig(),
        ask,
        vision_available=False,
        measure=lambda source: MEASURES[source.id],
    )
    return setup, asked


@pytest.mark.parametrize("bad", ["noisy", "clipped", "close"])
def test_the_camera_with_the_better_sound_becomes_the_reference(bad: str) -> None:
    setup, asked = detect_by_sound([bad, "good"])
    assert setup.reference_audio == "good"
    assert asked == []
    assert setup.reference_choice is not None
    assert {score.source for score in setup.reference_choice.scores} == {bad, "good"}


def test_a_better_sound_beats_a_longer_camera() -> None:
    clips = [video("noisy.mp4", device="A", duration="700s"), video("good.mp4", device="B")]
    episode = EpisodeConfig(
        speakers=speakers("a", "b"),
        sources={name: EpisodeSource(role="wide") for name in ("noisy", "good")},
    )
    setup = detect_setup(
        Inventory(clips=clips),
        episode,
        StudioConfig(),
        best_answer,
        vision_available=False,
        measure=lambda source: MEASURES[source.id],
    )
    assert setup.reference_audio == "good"


def test_hybrid_picks_the_better_sounding_room_camera_and_never_measures_the_mics() -> None:
    clips = [
        video("noisy.mp4", device="A"),
        video("good.mp4", device="B"),
        audio("m1.wav"),
        audio("m2.wav"),
    ]
    episode = hybrid_episode()
    episode.sources = {name: EpisodeSource(role="wide") for name in ("noisy", "good")}
    setup = detect_setup(
        Inventory(clips=clips),
        episode,
        StudioConfig(),
        best_answer,
        vision_available=False,
        measure=lambda source: MEASURES[source.id],  # a KeyError if a microphone were measured
    )
    assert setup.audio_mode == "HYBRID"
    assert setup.reference_audio == "good"
    assert "HYBRID_REFERENCE" not in codes(setup)


def test_close_scores_are_a_question_and_the_answer_decides() -> None:
    setup, asked = detect_by_sound(
        ["good", "also_good"], answers={"setup.reference_audio": "also_good"}
    )
    assert [request.id for request in asked] == ["setup.reference_audio"]
    assert setup.reference_audio == "also_good"
    assert setup.reference_choice is not None
    assert "apropiate" in setup.reference_choice.reason
    assert len(setup.reference_choice.scores) == 2


def test_with_yes_close_scores_go_to_the_highest() -> None:
    setup, _ = detect_by_sound(["also_good", "good"])
    assert setup.reference_audio == "good"


def test_episode_toml_overrides_the_choice_without_measuring() -> None:
    setup, asked = detect_by_sound(["good", "noisy"], EpisodeConfig(reference_audio="noisy"))
    assert setup.reference_audio == "noisy"
    assert asked == []
    assert setup.reference_choice is not None
    assert setup.reference_choice.scores == []
    assert "episode.toml" in setup.reference_choice.reason


def test_episode_toml_wins_over_the_config() -> None:
    config = StudioConfig()
    config.setup.reference_audio = "cam"
    episode = EpisodeConfig(speakers=speakers("a", "b"), reference_audio="zoom")
    setup, _ = detect([video("cam.mp4"), audio("zoom.wav")], episode, config=config)
    assert setup.reference_audio == "zoom"


def test_an_unknown_reference_in_episode_toml_warns_and_goes_automatic() -> None:
    setup, _ = detect_by_sound(["good", "noisy"], EpisodeConfig(reference_audio="nope"))
    assert setup.reference_audio == "good"
    assert "REFERENCE_NOT_FOUND" in codes(setup)


def test_a_recorder_still_wins_without_measuring_anything() -> None:
    def measure(_source: Source) -> AudioMeasure:
        raise AssertionError("nothing to measure")

    setup = detect_setup(
        Inventory(clips=[video("cam.mp4"), video("cam2.mp4", device="B"), audio("zoom.wav")]),
        EpisodeConfig(speakers=speakers("a", "b")),
        StudioConfig(),
        best_answer,
        vision_available=False,
        measure=measure,
    )
    assert setup.reference_audio == "zoom"


def test_a_camera_that_cant_be_decoded_warns_and_stays_out() -> None:
    def measure(source: Source) -> AudioMeasure:
        if source.id == "broken":
            raise media.MediaError("nu pot decoda")
        return MEASURES["noisy"]

    episode = EpisodeConfig(
        speakers=speakers("a", "b"),
        sources={name: EpisodeSource(role="wide") for name in ("broken", "noisy")},
    )
    setup = detect_setup(
        Inventory(clips=[video("broken.mp4", device="A"), video("noisy.mp4", device="B")]),
        episode,
        StudioConfig(),
        best_answer,
        vision_available=False,
        measure=measure,
    )
    assert setup.reference_audio == "noisy"
    assert "REFERENCE_UNMEASURED" in codes(setup)


def test_a_missing_tool_while_measuring_stops_the_job() -> None:
    def measure(_source: Source) -> AudioMeasure:
        raise media.MediaToolError("fără ffmpeg")

    with pytest.raises(media.MediaToolError):
        detect_setup(
            Inventory(clips=[video("a.mp4", device="A"), video("b.mp4", device="B")]),
            EpisodeConfig(
                speakers=speakers("x", "y"),
                sources={name: EpisodeSource(role="wide") for name in ("a", "b")},
            ),
            StudioConfig(),
            best_answer,
            vision_available=False,
            measure=measure,
        )


# --- measuring the sound ---

RATE = 16_000


def speech(rng: np.random.Generator, seconds: int, levels: list[float], noise: float) -> np.ndarray:
    """Alternating voices, 3 s each, with short pauses, over a noise floor."""
    n = seconds * RATE
    envelope = np.zeros(n)
    for turn in range(seconds // 3):
        start = turn * 3 * RATE
        envelope[start : start + 2 * RATE + RATE // 2] = levels[turn % len(levels)]
    return (envelope * rng.standard_normal(n) + noise * rng.standard_normal(n)).astype(np.float32)


def test_measures_see_noise_clipping_and_a_camera_next_to_one_speaker() -> None:
    rng = np.random.default_rng(1)
    clean = measure_audio(speech(rng, 60, [0.1, 0.09], 0.001))
    noisy = measure_audio(speech(rng, 60, [0.1, 0.09], 0.05))
    close = measure_audio(speech(rng, 60, [0.2, 0.012], 0.001))
    clipped = measure_audio(np.clip(speech(rng, 60, [0.1, 0.09], 0.001) * 12, -1, 1))

    assert clean.snr_db > noisy.snr_db + 15
    assert clean.clipping_percent < 0.01
    assert clipped.clipping_percent > 1
    assert close.balance_db is not None and clean.balance_db is not None
    assert close.balance_db > clean.balance_db + 15


def test_silence_has_no_speech_and_a_low_score() -> None:
    measured = measure_audio(np.zeros(RATE * 30, dtype=np.float32))
    assert measured.balance_db is None
    assert score_reference("mute", measured, 1.0).score < 0.5


def test_nothing_to_measure_doesnt_break() -> None:
    measured = measure_audio(np.zeros(10, dtype=np.float32))
    assert measured.balance_db is None


def test_several_files_count_a_little_against_a_camera_in_the_comparison() -> None:
    clips = [
        video("C0001.mp4", device="A", duration="300s", created="2026-01-01T10:00:00Z"),
        video("C0002.mp4", device="A", duration="300s", created="2026-01-01T10:05:00Z"),
        video("whole.mp4", device="B"),
    ]
    episode = EpisodeConfig(
        speakers=speakers("a", "b"),
        sources={
            "split": EpisodeSource(files=["C0001.mp4", "C0002.mp4"], role="wide"),
            "whole": EpisodeSource(files=["whole.mp4"], role="wide"),
        },
    )
    setup = detect_setup(
        Inventory(clips=clips),
        episode,
        StudioConfig(),
        best_answer,
        vision_available=False,
        measure=lambda _source: MEASURES["good"],
    )
    assert setup.reference_audio == "whole"
    assert setup.reference_choice is not None
    coverage = {score.source: score.coverage for score in setup.reference_choice.scores}
    assert coverage == {"whole": 1.0, "split": 0.9}
