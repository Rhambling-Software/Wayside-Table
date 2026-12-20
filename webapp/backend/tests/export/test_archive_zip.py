"""The export zip on disk, read within bounds (#991 part 2, #1054).

``archive_zip`` is the only thing that touches an uploaded archive, so what
it refuses is what an import refuses. Every refusal here is one a hostile or
merely broken file can provoke: a size its header is honest about, a size it
lies about in either direction, many entries that are each small, an entry
count no export has, a password, two files of one name, and a file that is
not a zip at all. None of them is a 500, and none reads the entry to its end
to find out.

Then the upload: the limit is judged on ``Content-Length`` and on the bytes
as they arrive, the temp file is gone after every way a request can end, and
the routes say all of it as ``{"detail": …}``.

Since #1054 the import's file is read by the worker. Here its task runs in
the request (``conftest.import_read_at_once``) and ``import_answer`` reads
the job's end as the import's answer, so each refusal below is still the
sentence and the status it was; and the upload the worker read from is gone
after every one (``spools.gone()`` looks in the pending directory too). The
job, its routes and the limits are in ``test_import_jobs.py``.
"""

import asyncio
import bz2
import io
import json
import os
import struct
import warnings
import zipfile

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from starlette.requests import ClientDisconnect

from app.config import settings
from app.services import archive_zip, import_jobs, import_service, settings_service
from app.services.archive_zip import Archive, Refused
from tests.import_answer import import_answer

MB = 1024 * 1024
BOUNDARY = "qb-test-boundary"


# ── Builders ─────────────────────────────────────────────────────────────────


def _zip(entries: dict[str, bytes], compression=zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=compression) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _patch(content: bytes, name: str, *, size: int | None = None, flag: int = 0):
    """*content* with entry *name*'s headers rewritten: its declared
    uncompressed size, and bits set in its flags. Both headers, the local
    one and the directory's, so the file agrees with itself."""
    raw = bytearray(content)
    encoded = name.encode()
    found = 0
    for signature, flag_at, size_at, name_len_at, fixed in (
        (b"PK\x03\x04", 6, 22, 26, 30),
        (b"PK\x01\x02", 8, 24, 28, 46),
    ):
        at = raw.find(signature)
        while at >= 0:
            (name_len,) = struct.unpack_from("<H", raw, at + name_len_at)
            if bytes(raw[at + fixed : at + fixed + name_len]) == encoded:
                if size is not None:
                    struct.pack_into("<L", raw, at + size_at, size)
                if flag:
                    (flags,) = struct.unpack_from("<H", raw, at + flag_at)
                    struct.pack_into("<H", raw, at + flag_at, flags | flag)
                found += 1
            at = raw.find(signature, at + 4)
    assert found == 2, found
    return bytes(raw)


def _minimal(name: str = "The Salt Crown") -> dict:
    return {
        "schema_version": "17",
        "campaign": {"name": name},
        "members": [],
        "sessions": [],
        "milestones": [],
        "lore_entries": [],
        "lore_relationships": [],
        "npcs": [],
    }


def _export(data: dict | None = None, comment: bytes = b"") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps(data or _minimal()))
        zf.comment = comment
    return buf.getvalue()


def _padded_to(size: int) -> bytes:
    """A valid export of exactly *size* bytes: the zip's own comment is the
    padding, so it is still an archive an import reads."""
    bare = _export()
    assert 0 <= size - len(bare) <= 0xFFFF
    content = _export(comment=b"x" * (size - len(bare)))
    assert len(content) == size
    return content


def _open_fds() -> int:
    return len(os.listdir("/proc/self/fd"))


# ── An entry's size ──────────────────────────────────────────────────────────


def test_an_entry_over_its_cap_by_an_honest_header_is_refused_unread(monkeypatch):
    archive = Archive.from_bytes(_zip({"data.json": b" " * (2 * MB)}))
    monkeypatch.setattr(
        zipfile.ZipFile, "open", lambda *a, **k: pytest.fail("the entry was opened")
    )
    with pytest.raises(Refused) as refused:
        archive.read_json("data.json", MB)
    assert "'data.json' in this archive is larger than an import takes (1 MB)" in str(
        refused.value
    )


def test_data_json_has_a_fixed_cap_of_24_mb():
    """24 MB, not more, because of what parsing costs in a worker of 1 GB
    (#1054): see the constants in ``archive_zip``. The worst file found
    inside this cap and the value count measured about 309 MB while it was
    parsed. It was 8 MB while the backend, with half the memory, parsed it."""
    assert archive_zip.DATA_JSON_MAX_BYTES == 24 * MB
    # 25 MB of spaces around a valid document: a few kilobytes on the wire.
    content = _zip({"data.json": b" " * (25 * MB) + b"{}"})
    assert len(content) < 64 * 1024
    with pytest.raises(Refused, match="larger than an import takes"):
        Archive.from_bytes(content).read_json(
            "data.json", archive_zip.DATA_JSON_MAX_BYTES
        )


def test_a_header_that_declares_small_over_a_large_stream_is_refused():
    """The bomb #1054 is about: the directory says 10 bytes, the stream holds
    two megabytes. Whatever is read is counted, and never past the cap."""
    content = _patch(_zip({"data.json": b"a" * (2 * MB)}), "data.json", size=10)
    archive = Archive.from_bytes(content)
    held = io.BytesIO()
    with pytest.raises(Refused) as refused:
        archive.copy_to("data.json", held, MB)
    assert "Nothing was imported" in str(refused.value)
    assert len(held.getvalue()) <= 10


def test_a_header_that_declares_large_is_refused_before_it_is_read(monkeypatch):
    content = _patch(_zip({"data.json": b"{}"}), "data.json", size=3 * 1024 * MB)
    archive = Archive.from_bytes(content)
    monkeypatch.setattr(
        zipfile.ZipFile, "open", lambda *a, **k: pytest.fail("the entry was opened")
    )
    with pytest.raises(Refused, match="larger than an import takes"):
        archive.read_bytes("data.json", 8 * MB)


def test_a_header_that_declares_more_than_the_stream_holds_is_refused():
    content = _patch(
        _zip({"picture.png": b"p" * 100}, zipfile.ZIP_STORED), "picture.png", size=5000
    )
    with pytest.raises(Refused, match="picture.png"):
        Archive.from_bytes(content).read_bytes("picture.png", MB)


def test_an_entry_within_its_cap_is_read_whole():
    archive = Archive.from_bytes(_zip({"a.bin": b"abc" * 50_000}), budget_bytes=MB)
    assert archive.read_bytes("a.bin", MB) == b"abc" * 50_000
    held = io.BytesIO()
    assert archive.copy_to("a.bin", held, MB) == 150_000
    assert held.getvalue() == b"abc" * 50_000


# ── The total ────────────────────────────────────────────────────────────────


def test_many_small_entries_cannot_pass_the_total():
    """Each is under its own cap. Together they are over the archive's."""
    entries = {f"media/lore/{n}.png": b"\0" * 100_000 for n in range(10)}
    archive = Archive.from_bytes(_zip(entries), budget_bytes=450_000)
    for n in range(4):
        assert len(archive.read_bytes(f"media/lore/{n}.png", MB)) == 100_000
    with pytest.raises(Refused) as refused:
        archive.read_bytes("media/lore/4.png", MB)
    assert "unpacks to more than" in str(refused.value)


def test_reading_one_entry_again_is_charged_again():
    """An archive whose entries overlap is the same bytes many times over; so
    is one entry read twice. The total counts what was produced."""
    archive = Archive.from_bytes(_zip({"a": b"\0" * 100_000}), budget_bytes=250_000)
    archive.read_bytes("a", MB)
    archive.read_bytes("a", MB)
    with pytest.raises(Refused, match="unpacks to more than"):
        archive.read_bytes("a", MB)


# ── The entry count ──────────────────────────────────────────────────────────


def _many(count: int) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        for n in range(count):
            zf.writestr(str(n), b"")
    return buf.getvalue()


def test_an_archive_with_too_many_entries_is_refused_before_it_is_listed(monkeypatch):
    content = _many(archive_zip.MAX_ENTRIES + 1)

    def never(*args, **kwargs):
        pytest.fail("zipfile read the directory of an archive that is too long")

    monkeypatch.setattr(zipfile, "ZipFile", never)
    with pytest.raises(Refused) as refused:
        Archive(io.BytesIO(content), MB)
    assert "more than 20,000 files" in str(refused.value)


def test_the_most_entries_an_archive_may_have_is_read():
    assert archive_zip.MAX_ENTRIES == 20_000
    archive = Archive.from_bytes(_many(archive_zip.MAX_ENTRIES))
    assert archive.has("19999")


def test_a_zip64_archive_declares_its_count_in_the_second_record(monkeypatch):
    """Past 65,535 entries the end record holds a sentinel and the number is
    in the zip64 one. It is still read before anything is listed."""
    content = _many(70_000)
    monkeypatch.setattr(
        zipfile, "ZipFile", lambda *a, **k: pytest.fail("the directory was read")
    )
    with pytest.raises(Refused, match="more than 20,000 files"):
        Archive(io.BytesIO(content), MB)


def test_a_count_the_file_lies_about_is_caught_when_it_is_listed(monkeypatch):
    """The end record is the file's word. ``zipfile`` reads entries until the
    directory's bytes run out, so the listing is counted as well, and the
    directory's size is what bounds how much there is to list."""
    monkeypatch.setattr(archive_zip, "MAX_ENTRIES", 50)
    raw = bytearray(_many(60))
    end = raw.rfind(b"PK\x05\x06")
    struct.pack_into("<HH", raw, end + 8, 5, 5)
    with pytest.raises(Refused, match="more than 50 files"):
        Archive(io.BytesIO(bytes(raw)), MB)

    monkeypatch.setattr(archive_zip, "MAX_DIRECTORY_BYTES", 1000)
    with pytest.raises(Refused, match="more than 50 files"):
        Archive(io.BytesIO(_many(40)), MB)


# ── What an export never is ──────────────────────────────────────────────────


def test_an_encrypted_entry_refuses_the_archive():
    content = _patch(_zip({"data.json": b"{}", "x": b"y"}), "x", flag=0x1)
    with pytest.raises(Refused, match="password-protected"):
        Archive.from_bytes(content)


def test_two_entries_of_one_name_refuse_the_archive():
    buf = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("data.json", "{}")
            zf.writestr("data.json", '{"schema_version": "17"}')
    with pytest.raises(Refused, match="two files named 'data.json'"):
        Archive.from_bytes(buf.getvalue())


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"not a zip",
        b"PK\x05\x06" + b"\0" * 10,
        _zip({"data.json": b"{}"})[:-30],
        b"PK\x05\x06" + b"\xff" * 18,
    ],
    ids=["empty", "text", "short end record", "cut short", "sentinels, no zip64"],
)
def test_a_file_that_is_not_a_zip_is_a_refusal(content):
    with pytest.raises(Refused) as refused:
        Archive.from_bytes(content)
    assert str(refused.value) == "Uploaded file is not a valid zip archive."


def test_a_damaged_entry_is_a_refusal_not_an_error():
    content = bytearray(_zip({"a.bin": b"honest bytes" * 100}, zipfile.ZIP_STORED))
    at = content.find(b"honest bytes")
    content[at : at + 6] = b"forged"
    with pytest.raises(Refused, match="'a.bin' in this archive is damaged"):
        Archive.from_bytes(bytes(content)).read_bytes("a.bin", MB)

    garbled = bytearray(_zip({"a.bin": os.urandom(4000)}))
    at = garbled.find(b"a.bin") + 5
    garbled[at : at + 200] = b"\xff" * 200
    with pytest.raises(Refused, match="damaged"):
        Archive.from_bytes(bytes(garbled)).read_bytes("a.bin", MB)


def test_a_name_that_is_not_there_or_not_text():
    archive = Archive.from_bytes(_zip({"data.json": b"{}"}))
    assert archive.has("data.json")
    assert not archive.has("media/lore/0.png")
    # ``data.json`` names a page's picture, and anyone can edit it.
    assert not archive.has(["media/lore/0.png"])
    assert not archive.has(None)
    with pytest.raises(Refused, match="no file named"):
        archive.read_bytes("media/lore/0.png", MB)


def test_a_refusal_is_the_imports_own():
    """One class with ``import_service.ImportError``, so the route's one
    ``except`` turns it into a 422."""
    assert issubclass(Refused, import_service.ImportError)


# ── data.json as JSON ────────────────────────────────────────────────────────


def test_json_that_is_not_json_is_refused_in_the_old_words():
    for content in (b"{not json", b"\xff\xfe{}"):
        with pytest.raises(Refused, match="data.json is not valid JSON"):
            Archive.from_bytes(_zip({"data.json": content})).read_json("data.json", MB)


def test_json_nested_past_the_parsers_depth_is_refused():
    content = _zip({"data.json": b"[" * 200_000 + b"]" * 200_000})
    with pytest.raises(Refused, match="nested too deeply"):
        Archive.from_bytes(content).read_json("data.json", MB)


def test_json_with_more_values_than_an_import_reads_is_refused_unparsed(monkeypatch):
    """Size alone does not bound what parsing costs: every ``[]`` is three
    bytes in the file and a list in memory. Counted before it is parsed."""
    assert archive_zip.DATA_JSON_MAX_VALUES == 1_200_000
    content = _zip({"data.json": b"[" + b"[]," * 610_000 + b"0]"})
    monkeypatch.setattr(json, "loads", lambda *a, **k: pytest.fail("it was parsed"))
    with pytest.raises(Refused) as refused:
        Archive.from_bytes(content).read_json("data.json", 8 * MB)
    assert str(refused.value) == (
        "data.json holds more than an import reads (1,200,000 values). "
        "Nothing was imported."
    )


def test_exactly_the_most_values_is_read_and_one_more_is_not():
    most = archive_zip.DATA_JSON_MAX_VALUES
    # One opening bracket, then a comma between each pair of numbers.
    at_the_bound = b"[" + b"1," * (most - 1) + b"1]"
    assert archive_zip.count_json_values(at_the_bound) == most
    parsed = Archive.from_bytes(_zip({"data.json": at_the_bound})).read_json(
        "data.json", 8 * MB
    )
    assert len(parsed) == most
    with pytest.raises(Refused, match="holds more than an import reads"):
        Archive.from_bytes(_zip({"data.json": b"[" + b"1," * most + b"1]"})).read_json(
            "data.json", 8 * MB
        )


def test_values_are_counted_outside_strings_only():
    """A value is a comma, a colon or an opening bracket that JSON means. The
    same characters in a transcript are text."""
    count = archive_zip.count_json_values
    assert count(b'{"a": [1, 2, {"b": null}]}') == 7
    assert count(b'{"a, b: [x]{": [1, "c,d", {"e\\"f,": null}]}') == 7
    assert count(b'"a string, alone: [not] {structure}"') == 0
    # A string cut off at the end of the file is a string to its end.
    assert count(b'["never closed, : [ {') == 1
    assert count(b'["ends in a backslash\\') == 1
    # Stopping early says "over" and no more.
    assert count(b"[" * 50, stop_after=10) == 11
    assert count(b"[" * 5, stop_after=10) == 5


def test_a_file_that_is_mostly_prose_is_as_many_values_as_it_has_fields():
    """Twenty-odd megabytes of transcript with a comma and a colon on every
    line is a handful of values, and is read."""
    line = (
        "Priya: we pay, then, the harbour toll, and ask, again, about it \U0001f600\n"
    )
    data = {"schema_version": "17", "sessions": [{"transcript": line * 16_000}] * 21}
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode()
    assert 21 * MB < len(raw) < 24 * MB
    # Enough of them that the quick total cannot settle it: the strings have
    # to be looked past.
    assert raw.count(b",") + raw.count(b":") > archive_zip.DATA_JSON_MAX_VALUES
    assert archive_zip.count_json_values(raw) < 100
    parsed = Archive.from_bytes(_zip({"data.json": raw})).read_json(
        "data.json", archive_zip.DATA_JSON_MAX_BYTES
    )
    assert len(parsed["sessions"]) == 21


@pytest.mark.parametrize(
    "raw",
    [
        b'"' + b'\\"' * 2_000_000 + b",:" * 250_000,
        b'"' + b'\\"' * 2_000_000 + b"\\",
        b'"\\' * 2_000_000,
        b'"' + b'\\\n"x' * 1_000_000 + b"\\",
        b'"' * 4_000_000 + b"," * 500_000,
        b'"",' * 1_400_000,
    ],
    ids=[
        "escaped quotes, never closed",
        "ends on a lone backslash",
        "quote, backslash",
        "backslash, newline",
        "nothing but quotes",
        "empty strings",
    ],
)
def test_counting_is_one_pass_whatever_the_file_holds(raw):
    """The count runs on every upload before anything else looks at the
    JSON, so it must not be the expensive thing: a pattern that can fail from
    a quote is tried again from every later quote, and four megabytes of them
    is hours. Each of these is seconds at the worst."""
    import time

    started = time.monotonic()
    archive_zip.count_json_values(raw, archive_zip.DATA_JSON_MAX_VALUES)
    assert time.monotonic() - started < 30


def test_json_within_its_bounds_is_read():
    data = {"schema_version": "17", "campaign": {"name": "Ünïcode, and commas"}}
    content = _zip({"data.json": json.dumps(data, ensure_ascii=False).encode()})
    assert Archive.from_bytes(content).read_json("data.json", MB) == data


# ── Writing ──────────────────────────────────────────────────────────────────


def test_write_json_writes_what_dumps_would():
    data = {"name": "Ünïcode ☃", "rows": [1, 2.5, None, {"deep": [True]}], "empty": {}}
    spool = io.BytesIO()
    size = archive_zip.write_zip(
        spool, lambda zf: archive_zip.write_json(zf, "data.json", data)
    )
    assert size == len(spool.getvalue())
    written = zipfile.ZipFile(spool).read("data.json")
    assert written == json.dumps(data, ensure_ascii=False, indent=2).encode()


# ── Receiving an upload ──────────────────────────────────────────────────────


def _multipart(content: bytes, filename: str = "export.zip", field: str = "file"):
    head = (
        f"--{BOUNDARY}\r\n"
        f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
        "Content-Type: application/zip\r\n\r\n"
    ).encode()
    return head + content + f"\r\n--{BOUNDARY}--\r\n".encode()


class _Body:
    """An ASGI request body, handed over a piece at a time, that counts how
    much of it was asked for."""

    def __init__(self, body: bytes, piece: int = 1000):
        self.pieces = [body[n : n + piece] for n in range(0, len(body), piece)] or [b""]
        self.taken = 0

    async def receive(self):
        piece = self.pieces.pop(0)
        self.taken += len(piece)
        return {"type": "http.request", "body": piece, "more_body": bool(self.pieces)}


def _request(body: _Body, *, length: int | None, content_type: str | None = None):
    headers = [
        (
            b"content-type",
            (content_type or f"multipart/form-data; boundary={BOUNDARY}").encode(),
        )
    ]
    if length is not None:
        headers.append((b"content-length", str(length).encode()))
    scope = {"type": "http", "method": "POST", "path": "/", "headers": headers}
    return Request(scope, body.receive)


@pytest.fixture
def spools(monkeypatch, tmp_path, media_root):
    """Every spool file made during the test, in a directory of their own,
    and every import's upload, in the pending directory (#1054). ``gone()``
    is the claim: each is closed, and both directories are empty."""
    made = []
    real = archive_zip.new_spool
    spool_dir = tmp_path / "spool"
    spool_dir.mkdir()
    monkeypatch.setattr(settings, "transfer_spool_dir", str(spool_dir))

    def recording():
        spool = real()
        made.append(spool)
        return spool

    monkeypatch.setattr(archive_zip, "new_spool", recording)
    real_upload = import_jobs.open_receiving

    def recording_upload(job_id):
        upload = real_upload(job_id)
        made.append(upload)
        return upload

    monkeypatch.setattr(import_jobs, "open_receiving", recording_upload)

    class Spools:
        files = made

        @staticmethod
        def gone() -> bool:
            assert made, "nothing was spooled"
            assert all(spool.closed for spool in made)
            assert os.listdir(spool_dir) == []
            pending = import_jobs.pending_dir()
            assert not pending.exists() or os.listdir(pending) == []
            return True

    return Spools


async def test_an_upload_is_spooled_to_disk_whole(spools):
    content = os.urandom(300_000)
    body = _Body(_multipart(content))
    upload = await archive_zip.spool_upload(_request(body, length=None), MB)
    assert (upload.filename, upload.size) == ("export.zip", 300_000)
    upload.file.seek(0)
    assert upload.file.read() == content
    # Anonymous: on disk, and under no name.
    assert os.listdir(settings.transfer_spool_dir) == []
    upload.file.close()
    assert spools.gone()


async def test_exactly_the_limit_passes_and_one_byte_more_does_not(spools):
    limit = 50_000
    for with_length in (True, False):
        raw = _multipart(b"z" * limit)
        upload = await archive_zip.spool_upload(
            _request(_Body(raw), length=len(raw) if with_length else None), limit
        )
        assert upload.size == limit
        upload.file.close()

        raw = _multipart(b"z" * (limit + 1))
        with pytest.raises(HTTPException) as refused:
            await archive_zip.spool_upload(
                _request(_Body(raw), length=len(raw) if with_length else None), limit
            )
        assert refused.value.status_code == 413
    assert spools.gone()


async def test_a_declared_length_over_the_limit_is_refused_before_a_byte_is_read():
    body = _Body(_multipart(b"z" * 500_000))
    before = _open_fds()
    with pytest.raises(HTTPException) as refused:
        await archive_zip.spool_upload(_request(body, length=500_300), 100_000)
    assert refused.value.status_code == 413
    assert body.taken == 0
    assert _open_fds() == before
    assert refused.value.detail.startswith("This file is larger than the ")


async def test_a_chunked_upload_over_the_limit_is_refused_as_it_arrives(spools):
    """No ``Content-Length`` to judge, so the running count is the only
    guard: it stops within a piece of going over, and writes none of it."""
    limit = 100_000
    body = _Body(_multipart(b"z" * 900_000), piece=4000)
    before = _open_fds()
    with pytest.raises(HTTPException) as refused:
        await archive_zip.spool_upload(_request(body, length=None), limit)
    assert refused.value.status_code == 413
    assert limit < body.taken <= limit + 8000
    assert spools.gone()
    assert _open_fds() == before


async def test_a_length_that_lies_small_is_still_caught_by_the_count(spools):
    body = _Body(_multipart(b"z" * 900_000))
    with pytest.raises(HTTPException) as refused:
        await archive_zip.spool_upload(_request(body, length=500), 100_000)
    assert refused.value.status_code == 413
    assert spools.gone()


async def test_other_parts_of_the_form_cannot_carry_past_the_limit(spools):
    """Only the file is kept, but a body is bounded whatever is in it."""
    filler = (
        f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="note"\r\n\r\n'
    ).encode() + b"n" * 900_000
    body = _Body(filler + b"\r\n" + _multipart(b"zip"))
    with pytest.raises(HTTPException) as refused:
        await archive_zip.spool_upload(_request(body, length=None), 100_000)
    assert refused.value.status_code == 413
    assert spools.gone()


async def test_an_upload_that_is_not_a_zip_by_name_is_refused_unspooled(spools):
    body = _Body(_multipart(b"z" * 200_000, filename="export.txt"))
    with pytest.raises(HTTPException) as refused:
        await archive_zip.spool_upload(_request(body, length=None), MB)
    assert refused.value.status_code == 422
    assert (
        refused.value.detail
        == "That file isn't a .zip archive. Choose the export's .zip file."
    )
    # Refused at the part's headers: the file's bytes were never asked for.
    assert body.taken <= 1000
    assert spools.gone()


async def test_a_form_with_no_file_and_a_body_that_is_no_form(spools):
    with pytest.raises(HTTPException) as refused:
        await archive_zip.spool_upload(
            _request(_Body(_multipart(b"zip", field="other")), length=None), MB
        )
    assert refused.value.status_code == 422
    assert "You didn't upload a file" in refused.value.detail
    assert spools.gone()

    for content_type in ("application/json", "multipart/form-data"):
        with pytest.raises(HTTPException) as refused:
            await archive_zip.spool_upload(
                _request(_Body(b"{}"), length=2, content_type=content_type), MB
            )
        assert refused.value.status_code == 422

    with pytest.raises(HTTPException) as refused:
        await archive_zip.spool_upload(
            _request(_Body(b"this is not multipart at all"), length=None), MB
        )
    assert refused.value.status_code == 422
    assert spools.gone()


async def test_a_client_that_goes_away_leaves_nothing(spools):
    async def receive():
        return {"type": "http.disconnect"}

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": [
            (b"content-type", f"multipart/form-data; boundary={BOUNDARY}".encode())
        ],
    }

    with pytest.raises(ClientDisconnect):
        await archive_zip.spool_upload(Request(scope, receive), MB)
    assert spools.gone()


# ── The response ─────────────────────────────────────────────────────────────


async def _send_through(response, send):
    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {"type": "http", "method": "GET", "path": "/", "headers": []}
    scope["asgi"] = {"version": "3.0", "spec_version": "2.4"}
    await response(scope, receive, send)


async def test_a_spooled_response_says_its_length_and_closes_its_file():
    spool = io.BytesIO(os.urandom(700_000))
    sent = []

    async def send(message):
        sent.append(message)

    response = archive_zip.SpoolResponse(
        spool, 700_000, filename="The_Crown_export.zip"
    )
    await _send_through(response, send)
    headers = dict(sent[0]["headers"])
    assert headers[b"content-length"] == b"700000"
    assert headers[b"content-disposition"] == (
        b'attachment; filename="The_Crown_export.zip"'
    )
    assert headers[b"content-type"] == b"application/zip"
    assert sum(len(m.get("body", b"")) for m in sent[1:]) == 700_000
    assert spool.closed


async def test_a_response_the_client_abandons_closes_its_file():
    spool = io.BytesIO(os.urandom(700_000))
    calls = 0

    async def send(message):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise OSError("the client went away")

    response = archive_zip.SpoolResponse(spool, 700_000, filename="x.zip")
    with pytest.raises(Exception):
        await _send_through(response, send)
    assert spool.closed


# ── The import route ─────────────────────────────────────────────────────────


@pytest.fixture
def limit(monkeypatch):
    """Set the import limit for a test, in bytes: megabytes are too coarse
    to build files against."""

    def set_to(size: int) -> None:
        async def limit_bytes(db):
            return size

        monkeypatch.setattr(
            settings_service, "get_campaign_import_limit_bytes", limit_bytes
        )

    return set_to


async def _post(api, content: bytes, filename: str = "export.zip"):
    return import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": (filename, content, "application/zip")},
        )
    )


async def test_the_route_takes_a_file_of_exactly_the_limit(api, limit, spools):
    limit(4000)
    response = await _post(api, _padded_to(4000))
    assert response.status_code == 201, response.text
    assert response.json()["name"] == "The Salt Crown"
    assert spools.gone()


async def test_the_route_refuses_one_byte_more_with_a_413_in_words(api, limit, spools):
    limit(4000)
    response = await _post(api, _padded_to(4001))
    assert response.status_code == 413
    assert list(response.json()) == ["detail"]
    assert response.json()["detail"].startswith("This file is larger than the ")
    assert spools.gone()


async def test_the_default_limit_is_a_gigabyte_and_said_in_megabytes(db):
    assert await settings_service.get_campaign_import_limit_bytes(db) == 1024 * MB
    assert archive_zip.too_large(1024 * MB).detail == (
        "This file is larger than the 1,024 MB limit on imports. "
        "An administrator can raise it in Admin → Import a campaign."
    )


async def test_the_route_refuses_a_chunked_upload_with_no_length(api, limit, spools):
    limit(100_000)
    raw = _multipart(b"z" * 900_000)

    async def pieces():
        for n in range(0, len(raw), 10_000):
            yield raw[n : n + 10_000]

    response = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            content=pieces(),
            headers={"content-type": f"multipart/form-data; boundary={BOUNDARY}"},
        )
    )
    assert "content-length" not in response.request.headers
    assert response.status_code == 413
    assert "larger than" in response.json()["detail"]
    assert spools.gone()


async def test_the_route_refuses_a_data_json_that_unpacks_past_its_cap(api, spools):
    """#1054: a few kilobytes of zip, 25 MB of ``data.json``. It was read
    whole, with no cap, and parsed."""
    content = _zip({"data.json": b" " * (25 * MB) + json.dumps(_minimal()).encode()})
    assert len(content) < 64 * 1024
    response = await _post(api, content)
    assert response.status_code == 422, response.text
    assert response.json() == {
        "detail": (
            "'data.json' in this archive is larger than an import takes (24 MB). "
            "Nothing was imported."
        )
    }
    assert spools.gone()


async def test_the_route_refuses_an_archive_that_unpacks_past_the_limit(
    api, limit, spools
):
    """The limit is the upload's and the unpacked total's both: a file under
    it that unpacks to more is refused the same."""
    content = _zip({"data.json": b" " * 200_000 + json.dumps(_minimal()).encode()})
    limit(100_000)
    assert len(content) < 100_000
    response = await _post(api, content)
    assert response.status_code == 422
    assert "unpacks to more than" in response.json()["detail"]
    assert spools.gone()


@pytest.mark.parametrize(
    "content, said",
    [
        (b"not a zip", "not a valid zip archive"),
        (_zip({"README.md": b"# old"}), "does not contain a data.json"),
        (
            _patch(_zip({"data.json": b"{}", "x": b"y"}), "x", flag=0x1),
            "password-protected",
        ),
        (_zip({"data.json": b"[" * 200_000}), "nested too deeply"),
        (_zip({"data.json": b'["a list, not an export"]'}), "must hold one object"),
        (_zip({"data.json": b"null"}), "must hold one object"),
    ],
    ids=["not a zip", "no data.json", "encrypted", "too deep", "a list", "null"],
)
async def test_the_route_refuses_in_words_and_leaves_no_file(
    api, spools, content, said
):
    response = await _post(api, content)
    assert response.status_code == 422, response.text
    assert said in response.json()["detail"]
    assert "Traceback" not in response.text
    assert spools.gone()


async def test_a_picture_over_its_cap_is_refused_by_its_page(api, spools, monkeypatch):
    monkeypatch.setattr(settings, "media_max_upload_bytes", 5000)
    data = _minimal()
    data["lore_entries"] = [
        {
            "key": "0",
            "title": "Illustrated Mira",
            "entry_type": "npc",
            "body": "",
            "image_asset_path": "media/lore/0.png",
        }
    ]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps(data))
        zf.writestr("media/lore/0.png", b"\0" * 6000)
    response = await _post(api, buf.getvalue())
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail.startswith(
        "Lore entry 'Illustrated Mira' has an invalid bundled image"
    )
    assert "larger than an import takes" in detail
    assert spools.gone()


async def test_an_error_in_the_middle_of_an_import_leaves_no_file(
    api, spools, monkeypatch
):
    async def breaks(archive, *args, **kwargs):
        assert archive.has("data.json")
        raise RuntimeError("the database went away")

    monkeypatch.setattr(import_service, "import_campaign", breaks)
    response = await _post(api, _export())
    # The job's end, in words of ours: the exception is the log's.
    assert response.status_code == 500
    assert response.json() == {"detail": import_jobs.OURS[1]}
    assert spools.gone()


# ── The export route ─────────────────────────────────────────────────────────


async def test_an_export_is_built_on_disk_and_sent_with_its_length(api, world, spools):
    response = await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/export")
    assert response.status_code == 200, response.text
    assert response.headers["content-length"] == str(len(response.content))
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"].startswith('attachment; filename="')
    assert response.headers["content-disposition"].endswith('_export.zip"')
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert archive.testzip() is None
    data = json.loads(archive.read("data.json"))
    assert data["campaign"]["name"] == world.campaign.name
    # Written as it always was: two-space indents, nothing escaped.
    assert archive.read("data.json") == (
        json.dumps(data, ensure_ascii=False, indent=2).encode()
    )
    assert len(spools.files) == 1
    assert spools.gone()


async def test_an_export_comes_back_through_an_import(api, world, spools):
    exported = await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/export")
    response = await _post(api, exported.content)
    assert response.status_code == 201, response.text
    assert response.json()["name"] == world.campaign.name
    assert len(spools.files) == 2
    assert spools.gone()


async def test_an_error_in_the_middle_of_an_export_leaves_no_file(
    api, world, spools, monkeypatch
):
    def breaks(zf, name, data):
        zf.writestr("README.md", "half an export")
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(archive_zip, "write_json", breaks)
    with pytest.raises(RuntimeError, match="the disk went away"):
        await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/export")
    assert spools.gone()


# -- Finding 1: an entry compressed in a way an export never uses -------------
#
# ``zipfile`` decompresses a bzip2 or LZMA block whole before truncating it to
# the declared size, so the bounded reader cannot stop it: a tiny entry that
# declares two bytes but holds a block of 800 MB of zeros takes all 800 MB.
# The export writes only stored and deflated entries, so anything else is
# refused at ``Archive`` construction, before a byte is read.


def _one_entry(name, data, method):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=method) as zf:
        zf.writestr(name, data)
    return buf.getvalue()


@pytest.mark.parametrize(
    "method, label",
    [(zipfile.ZIP_BZIP2, "bzip2"), (zipfile.ZIP_LZMA, "LZMA")],
)
def test_an_entry_not_stored_or_deflated_is_refused_before_any_read(
    method, label, monkeypatch
):
    content = _one_entry("data.json", b'{"schema_version": "17"}' * 500, method)
    # Prove it never reaches a read: opening an entry would fail loudly.
    monkeypatch.setattr(
        zipfile.ZipFile, "open", lambda *a, **k: pytest.fail("an entry was opened")
    )
    with pytest.raises(Refused) as refused:
        Archive.from_bytes(content)
    assert "compressed in a way a Quest Board export never uses" in str(refused.value)


def test_a_bzip2_bomb_is_refused_without_decompressing():
    """A 60 MB block of zeros in a kilobyte of bzip2, declaring two bytes. The
    old reader decompressed the block whole first; this one never opens it."""
    payload = bz2.compress(b"\0" * (60 * MB))
    assert len(payload) < 4096
    name = b"data.json"
    lh = (
        struct.pack(
            "<4sHHHHHLLLHH",
            b"PK\x03\x04",
            46,
            0,
            12,
            0,
            0,
            0,
            len(payload),
            2,
            len(name),
            0,
        )
        + name
    )
    cd = (
        struct.pack(
            "<4sHHHHHHLLLHHHHHLL",
            b"PK\x01\x02",
            46,
            46,
            0,
            12,
            0,
            0,
            0,
            len(payload),
            2,
            len(name),
            0,
            0,
            0,
            0,
            0,
            0,
        )
        + name
    )
    end = struct.pack(
        "<4sHHHHLLH", b"PK\x05\x06", 0, 0, 1, 1, len(cd), len(lh) + len(payload), 0
    )
    content = lh + payload + cd + end
    assert len(content) < 4096
    with pytest.raises(Refused, match="compressed in a way"):
        Archive.from_bytes(content).read_json(
            "data.json", archive_zip.DATA_JSON_MAX_BYTES
        )


# -- Finding 2: the directory pre-check reads what zipfile will act on --------
#
# ``zipfile`` consults a zip64 record whenever a locator sits before the end
# record, not only when the classic record holds the 0xFFFF sentinels. So a
# file whose classic record says "1 entry" but which carries a locator and a
# zip64 record saying 400,000 is read by ``zipfile`` as 400,000. The pre-check
# must read the same number, or it is a hole that lets the bomb through.


def _zipfile_directory(raw):
    endrec = zipfile._EndRecData(io.BytesIO(raw))
    if endrec is None:
        return None
    return endrec[zipfile._ECD_ENTRIES_TOTAL], endrec[zipfile._ECD_SIZE]


def _as_zip64(n, classic_count=None):
    """A real ``n``-entry zip rewritten into the zip64 layout: a zip64 end
    record and its locator in front of the classic end record. ``zipfile``
    emits a zip64 end record only past 65,535 entries, so it is crafted here,
    the way a real zip64 file is laid out. ``classic_count`` overrides the
    classic record's (count, size) fields; the default is the 0xFFFF /
    0xFFFFFFFF sentinels of a genuine zip64 file."""
    classic = _zip({f"f{i}": b"" for i in range(n)}, compression=zipfile.ZIP_STORED)
    at = classic.rfind(b"PK\x05\x06")
    count = struct.unpack_from("<H", classic, at + 10)[0]
    size = struct.unpack_from("<L", classic, at + 12)[0]
    offset = struct.unpack_from("<L", classic, at + 16)[0]
    body = classic[:at]
    record = struct.pack(
        "<4sQHHLLQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, count, count, size, offset
    )
    locator = struct.pack("<4sLQL", b"PK\x06\x07", 0, len(body), 1)
    ec, es = classic_count or (0xFFFF, 0xFFFFFFFF)
    end = struct.pack("<4sHHHHLLH", b"PK\x05\x06", 0, 0, ec, ec, es, offset, 0)
    return body + record + locator + end


def _lie_in_classic_record(_ignored=None):
    """A genuine zip64 file of three entries whose classic end record says one
    entry of 46 bytes. zipfile still reads the zip64 record (the locator is
    there); a sentinel-only pre-check would believe the lie."""
    return _as_zip64(3, classic_count=(1, 46))


def test_the_directory_pre_check_matches_zipfile_on_crafted_files():
    classic = _zip({"data.json": b"{}", "README.md": b"hi"})
    zip64 = _as_zip64(3)
    lying = _lie_in_classic_record()
    commented = bytearray(classic)
    # A zip with an archive comment: the end record is not the last bytes.
    commented[commented.rfind(b"PK\x05\x06") + 20 :] = struct.pack("<H", 5) + b"xxxxx"
    for label, raw in [
        ("classic", classic),
        ("genuine zip64", zip64),
        ("lying classic with a locator", lying),
        ("comment-padded end record", bytes(commented)),
    ]:
        mine = archive_zip._mirror_declared_directory(io.BytesIO(raw))
        theirs = _zipfile_directory(raw)
        assert mine == theirs, label
        assert archive_zip._declared_directory(io.BytesIO(raw)) == theirs, label
    # The lie is real: the classic record alone says one entry.
    at = lying.rfind(b"PK\x05\x06")
    assert struct.unpack_from("<H", lying, at + 10)[0] == 1
    assert _zipfile_directory(lying)[0] == 3


def test_a_classic_record_lying_under_a_zip64_record_is_caught(monkeypatch):
    """The pre-check sees the zip64 count and refuses before zipfile builds a
    ZipInfo per entry."""
    monkeypatch.setattr(archive_zip, "MAX_ENTRIES", 2)
    lying = _lie_in_classic_record()
    monkeypatch.setattr(
        zipfile, "ZipFile", lambda *a, **k: pytest.fail("the directory was read")
    )
    with pytest.raises(Refused, match="more than 2 files"):
        Archive(io.BytesIO(lying), MB)


def test_the_pre_check_refuses_when_its_two_readings_disagree(monkeypatch):
    """If this module and zipfile ever read different bytes, the file is
    refused rather than let through on the smaller number."""
    monkeypatch.setattr(archive_zip, "_mirror_declared_directory", lambda f: (1, 46))
    monkeypatch.setattr(archive_zip, "_zipfile_declared_directory", lambda f: (999, 46))
    with pytest.raises(Refused, match="not a valid zip archive"):
        archive_zip._declared_directory(io.BytesIO(_zip({"data.json": b"{}"})))


# -- Finding 4: a number of more than 4,300 digits is a refusal, not a 500 ----


def test_a_giant_integer_in_json_is_refused_not_a_server_error():
    content = _zip({"data.json": b"[" + b"9" * 5000 + b"]"})
    with pytest.raises(Refused) as refused:
        Archive.from_bytes(content).read_json(
            "data.json", archive_zip.DATA_JSON_MAX_BYTES
        )
    assert "is not valid JSON" in str(refused.value)


# -- Finding 3: imports in flight are bounded ---------------------------------
#
# The limits are counted from the ``import_jobs`` table since #1054, and
# their tests are in ``test_import_jobs.py``.


class _StallBody:
    """A body that sends one chunk, then nothing: the receive never returns."""

    def __init__(self, first, gap):
        self.first = first
        self.gap = gap
        self.sent = False

    async def receive(self):
        if not self.sent:
            self.sent = True
            return {"type": "http.request", "body": self.first, "more_body": True}
        await asyncio.sleep(self.gap)
        return {"type": "http.request", "body": b"", "more_body": False}


class _TimedBody(_Body):
    """A body whose every piece takes *seconds* to arrive, by a clock the
    test owns."""

    def __init__(self, body: bytes, piece: int, seconds: float, clock: list):
        super().__init__(body, piece)
        self.seconds = seconds
        self.clock = clock

    async def receive(self):
        self.clock[0] += self.seconds
        return await super().receive()


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(archive_zip, "_now", lambda: now[0])
    return now


async def test_an_upload_that_trickles_is_ended_though_it_never_stalls(spools, clock):
    """A byte now and then is never a two-minute silence, and held a place
    for as long as it liked. Past the grace an upload has to have kept up."""
    assert archive_zip.UPLOAD_GRACE_SECONDS == 120
    assert archive_zip.UPLOAD_MIN_BYTES_PER_SECOND == 64 * 1024
    body = _TimedBody(_multipart(b"z" * 50_000), piece=100, seconds=100, clock=clock)
    with pytest.raises(HTTPException) as refused:
        await archive_zip.spool_upload(_request(body, length=None), 1024 * MB)
    assert refused.value.status_code == 408
    assert "stopped the upload because it was too slow" in refused.value.detail
    assert "Nothing was imported" in refused.value.detail
    # Ended at the second piece (200 seconds in), not when it had all come.
    assert body.taken == 200
    assert spools.gone()


async def test_a_slow_but_honest_upload_is_not_ended(spools, clock):
    """Just over the floor for ten minutes: about what a 1 GB file needs of
    a line a tenth as fast as a home uplink. And a small file that arrives
    in one slow breath inside the grace is nobody's trickle."""
    piece = 70 * 1024  # a second's worth, a little over the floor
    content = os.urandom(piece * 600)
    body = _TimedBody(_multipart(content), piece=piece, seconds=1.0, clock=clock)
    upload = await archive_zip.spool_upload(_request(body, length=None), 1024 * MB)
    assert upload.size == len(content)
    assert clock[0] - 1000.0 > 5 * archive_zip.UPLOAD_GRACE_SECONDS
    upload.file.close()

    small = _TimedBody(_multipart(b"z" * 2000), piece=1000, seconds=30, clock=clock)
    upload = await archive_zip.spool_upload(_request(small, length=None), MB)
    assert upload.size == 2000
    upload.file.close()
    assert spools.gone()


def test_the_floor_lets_a_gigabyte_through_on_a_home_uplink():
    """5 Mbit/s sends 1 GB in about 27 minutes; 1 Mbit/s in 2.3 hours. Both
    are above the floor, which bounds a place at the limit over the floor."""
    floor = archive_zip.UPLOAD_MIN_BYTES_PER_SECOND
    assert 5_000_000 / 8 > 9 * floor
    assert 1_000_000 / 8 > floor
    assert (1024 * MB) / floor / 3600 < 5


async def test_a_stalled_upload_is_refused_and_leaves_no_spool(monkeypatch, spools):
    monkeypatch.setattr(archive_zip, "UPLOAD_STALL_SECONDS", 0.2)
    head = _multipart(b"z" * 1000)[:500]  # a partial body, then silence
    body = _StallBody(head, gap=5)
    with pytest.raises(HTTPException) as refused:
        await archive_zip.spool_upload(_request(body, length=None), MB)
    assert refused.value.status_code == 408
    assert "stopped partway" in refused.value.detail
    assert spools.gone()
