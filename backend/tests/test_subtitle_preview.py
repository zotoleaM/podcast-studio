"""subtitle_preview.py and the fonts: the choices as pure functions, then real renders (`media`)."""

import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

from studio import media
from studio.cli import app
from studio.config import EpisodeConfig, StudioConfig
from studio.fsutil import write_model
from studio.models import (
    CaptionCard,
    CaptionsFile,
    CaptionWord,
    ClipInfo,
    CutEntry,
    CutsFile,
    Inventory,
    JobInfo,
    Setup,
    Source,
    Speaker,
    Sync,
)
from studio.presets import font_files, fonts_dir, load_preset, presets_dir
from studio.subtitle_preview import (
    PreviewError,
    camera_order,
    cards_for,
    choose_shot,
    make_preview,
    missing_font_warnings,
    output_name,
    preview_interval,
    substitution_warnings,
)
from studio.timeutil import format_time

REPO_ROOT = Path(__file__).resolve().parents[2]
PRESETS = presets_dir(REPO_ROOT)
FONTS = fonts_dir(REPO_ROOT)
F = Fraction
runner = CliRunner()


def card(*words: tuple[str, float, float], speaker: str | None = "s1") -> CaptionCard:
    return CaptionCard(
        start=F(str(words[0][1])),
        end=F(str(words[-1][2])),
        speaker=speaker,
        words=[
            CaptionWord(text=text, start=F(str(start)), end=F(str(end)), line=0)
            for text, start, end in words
        ],
    )


def two_cams(*, wide_clips: list[str] | None = None) -> Setup:
    return Setup(
        sources=[
            Source(id="guest", kind="camera", clips=["guest.mp4"], shows=["s2"]),
            Source(id="wide", kind="camera", clips=wide_clips or ["wide.mp4"], shows=["s1", "s2"]),
            Source(id="mic", kind="mic", clips=["mic.wav"]),
        ],
        speakers=[Speaker(id="s1", name="Mihai"), Speaker(id="s2", name="Oaspete")],
    )


# --- the interval ---


def test_interval_starts_at_the_first_card_by_default() -> None:
    cards = [card(("Bună", 3.2, 3.6))]
    assert preview_interval(None, F(20), cards, F(100)) == (F("3.2"), F("23.2"))


def test_interval_is_cut_at_the_end_of_the_audio() -> None:
    assert preview_interval(F(90), F(20), [], F(100)) == (F(90), F(100))


@pytest.mark.parametrize("start", [F(-1), F(100), F(150)])
def test_a_start_outside_the_audio_is_refused(start: Fraction) -> None:
    with pytest.raises(PreviewError, match="în afara audio.wav"):
        preview_interval(start, F(20), [], F(100))


def test_seconds_must_be_positive() -> None:
    with pytest.raises(PreviewError, match="pozitiv"):
        preview_interval(F(0), F(0), [], F(100))


# --- the camera ---


def test_cameras_go_by_screen_time_then_wide_then_the_rest() -> None:
    setup = two_cams()
    sync = Sync(offsets={"guest/guest.mp4": "0s", "wide/wide.mp4": "0s"})
    cuts = CutsFile(
        frame_duration=F(1, 25),
        duration=F(60),
        cuts=[
            CutEntry(angle="wide", start=F(0), end=F(12), reason="speaker"),
            CutEntry(angle="guest", start=F(12), end=F(30), reason="speaker"),
        ],
    )
    # 10–20: wide 2 s, guest 8 s
    assert camera_order(setup, sync, EpisodeConfig(), cuts, F(10), F(20)) == ["guest", "wide"]
    # without cuts.json, the wide comes first
    assert camera_order(setup, sync, EpisodeConfig(), None, F(10), F(20)) == ["wide", "guest"]


def test_a_camera_without_any_synced_clip_is_left_out() -> None:
    sync = Sync(offsets={"wide/wide.mp4": "0s"})
    assert camera_order(two_cams(), sync, EpisodeConfig(), None, F(0), F(5)) == ["wide"]


def clip_info(path: str, seconds: int) -> ClipInfo:
    return ClipInfo(path=path, kind="video", duration=format_time(F(seconds)))


def test_the_first_clip_that_covers_the_whole_interval_wins(tmp_path: Path) -> None:
    setup = two_cams(wide_clips=["w1.mp4", "w2.mp4"])
    for name in ("guest.mp4", "w1.mp4", "w2.mp4"):
        (tmp_path / name).write_bytes(b"")
    sync = Sync(offsets={"guest/guest.mp4": "30s", "wide/w1.mp4": "-2s", "wide/w2.mp4": "58s"})
    clips = {
        "guest.mp4": clip_info("guest.mp4", 100),
        "w1.mp4": clip_info("w1.mp4", 60),
        "w2.mp4": clip_info("w2.mp4", 60),
    }
    # guest starts at 30: it doesn't cover 10–20; w1 covers -2–58
    shot, warnings = choose_shot(
        ["guest", "wide"], setup, sync, clips, tmp_path, tmp_path, F(10), F(20)
    )
    assert shot is not None and (shot.source, shot.clip.name, shot.clip_start) == (
        "wide",
        "w1.mp4",
        F(12),
    )
    assert warnings == []
    # 55–65 crosses from w1 into w2: no single clip, so the guest (30–130) takes it
    shot, _ = choose_shot(["wide", "guest"], setup, sync, clips, tmp_path, tmp_path, F(55), F(65))
    assert shot is not None and (shot.source, shot.clip_start) == ("guest", F(25))


def test_an_excluded_clip_is_skipped_and_a_cfr_copy_is_used(tmp_path: Path) -> None:
    setup = two_cams()
    (tmp_path / "media").mkdir()
    (tmp_path / "media" / "guest_cfr.mp4").write_bytes(b"")
    (tmp_path / "wide.mp4").write_bytes(b"")
    sync = Sync(
        offsets={"guest/guest.mp4": "0s", "wide/wide.mp4": "0s"},
        excluded={"wide/wide.mp4": "nu se sincronizează"},
        cfr_copies={"guest/guest.mp4": "media/guest_cfr.mp4"},
    )
    clips = {"guest.mp4": clip_info("guest.mp4", 60), "wide.mp4": clip_info("wide.mp4", 60)}
    shot, _ = choose_shot(["wide", "guest"], setup, sync, clips, tmp_path, tmp_path, F(1), F(5))
    assert shot is not None and shot.clip == tmp_path / "media" / "guest_cfr.mp4"


def test_no_clip_on_this_computer_gives_a_black_background(tmp_path: Path) -> None:
    sync = Sync(offsets={"wide/wide.mp4": "0s"})
    clips = {"wide.mp4": clip_info("wide.mp4", 60)}
    shot, warnings = choose_shot(["wide"], two_cams(), sync, clips, tmp_path, tmp_path, F(1), F(5))
    assert shot is None
    assert "nu e pe acest calculator" in warnings[0]
    assert "fundal negru" in warnings[-1]


# --- the cards, the name, the fonts ---


def test_the_cards_of_captions_json_are_kept_for_its_own_preset() -> None:
    captions = CaptionsFile(preset="bold-pop", cards=[card(("a", 0, 1)), card(("b", 1, 2))])
    cards, warnings = cards_for(captions, load_preset("bold-pop", PRESETS), F("0.3"))
    assert cards == captions.cards and warnings == []


def test_another_preset_groups_the_same_words_again() -> None:
    words = [(f"w{i}", i * 3 / 10, (i + 1) * 3 / 10) for i in range(8)]
    captions = CaptionsFile(
        preset="bold-pop", cards=[card(*words[i : i + 3]) for i in range(0, 8, 3)]
    )
    clean = load_preset("clean", PRESETS)  # 6 words per card instead of 3
    cards, _ = cards_for(captions, clean, F("0.3"))
    assert [word.text for c in cards for word in c.words] == [w for w, _, _ in words]
    assert max(len(c.words) for c in cards) > 3
    assert all(c.speaker == "s1" for c in cards)


def test_output_name() -> None:
    assert output_name("bold-pop", "9:16", F("754.5")) == "bold-pop_9x16_754.5s.mp4"
    assert output_name("clean", "1:1", F(12)) == "clean_1x1_12s.mp4"
    assert output_name("karaoke", "4:5", F(1, 3)) == "karaoke_4x5_0.333s.mp4"


@pytest.mark.parametrize("family", ["Inter", "Montserrat"])
def test_the_repo_has_regular_and_bold_for_each_preset_font(family: str) -> None:
    names = {path.name for path in font_files(family, FONTS)}
    assert {f"{family}-Regular.ttf", f"{family}-Bold.ttf"} <= names
    assert (FONTS / "licenses" / f"{family}-OFL.txt").is_file()


def test_every_preset_font_is_in_the_repo() -> None:
    for path in PRESETS.glob("*.toml"):
        preset = load_preset(path.stem, PRESETS)
        assert missing_font_warnings(preset, FONTS) == [], preset.name


def test_font_files_matches_the_family_without_spaces_or_case(tmp_path: Path) -> None:
    for name in ("OpenSans-Bold.ttf", "opensans-regular.OTF", "OpenSansCondensed-Bold.ttf"):
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "OpenSans-OFL.txt").write_text("")
    found = [path.name for path in font_files("Open Sans", tmp_path)]
    assert found == ["OpenSans-Bold.ttf", "opensans-regular.OTF"]
    assert font_files("Inter", tmp_path / "missing") == []


def test_a_missing_font_is_a_warning() -> None:
    preset = load_preset("bold-pop", PRESETS).model_copy(update={"font": "Comic Neue"})
    assert missing_font_warnings(preset, FONTS)[0].startswith("FONT_MISSING")


def test_font_choices_tell_fontsdir_from_the_system() -> None:
    log = (
        "[Parsed_subtitles_0 @ 0x1] fontselect: (Montserrat, 700, 0) -> Montserrat-Bold, 0, "
        "Montserrat-Bold\n"
        "[Parsed_subtitles_0 @ 0x1] fontselect: (Montserrat, 700, 0) -> Montserrat-Bold, 0, "
        "Montserrat-Bold\n"
        "[Parsed_subtitles_0 @ 0x1] fontselect: (Comic Neue, 400, 0) -> "
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf, 0, NotoSans-Regular\n"
    )
    choices = media.font_choices(log)
    assert [(c.family, c.from_fontsdir) for c in choices] == [
        ("Montserrat", True),
        ("Comic Neue", False),
    ]
    assert substitution_warnings(choices) == [
        "libass a folosit NotoSans-Regular.ttf pentru Comic Neue, nu un font din assets/fonts."
    ]


def test_filter_values_are_escaped_for_the_option_and_the_graph() -> None:
    assert media._filter_value(Path("/a/b.ass")) == "/a/b.ass"
    # ":" escaped for the option, then that backslash escaped for the graph
    assert media._filter_value(Path("/x:y/b.ass")) == r"/x\\:y/b.ass"
    assert media._filter_value(Path("/it's/b.ass")) == r"/it\\\'s/b.ass"
    assert media._filter_value(Path("/a, b[1];c/d.ass")) == r"/a\, b\[1\]\;c/d.ass"


# --- the CLI ---


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    project = tmp_path / "project"
    project.mkdir()
    shutil.copytree(REPO_ROOT / "presets", project / "presets")
    shutil.copytree(FONTS, project / "assets" / "fonts")
    monkeypatch.setenv("STUDIO_ROOT", str(project))
    return project


def test_cli_refuses_an_unknown_format_and_preset(root: Path) -> None:
    result = runner.invoke(app, ["subtitle-preview", "--job", "ep", "--format", "16:9"])
    assert result.exit_code == 2 and "Format necunoscut" in result.output
    result = runner.invoke(app, ["subtitle-preview", "--job", "ep", "--preset", "nope"])
    assert result.exit_code == 2 and "Presetare necunoscută" in result.output


def test_cli_asks_for_the_captions_first(root: Path, tmp_path: Path) -> None:
    work = root / "work" / "ep"
    write_model(work / "job.json", JobInfo(job_id="ep", source=tmp_path))
    result = runner.invoke(app, ["subtitle-preview", "--job", "ep"])
    assert result.exit_code == 2
    assert "studio step captions --job ep" in result.output
    assert not (work / "previews").exists()


# --- rendered (media) ---

RATE = 16000


def make_job(base: Path, *, with_video: bool = True) -> tuple[Path, Path]:
    """A job with a 1920×1080 wide that started 1 s before the reference audio."""
    work, episode = base / "work" / "ep", base / "episode"
    work.mkdir(parents=True)
    episode.mkdir()
    if with_video:
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=gray:s=1920x1080:r=25:d=7",
                "-pix_fmt",
                "yuv420p",
                str(episode / "wide.mp4"),
            ],
            check=True,
        )
    t = np.arange(6 * RATE) / RATE
    media.write_wav(work / "audio.wav", 0.2 * np.sin(2 * np.pi * 220 * t), RATE)
    write_model(work / "job.json", JobInfo(job_id="ep", source=episode))
    write_model(
        work / "setup.json",
        Setup(
            sources=[Source(id="wide", kind="camera", clips=["wide.mp4"], shows=["s1", "s2"])],
            speakers=[Speaker(id="s1", name="Mihai"), Speaker(id="s2", name="Oaspete")],
        ),
    )
    write_model(work / "sync.json", Sync(method="audio", offsets={"wide/wide.mp4": "-1s"}))
    write_model(work / "inventory.json", Inventory(clips=[clip_info("wide.mp4", 7)]))
    captions = CaptionsFile(preset="bold-pop", cards=[card(("Bună", 1.0, 1.6), ("ziua", 1.6, 2.6))])
    write_model(work / "captions.json", captions)
    return work, episode


def probe_video(path: Path) -> dict:
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(out.stdout)["streams"][0]


def gray_frame(video: Path, at: float, width: int, height: int) -> np.ndarray:
    out = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            str(at),
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "-",
        ],
        capture_output=True,
        check=True,
    )
    return np.frombuffer(out.stdout, dtype=np.uint8).reshape(height, width).astype(int)


@pytest.mark.media
def test_a_preview_is_rendered_with_the_subtitles_burned_in(tmp_path: Path) -> None:
    # Characters FFmpeg's filter graph cares about, in the folder name.
    work, _ = make_job(tmp_path / "a, b[1]; it's: ok")
    preset = load_preset("bold-pop", PRESETS)
    args = (work, FONTS, StudioConfig(), EpisodeConfig(), preset)
    preview = make_preview(*args, start=F("0.5"), seconds=F(3), aspect="1:1")
    assert preview.path == work / "previews" / "subtitles" / "bold-pop_1x1_0.5s.mp4"
    assert preview.subtitles.with_suffix(".mp4") == preview.path
    assert preview.shot is not None and preview.shot.clip_start == F("1.5")
    assert preview.warnings == []  # Montserrat came from assets/fonts

    stream = probe_video(preview.path)
    assert (stream["width"], stream["height"]) == (1080, 1080)
    assert abs(float(stream["duration"]) - 3) <= 1 / 25 + 1e-6

    # The same interval without any card: only the subtitles differ.
    plain_work = work.parent / "plain"
    shutil.copytree(work, plain_work)
    write_model(plain_work / "captions.json", CaptionsFile(preset="bold-pop"))
    plain = make_preview(
        plain_work,
        FONTS,
        StudioConfig(),
        EpisodeConfig(),
        preset,
        start=F("0.5"),
        seconds=F(3),
        aspect="1:1",
    )
    at = 1.3  # 1.8 s on the reference timeline: "ziua" is on screen
    changed = np.abs(
        gray_frame(preview.path, at, 1080, 1080) - gray_frame(plain.path, at, 1080, 1080)
    )
    rows = np.nonzero((changed > 40).any(axis=1))[0]
    assert (changed > 40).sum() > 2000
    assert 300 < rows.mean() < 780  # bold-pop is centered
    assert (
        np.abs(gray_frame(preview.path, 2.5, 1080, 1080) - gray_frame(plain.path, 2.5, 1080, 1080))
        > 40
    ).sum() < 50


@pytest.mark.media
def test_a_missing_clip_and_a_missing_font_still_render_with_warnings(tmp_path: Path) -> None:
    work, _ = make_job(tmp_path, with_video=False)
    no_fonts = tmp_path / "no_fonts"
    no_fonts.mkdir()
    preset = load_preset("clean", PRESETS)  # Inter
    preview = make_preview(
        work,
        no_fonts,
        StudioConfig(),
        EpisodeConfig(),
        preset,
        start=F(1),
        seconds=F(1),
        aspect="4:5",
    )
    assert preview.shot is None
    stream = probe_video(preview.path)
    assert (stream["width"], stream["height"]) == (1080, 1350)
    text = "\n".join(preview.warnings)
    assert "fundal negru" in text
    assert "FONT_MISSING: fontul Inter" in text
    assert "libass a folosit" in text and "pentru Inter" in text
