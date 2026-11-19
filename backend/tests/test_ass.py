"""ass.py: the generated file is parsed back, then FFmpeg burns one in (a `media` test)."""

import random
import re
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise
from pathlib import Path

import pytest

from studio.models import CaptionCard
from studio.pipeline.ass import ass_time, build_ass, centiseconds, color_tag, escape
from studio.pipeline.captions import Word, group_cards
from studio.presets import SubtitlePreset, hex_to_ass, load_preset, presets_dir

REPO_ROOT = Path(__file__).resolve().parents[2]
PRESETS = presets_dir(REPO_ROOT)
F = Fraction
TAG_RE = re.compile(r"\{[^}]*\}")


@dataclass
class Dialogue:
    start: int  # centiseconds
    end: int
    style: str
    text: str

    @property
    def plain(self) -> str:
        return TAG_RE.sub("", self.text).replace(r"\N", "\n")


@dataclass
class Parsed:
    info: dict[str, str]
    style: dict[str, str]
    events: list[Dialogue]


def parse_cs(text: str) -> int:
    hours, minutes, rest = text.split(":")
    seconds, hundredths = rest.split(".")
    return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 100 + int(hundredths)


def parse(document: str) -> Parsed:
    """A small reader of the three sections, strict enough to catch a malformed file."""
    section = ""
    info: dict[str, str] = {}
    style_format: list[str] = []
    style: dict[str, str] = {}
    event_format: list[str] = []
    events: list[Dialogue] = []
    for line in document.splitlines():
        if not line or line.startswith(";"):
            continue
        if line.startswith("["):
            section = line
            continue
        key, _, value = line.partition(": ")
        if section == "[Script Info]":
            info[key] = value
        elif section == "[V4+ Styles]" and key == "Format":
            style_format = value.split(", ")
        elif section == "[V4+ Styles]" and key == "Style":
            values = value.split(",")
            assert len(values) == len(style_format)
            style = dict(zip(style_format, values, strict=True))
        elif section == "[Events]" and key == "Format":
            event_format = value.split(", ")
        elif section == "[Events]" and key == "Dialogue":
            values = value.split(",", len(event_format) - 1)
            row = dict(zip(event_format, values, strict=True))
            events.append(
                Dialogue(parse_cs(row["Start"]), parse_cs(row["End"]), row["Style"], row["Text"])
            )
        else:
            raise AssertionError(f"Unexpected line in {section}: {line!r}")
    return Parsed(info, style, events)


def preset(**overrides: object) -> SubtitlePreset:
    fields = {
        "name": "test",
        "font": "Inter",
        "font_size": 60,
        "text_color": "#FFFFFF",
        "active_color": "#FFFFFF",
        "outline_color": "#000000",
        "outline_width": 4,
        "margin_v": 300,
        "words_per_card": 3,
        "max_chars_per_line": 20,
        "max_lines": 2,
    }
    return SubtitlePreset.model_validate(fields | overrides)


def cards_of(
    *items: tuple[str, float, float], style: SubtitlePreset | None = None
) -> list[CaptionCard]:
    spoken = [Word(text, F(str(start)), F(str(end)), "host") for text, start, end in items]
    cards, _ = group_cards(spoken, style or preset(), F(3, 10))
    return cards


HELLO = (("Bună", 10, 10.4), ("ziua", 10.4, 10.9), ("tuturor", 11, 11.5))


# --- small pieces ---


@pytest.mark.parametrize(
    ("cs", "expected"),
    [(0, "0:00:00.00"), (5, "0:00:00.05"), (6123, "0:01:01.23"), (372305, "1:02:03.05")],
)
def test_ass_time(cs: int, expected: str) -> None:
    assert ass_time(cs) == expected
    assert parse_cs(expected) == cs


def test_centiseconds_round_half_up() -> None:
    assert centiseconds(F(1, 3)) == 33
    assert centiseconds(F(1, 200)) == 1
    assert centiseconds(F(2, 3)) == 67


def test_escape_keeps_the_text_from_becoming_tags() -> None:
    assert "{" not in escape("a{b}c") and "\\" not in escape(r"a\Nb")


def test_color_tag_drops_the_alpha() -> None:
    assert color_tag("#FFD400") == "&H00D4FF&"
    assert hex_to_ass("#FFD400").endswith(color_tag("#FFD400")[2:-1])


# --- the header ---


def test_the_header_carries_the_preset() -> None:
    style = preset(font="Montserrat", bold=True, text_color="#FFD400", outline_color="#111111")
    parsed = parse(build_ass([], F(0), F(10), style, 1080, 1920))
    assert parsed.info["PlayResX"] == "1080" and parsed.info["PlayResY"] == "1920"
    assert parsed.info["ScriptType"] == "v4.00+"
    assert parsed.style["Fontname"] == "Montserrat"
    assert parsed.style["Fontsize"] == "60"
    assert parsed.style["Bold"] == "-1"
    assert parsed.style["PrimaryColour"] == "&H0000D4FF"
    assert parsed.style["OutlineColour"] == "&H00111111"
    assert parsed.style["Outline"] == "4"
    assert parsed.style["MarginV"] == "300"
    assert parsed.events == []


@pytest.mark.parametrize(
    ("position", "alignment"), [("bottom", "2"), ("lower-third", "2"), ("center", "5")]
)
def test_position_becomes_an_alignment(position: str, alignment: str) -> None:
    parsed = parse(build_ass([], F(0), F(1), preset(position=position), 1080, 1920))
    assert parsed.style["Alignment"] == alignment


@pytest.mark.parametrize(
    ("width", "height", "margin"), [(1080, 1350, "211"), (1080, 1080, "169"), (540, 960, "150")]
)
def test_sizes_follow_the_frame(width: int, height: int, margin: str) -> None:
    parsed = parse(build_ass([], F(0), F(1), preset(), width, height))
    assert parsed.style["MarginV"] == margin
    assert parsed.style["Fontsize"] == ("30" if width == 540 else "60")


def test_karaoke_swaps_the_colors() -> None:
    style = preset(animation="karaoke", text_color="#FFFFFF", active_color="#2DD4BF")
    parsed = parse(build_ass([], F(0), F(1), style, 1080, 1920))
    assert parsed.style["PrimaryColour"] == hex_to_ass("#2DD4BF")
    assert parsed.style["SecondaryColour"] == hex_to_ass("#FFFFFF")


def test_bad_windows_are_refused() -> None:
    with pytest.raises(ValueError):
        build_ass([], F(2), F(2), preset(), 1080, 1920)
    with pytest.raises(ValueError):
        build_ass([], F(0), F(2), preset(), 0, 1920)


# --- events ---


def test_times_are_relative_to_the_short() -> None:
    parsed = parse(build_ass(cards_of(*HELLO), F(9), F(20), preset(), 1080, 1920))
    assert [(e.start, e.end, e.plain) for e in parsed.events] == [(100, 250, "Bună ziua tuturor")]


def test_cards_outside_the_short_are_left_out_and_edges_are_clipped() -> None:
    parsed = parse(build_ass(cards_of(*HELLO), F(10.5), F(11.2), preset(), 1080, 1920))
    assert [(e.start, e.end, e.plain) for e in parsed.events] == [(0, 70, "ziua tuturor")]
    assert parse(build_ass(cards_of(*HELLO), F(0), F(5), preset(), 1080, 1920)).events == []


def test_lines_are_broken_by_the_card() -> None:
    style = preset(max_chars_per_line=10)
    parsed = parse(build_ass(cards_of(*HELLO, style=style), F(10), F(20), style, 1080, 1920))
    assert parsed.events[0].plain == "Bună ziua\ntuturor"


def test_uppercase_keeps_the_romanian_letters() -> None:
    style = preset(uppercase=True)
    parsed = parse(
        build_ass(cards_of(("știu", 0, 1), ("ăsta", 1, 2)), F(0), F(5), style, 1080, 1920)
    )
    assert parsed.events[0].plain == "ȘTIU ĂSTA"


def test_fade_goes_on_the_card() -> None:
    style = preset(animation="fade")
    parsed = parse(build_ass(cards_of(*HELLO), F(10), F(20), style, 1080, 1920))
    assert len(parsed.events) == 1
    assert r"\fad(80,0)" in parsed.events[0].text and r"\fad(0,80)" in parsed.events[0].text


def test_the_active_word_gets_an_event_of_its_own_and_pop_comes_once() -> None:
    style = preset(animation="pop", active_color="#FFD400")
    parsed = parse(build_ass(cards_of(*HELLO), F(10), F(20), style, 1080, 1920))
    events = parsed.events
    assert [(e.start, e.end) for e in events] == [(0, 40), (40, 100), (100, 150)]
    assert all(e.plain == "Bună ziua tuturor" for e in events)
    active = color_tag("#FFD400")
    for event, word in zip(events, ["Bună", "ziua", "tuturor"], strict=True):
        assert rf"{{\1c{active}}}{word}" in event.text
    assert [r"\fscx80" in e.text for e in events] == [True, False, False]


def test_word_by_word_shows_one_more_word_each_time() -> None:
    style = preset(animation="word-by-word")
    events = parse(build_ass(cards_of(*HELLO), F(10), F(20), style, 1080, 1920)).events
    visible = [e.text.split(r"{\alpha&HFF&}")[0] for e in events]
    assert [TAG_RE.sub("", v).strip() for v in visible] == [
        "Bună",
        "Bună ziua",
        "Bună ziua tuturor",
    ]
    assert all(e.plain == "Bună ziua tuturor" for e in events)  # the layout never moves


@pytest.mark.parametrize("name", ["bold-pop", "clean", "karaoke"])
@pytest.mark.parametrize("seed", range(5))
def test_random_cards_give_ordered_events_and_exact_karaoke(name: str, seed: int) -> None:
    style = load_preset(name, PRESETS)
    rng = random.Random(seed)
    spoken: list[Word] = []
    clock = F(rng.randint(0, 300), 7)
    for _ in range(200):
        clock += F(rng.choice([0, 0, 1, 4]), 10)
        length = F(rng.randint(1, 60), 97)  # durations that don't fall on centiseconds
        spoken.append(
            Word(rng.choice(["da", "nu", "foarte", "bine,", "acum"]), clock, clock + length, "host")
        )
        clock += length
    cards, _ = group_cards(spoken, style, F(3, 10))
    start = cards[3].start + F(1, 7)  # a window that cuts a card in two
    end = cards[-4].end - F(1, 13)
    parsed = parse(build_ass(cards, start, end, style, 1080, 1920))
    events = parsed.events
    assert events
    assert all(0 <= e.start < e.end <= centiseconds(end - start) for e in events)
    assert all(a.end <= b.start for a, b in pairwise(events))
    if style.animation == "karaoke":
        for event in events:
            durations = [int(d) for d in re.findall(r"\\k(\d+)", event.text)]
            assert sum(durations) == event.end - event.start


# --- burned in ---


def gray_frame(video: Path, at: float, width: int, height: int) -> bytes:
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
    assert len(out.stdout) == width * height
    return out.stdout


@pytest.mark.media
def test_ffmpeg_burns_the_file_in(tmp_path: Path) -> None:
    width, height = 360, 640
    style = load_preset("bold-pop", PRESETS)
    cards = cards_of(("Bună", 0.2, 0.8), ("ziua", 0.8, 1.6), style=style)
    (tmp_path / "short.ass").write_text(
        build_ass(cards, F(0), F(2), style, width, height), encoding="utf-8"
    )
    source = tmp_path / "plain.mp4"
    burned = tmp_path / "burned.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c=gray:s={width}x{height}:r=25:d=2",
            "-pix_fmt",
            "yuv420p",
            str(source),
        ],
        check=True,
    )
    # A relative name avoids escaping a path inside the filter graph.
    result = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-i",
            source.name,
            "-vf",
            "subtitles=short.ass",
            "-pix_fmt",
            "yuv420p",
            burned.name,
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    with_text = gray_frame(burned, 1.0, width, height)
    without = gray_frame(source, 1.0, width, height)
    changed = sum(1 for a, b in zip(with_text, without, strict=True) if abs(a - b) > 40)
    assert changed > 500  # white letters with a black outline
    after = gray_frame(burned, 1.8, width, height)  # the card ended at 1.6 s
    assert sum(1 for a, b in zip(after, without, strict=True) if abs(a - b) > 40) < 50
