"""paths.media_root_map: rewriting media paths for the computer that imports the FCPXML."""

import pytest

from studio.paths import MappedPath, file_url, map_media_path

UBUNTU = "/home/thinkpad/Desktop/projects/podcast-studio"
MAC = "/Users/me/Projects/podcast-studio"


def test_empty_map_leaves_the_path_unchanged() -> None:
    path = f"{UBUNTU}/work/ep01/media/cam.mov"
    assert map_media_path(path, {}) == MappedPath(path, matched=True)


def test_prefix_is_replaced() -> None:
    result = map_media_path(f"{UBUNTU}/work/ep01/media/cam.mov", {UBUNTU: MAC})
    assert result == MappedPath(f"{MAC}/work/ep01/media/cam.mov", matched=True)


def test_only_whole_components_match() -> None:
    result = map_media_path("/home/ab/cam.mp4", {"/home/a": "/Users/a"})
    assert result == MappedPath("/home/ab/cam.mp4", matched=False)


def test_longest_prefix_wins_whatever_the_order() -> None:
    root_map = {"/home/thinkpad": "/Users/me", UBUNTU: MAC}
    path = f"{UBUNTU}/work/a.mov"
    assert map_media_path(path, root_map).path == f"{MAC}/work/a.mov"
    assert map_media_path(path, dict(reversed(root_map.items()))).path == f"{MAC}/work/a.mov"
    assert map_media_path("/home/thinkpad/Videos/b.mp4", root_map).path == "/Users/me/Videos/b.mp4"


@pytest.mark.parametrize(("source", "target"), [(UBUNTU + "/", MAC), (UBUNTU, MAC + "/")])
def test_trailing_slashes_dont_matter(source: str, target: str) -> None:
    assert map_media_path(f"{UBUNTU}/x.mp4", {source: target}).path == f"{MAC}/x.mp4"


def test_the_prefix_itself_maps_to_the_target() -> None:
    assert map_media_path(UBUNTU, {UBUNTU: MAC}).path == MAC


def test_volume_paths_map_too() -> None:
    root_map = {"/media/thinkpad/T7_ssd": "/Volumes/T7_ssd"}
    result = map_media_path("/media/thinkpad/T7_ssd/podcast-studio/ep03/A.MP4", root_map)
    assert result == MappedPath("/Volumes/T7_ssd/podcast-studio/ep03/A.MP4", matched=True)


def test_root_prefix_matches_everything() -> None:
    assert map_media_path("/a/b.mp4", {"/": "/mnt/x"}).path == "/mnt/x/a/b.mp4"


def test_relative_paths_are_rejected() -> None:
    with pytest.raises(ValueError):
        map_media_path("work/a.mov", {UBUNTU: MAC})
    with pytest.raises(ValueError):
        file_url("work/a.mov")


@pytest.mark.parametrize(
    ("path", "url"),
    [
        ("/Volumes/T7_ssd/ep03/A.MP4", "file:///Volumes/T7_ssd/ep03/A.MP4"),
        ("/Users/me/My Movies/ep 1.mp4", "file:///Users/me/My%20Movies/ep%201.mp4"),
        (
            "/Users/me/Înregistrări/ș#1.mov",
            "file:///Users/me/%C3%8Enregistr%C4%83ri/%C8%99%231.mov",
        ),
    ],
)
def test_file_url_encodes_the_path(path: str, url: str) -> None:
    assert file_url(path) == url
