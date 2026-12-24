"""An archive is measured before anything in it is unpacked (#1738)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from app.reference.adapters import base
from app.reference.adapters.base import AdapterError
from app.reference.adapters.foundry import FoundryAdapter
from app.reference.adapters.open5e import Open5eAdapter
from app.reference.adapters.questboard import QuestboardAdapter
from tests.content_pack_support import qbpack_bytes

FIXTURES = Path(__file__).parent / "fixtures" / "reference"


def _zip_of(path: Path, *sources: Path) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for source in sources:
            archive.write(source, arcname=source.name)
    return path


def _foundry(tmp_path: Path):
    folder = FIXTURES / "foundry" / "dnd5e-invented-pack"
    return FoundryAdapter(), _zip_of(tmp_path / "f.zip", *folder.glob("*.json"))


def _open5e(tmp_path: Path):
    folder = FIXTURES / "open5e"
    pages = [folder / "creatures_page.json", folder / "spells_page.json"]
    return Open5eAdapter(), _zip_of(tmp_path / "o.zip", *pages)


def _native(tmp_path: Path):
    path = tmp_path / "q.qbpack"
    path.write_bytes(qbpack_bytes())
    return QuestboardAdapter(), path


@pytest.mark.parametrize("shape", [_foundry, _open5e, _native])
@pytest.mark.parametrize(
    ("limit", "said"),
    [("MAX_ARCHIVE_BYTES", "unpacks to more than"), ("MAX_ARCHIVE_MEMBERS", "files")],
)
def test_an_archive_over_a_limit_is_refused(tmp_path, monkeypatch, shape, limit, said):
    adapter, path = shape(tmp_path)
    _meta, records = adapter.read(path, system_hint=None)
    assert list(records)

    monkeypatch.setattr(base, limit, 1)
    with pytest.raises(AdapterError) as refused:
        _meta, records = adapter.read(path, system_hint=None)
        list(records)
    assert path.name in str(refused.value)
    assert said in str(refused.value)
    assert "smaller archives" in str(refused.value)


@pytest.mark.parametrize("shape", [_foundry, _open5e, _native])
@pytest.mark.parametrize("method", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_an_archive_that_cannot_be_measured_is_refused(tmp_path, shape, method):
    """``zipfile`` unpacks these whole, whatever size they declare."""
    adapter, path = shape(tmp_path)
    with zipfile.ZipFile(path) as archive:
        held = {name: archive.read(name) for name in archive.namelist()}
    with zipfile.ZipFile(path, "w", method) as archive:
        for name, data in held.items():
            archive.writestr(name, data)
    with pytest.raises(AdapterError, match="standard compression"):
        _meta, records = adapter.read(path, system_hint=None)
        list(records)
