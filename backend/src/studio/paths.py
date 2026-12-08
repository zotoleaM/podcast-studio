"""Media paths for an FCPXML imported on another computer (docs/FCPXML.md, `paths.media_root_map`).

The map rewrites path prefixes, e.g. the repo on the ThinkPad to the repo on the Mac. Only whole
path components match, the longest prefix wins, and an empty map changes nothing. The paths are
POSIX on both systems (Ubuntu and macOS), so they are handled as text, never resolved here: the
media only has to exist at the new path on the computer that imports the file.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import quote


@dataclass(frozen=True)
class MappedPath:
    path: str
    # False only when the map isn't empty and no prefix matched: the caller warns about it.
    matched: bool


def map_media_path(path: str, root_map: Mapping[str, str]) -> MappedPath:
    """`path` with its longest matching prefix replaced; unchanged when nothing matches."""
    if not path.startswith("/"):
        raise ValueError(f"Media paths must be absolute: {path!r}")
    if not root_map:
        return MappedPath(path, matched=True)
    best: tuple[str, str] | None = None
    for source, target in root_map.items():
        prefix = _strip_slash(source)
        if _has_prefix(path, prefix) and (best is None or len(prefix) > len(best[0])):
            best = (prefix, _strip_slash(target))
    if best is None:
        return MappedPath(path, matched=False)
    prefix, target = best
    rest = path[len(prefix) :].lstrip("/")
    if not rest:
        return MappedPath(target, matched=True)
    return MappedPath(f"{target.rstrip('/')}/{rest}", matched=True)


def file_url(path: str) -> str:
    """An absolute `file://` URL, with spaces and other unsafe characters encoded."""
    if not path.startswith("/"):
        raise ValueError(f"Media paths must be absolute: {path!r}")
    return "file://" + quote(path, safe="/")


def _strip_slash(prefix: str) -> str:
    """ "/a/b/" and "/a/b" are the same prefix; "/" stays the root."""
    stripped = prefix.rstrip("/")
    return stripped or "/"


def _has_prefix(path: str, prefix: str) -> bool:
    if prefix == "/":
        return True
    return path == prefix or path.startswith(prefix + "/")
