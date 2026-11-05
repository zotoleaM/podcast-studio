"""Atomic file writes: a reader never sees a half-written file in work/<job_id>/."""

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
