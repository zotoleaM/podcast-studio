from pathlib import Path

import pytest
from pydantic import BaseModel

from studio import fsutil
from studio.fsutil import atomic_write_text, write_model


class Sample(BaseModel):
    name: str


def test_atomic_write_creates_parents_and_leaves_no_temp_file(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b" / "file.txt"
    atomic_write_text(target, "conținut")
    assert target.read_text(encoding="utf-8") == "conținut"
    assert [p.name for p in target.parent.iterdir()] == ["file.txt"]


def test_atomic_write_keeps_the_old_file_if_the_rename_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "file.txt"
    target.write_text("vechi", encoding="utf-8")

    def fail(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(fsutil.os, "replace", fail)
    with pytest.raises(OSError):
        atomic_write_text(target, "nou")
    assert target.read_text(encoding="utf-8") == "vechi"


def test_write_model_writes_readable_romanian(tmp_path: Path) -> None:
    target = tmp_path / "model.json"
    write_model(target, Sample(name="Înregistrare"))
    assert "Înregistrare" in target.read_text(encoding="utf-8")
    assert Sample.model_validate_json(target.read_text(encoding="utf-8")).name == "Înregistrare"
