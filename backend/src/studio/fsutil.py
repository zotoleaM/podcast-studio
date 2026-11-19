"""Files on disk: atomic writes, hidden files and folders that live on an external disk."""

import hashlib
import os
from pathlib import Path

from pydantic import BaseModel


def atomic_write_text(path: Path, text: str) -> None:
    """Write through `<name>.tmp` and rename, creating parent directories as needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_model(path: Path, model: BaseModel) -> None:
    """Write a pydantic model as indented JSON."""
    atomic_write_text(path, model.model_dump_json(indent=2) + "\n")


def cache_key(path: Path, *settings: str) -> str:
    """A key for a result computed from a file's content and the settings that shape it.

    Content, not mtime: rewriting audio.wav with the same sound must not redo an hour of work.
    """
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    for setting in settings:
        digest.update(b"\0" + setting.encode("utf-8"))
    return digest.hexdigest()[:32]


def is_hidden(path: Path, root: Path) -> bool:
    """True for anything under `root` with a name starting with "." (.DS_Store, ._clip.mp4, ...)."""
    return any(part.startswith(".") for part in path.relative_to(root).parts)


def visible_files(root: Path) -> list[Path]:
    """The files under `root` that are really part of the folder, sorted."""
    return sorted(path for path in root.rglob("*") if not is_hidden(path, root) and path.is_file())


def missing_disk(path: Path) -> str | None:
    """What is missing if `path` lives on a disk that isn't connected, or None.

    Either a link on the way to it points nowhere, or it is on a /Volumes/<disk> not mounted.
    """
    absolute = Path(os.path.abspath(path.expanduser()))
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current /= part
        if current.is_symlink() and not current.exists():
            return f"{current} → {os.readlink(current)}"
    if len(absolute.parts) > 2 and absolute.parts[1] == "Volumes":
        volume = Path(*absolute.parts[:3])
        if not volume.exists():
            return str(volume)
    return None
