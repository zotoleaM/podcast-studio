"""timeline.py: the multicam angles and the project spines on frames, before any XML."""

from fractions import Fraction

import pytest

from studio.models import ClipInfo, CutEntry, Source, Sync
from studio.pipeline.timeline import (
    AngleClip,
    SpineSegment,
    check_angles,
    check_spine,
    floor_to_frame,
    media_resolver,
    plan_angle,
    plan_spine,
)

FD = Fraction(1001, 30000)
F = FD  # one frame
SECOND_25 = Fraction(1, 25)


def clip(path: str, duration: Fraction) -> ClipInfo:
    return ClipInfo(
        path=path, kind="video", duration=f"{duration.numerator}/{duration.denominator}s"
    )


def camera(source_id: str, *clips: str) -> Source:
    return Source(id=source_id, kind="camera", clips=list(clips))


def sync_of(offsets: dict[str, Fraction], cfr: dict[str, str] | None = None) -> Sync:
    return Sync(
        offsets={key: f"{value.numerator}/{value.denominator}s" for key, value in offsets.items()},
        cfr_copies=cfr or {},
    )


def resolve(key: str) -> str:
    return f"/ep/{key.split('/', 1)[1]}"


def test_offsets_snap_to_the_nearest_frame() -> None:
    measured = 10 * F + Fraction(3, 10) * F
    angle = plan_angle(
        camera("cam", "a.mp4"),
        sync_of({"cam/a.mp4": measured}),
        {"a.mp4": clip("a.mp4", 100 * F)},
        resolve,
        FD,
    )
    assert angle == [
        AngleClip("cam/a.mp4", "/ep/a.mp4", 10 * F, Fraction(0), 100 * F, 10 * F - measured)
    ]
    assert abs(angle[0].sync_error) <= F / 2


def test_a_file_that_starts_before_zero_loses_its_head() -> None:
    angle = plan_angle(
        camera("cam", "a.mp4"),
        sync_of({"cam/a.mp4": -5 * F}),
        {"a.mp4": clip("a.mp4", 100 * F)},
        resolve,
        FD,
    )
    assert [(c.offset, c.start, c.duration, c.sync_error) for c in angle] == [
        (Fraction(0), 5 * F, 95 * F, Fraction(0))
    ]


def test_a_file_entirely_before_zero_is_left_out() -> None:
    angle = plan_angle(
        camera("cam", "a.mp4"),
        sync_of({"cam/a.mp4": -200 * F}),
        {"a.mp4": clip("a.mp4", 100 * F)},
        resolve,
        FD,
    )
    assert angle == []


def test_unsynced_or_unknown_files_are_left_out() -> None:
    angle = plan_angle(
        camera("cam", "a.mp4", "b.mp4", "c.mp4"),
        sync_of({"cam/a.mp4": Fraction(0), "cam/c.mp4": 200 * F}),
        {"a.mp4": clip("a.mp4", 100 * F), "b.mp4": clip("b.mp4", 100 * F)},
        resolve,
        FD,
    )
    assert [c.clip for c in angle] == ["cam/a.mp4"]


def test_split_files_follow_each_other_in_order() -> None:
    angle = plan_angle(
        camera("cam", "b.mp4", "a.mp4"),
        sync_of({"cam/a.mp4": Fraction(0), "cam/b.mp4": 100 * F}),
        {"a.mp4": clip("a.mp4", 100 * F), "b.mp4": clip("b.mp4", 50 * F)},
        resolve,
        FD,
    )
    assert [(c.clip, c.offset, c.duration) for c in angle] == [
        ("cam/a.mp4", Fraction(0), 100 * F),
        ("cam/b.mp4", 100 * F, 50 * F),
    ]
    assert check_angles({"cam": angle}, FD) == []


def test_a_hole_under_a_frame_is_closed_by_the_earlier_file() -> None:
    """The sub-frame join of a split recording must not flash black on the angle."""
    angle = plan_angle(
        camera("cam", "a.mp4", "b.mp4"),
        sync_of({"cam/a.mp4": Fraction(0), "cam/b.mp4": 100 * F + Fraction(6, 10) * F}),
        {"a.mp4": clip("a.mp4", 100 * F + Fraction(1, 10) * F), "b.mp4": clip("b.mp4", 50 * F)},
        resolve,
        FD,
    )
    first, second = angle
    assert first.end == second.offset == 101 * F
    assert first.padded == F
    assert check_angles({"cam": angle}, FD) == []


def test_a_real_gap_stays() -> None:
    angle = plan_angle(
        camera("cam", "a.mp4", "b.mp4"),
        sync_of({"cam/a.mp4": Fraction(0), "cam/b.mp4": 130 * F}),
        {"a.mp4": clip("a.mp4", 100 * F), "b.mp4": clip("b.mp4", 50 * F)},
        resolve,
        FD,
    )
    assert [(c.offset, c.end, c.padded) for c in angle] == [
        (Fraction(0), 100 * F, Fraction(0)),
        (130 * F, 180 * F, Fraction(0)),
    ]


def test_overlapping_files_are_trimmed_at_the_next_one() -> None:
    angle = plan_angle(
        camera("cam", "a.mp4", "b.mp4", "c.mp4"),
        sync_of({"cam/a.mp4": Fraction(0), "cam/b.mp4": 90 * F, "cam/c.mp4": 95 * F}),
        {
            "a.mp4": clip("a.mp4", 100 * F),
            "b.mp4": clip("b.mp4", 2 * F),  # inside a.mp4
            "c.mp4": clip("c.mp4", 50 * F),
        },
        resolve,
        FD,
    )
    assert [(c.clip, c.offset, c.end) for c in angle] == [
        ("cam/a.mp4", Fraction(0), 95 * F),
        ("cam/c.mp4", 95 * F, 145 * F),
    ]
    assert check_angles({"cam": angle}, FD) == []


def test_media_resolver_prefers_the_cfr_copy() -> None:
    sync = sync_of(
        {"phone/v.mov": Fraction(0), "cam/a.mp4": Fraction(0)},
        cfr={"phone/v.mov": "media/phone_v.mov"},
    )
    resolve_media = media_resolver("/Volumes/T7/ep01/", "/home/me/work/ep01", sync)
    assert resolve_media("phone/v.mov") == "/home/me/work/ep01/media/phone_v.mov"
    assert resolve_media("cam/a.mp4") == "/Volumes/T7/ep01/a.mp4"


def cut(angle: str | None, start: int, end: int, review: bool = False) -> CutEntry:
    return CutEntry(angle=angle, start=start * F, end=end * F, reason="speaker", review=review)


def test_main_spine_follows_the_cuts() -> None:
    spine = plan_spine([cut("wide", 0, 30), cut("a", 30, 90), cut(None, 90, 100)], FD)
    assert spine == [
        SpineSegment("wide", Fraction(0), Fraction(0), 30 * F),
        SpineSegment("a", 30 * F, 30 * F, 60 * F),
        SpineSegment(None, 90 * F, 90 * F, 10 * F),
    ]


def test_tight_spine_closes_the_gaps_but_keeps_the_source_times() -> None:
    spine = plan_spine([cut("a", 0, 30), cut("a", 40, 60, review=True), cut("b", 60, 90)], FD)
    assert spine == [
        SpineSegment("a", Fraction(0), Fraction(0), 30 * F),
        SpineSegment("a", 30 * F, 40 * F, 20 * F, review=True),
        SpineSegment("b", 50 * F, 60 * F, 30 * F),
    ]


def test_the_sub_frame_tail_of_the_sound_is_left_out() -> None:
    end = 100 * F + Fraction(1, 3) * F
    entries = [cut("a", 0, 50), CutEntry(angle="b", start=50 * F, end=end, reason="speaker")]
    spine = plan_spine(entries, FD)
    assert spine[-1].end == floor_to_frame(end, FD) == 100 * F
    assert check_spine(spine, angles_full("a", "b"), FD, floor_to_frame(end, FD)) == []


def test_contiguous_pieces_on_one_angle_become_one_segment() -> None:
    spine = plan_spine([cut("a", 0, 30), cut("a", 30, 60, review=True), cut("b", 60, 61)], FD)
    assert spine == [
        SpineSegment("a", Fraction(0), Fraction(0), 60 * F, review=True),
        SpineSegment("b", 60 * F, 60 * F, F),
    ]


def angles_full(*names: str, length: int = 200) -> dict[str, list[AngleClip]]:
    return {
        name: [
            AngleClip(f"{name}/x.mp4", "/x.mp4", Fraction(0), Fraction(0), length * F, Fraction(0))
        ]
        for name in names
    }


def test_a_good_spine_has_no_problems() -> None:
    spine = plan_spine([cut("a", 0, 30), cut("b", 30, 100), cut(None, 100, 120)], FD)
    assert check_spine(spine, angles_full("a", "b"), FD, 120 * F) == []


def test_coverage_across_split_files() -> None:
    angles = {
        "a": [
            AngleClip("a/1", "/1", Fraction(0), Fraction(0), 50 * F, Fraction(0)),
            AngleClip("a/2", "/2", 50 * F, Fraction(0), 50 * F, Fraction(0)),
        ]
    }
    assert check_spine(plan_spine([cut("a", 10, 90)], FD), angles, FD, 80 * F) == []


@pytest.mark.parametrize(
    ("spine", "kind"),
    [
        ([SpineSegment("a", Fraction(0), Fraction(0), Fraction(1, 7))], "alignment"),
        ([SpineSegment("a", F, F, 10 * F)], "continuity"),
        ([SpineSegment("a", Fraction(0), Fraction(0), 10 * F)], "continuity"),  # short of 20
        ([SpineSegment("a", Fraction(0), 190 * F, 20 * F)], "coverage"),
        ([SpineSegment("c", Fraction(0), Fraction(0), 20 * F)], "coverage"),
        (
            [
                SpineSegment("a", Fraction(0), Fraction(0), 20 * F),
                SpineSegment("a", 20 * F, 20 * F, Fraction(0)),
            ],
            "empty",
        ),
    ],
)
def test_check_spine_finds(spine: list[SpineSegment], kind: str) -> None:
    problems = check_spine(spine, angles_full("a"), FD, 20 * F)
    assert kind in {problem.kind for problem in problems}, problems


def test_check_spine_finds_a_hole_between_split_files() -> None:
    angles = {
        "a": [
            AngleClip("a/1", "/1", Fraction(0), Fraction(0), 50 * F, Fraction(0)),
            AngleClip("a/2", "/2", 60 * F, Fraction(0), 50 * F, Fraction(0)),
        ]
    }
    problems = check_spine(plan_spine([cut("a", 40, 70)], FD), angles, FD, 30 * F)
    assert [p.kind for p in problems] == ["coverage"]


def test_check_angles_finds_off_frame_values() -> None:
    angles = {"a": [AngleClip("a/1", "/1", SECOND_25, Fraction(0), 10 * F, Fraction(0))]}
    assert [p.kind for p in check_angles(angles, FD)] == ["alignment"]
