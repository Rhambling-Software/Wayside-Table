"""A campaign's export zip, on disk and read within bounds (#991 part 2, #1054).

Three things live here, and the import (its route, and the worker's task that
does the reading, ``app.tasks.import_jobs``) and the export route are their
only callers:

* :func:`spool_upload` receives a multipart upload as it arrives into a file
  on disk, counting, and refuses one over the limit with a 413 before it is
  all here. Starlette's ``UploadFile`` spools the whole body first, with no
  cap, which is what the import used to do. An import's file has to outlive
  its request, so the import route hands in a named file of its own
  (``app.services.import_jobs``); without one it is an anonymous temp file.
* :class:`Archive` reads entries out of that file through bounded readers.
  A zip's sizes are whatever its writer said they were, so every read checks
  the declared size and then counts the real bytes as they are decompressed,
  64 KB at a time. Nothing is ever read to its end on trust.
* :func:`write_zip` and :class:`SpoolResponse` build an export in a temp file
  and stream it back, so the zip and its pictures are never held in memory.

**An export's temp file is anonymous** (``tempfile.TemporaryFile``): on Linux
it is created with ``O_TMPFILE`` and never has a name, and elsewhere it is
unlinked at creation. Closing the descriptor is the whole of the clean-up, so
no failure path can leave a file behind, and a killed process leaves none
either. What it does need is room: see ``settings.transfer_spool_dir``.

A refusal is :class:`Refused`, which is ``archive_json.Refused`` and so the
import's ordinary one: a 422 with ``{"detail": …}`` at the route.
"""

from __future__ import annotations

import asyncio
import contextvars
import errno
import functools
import io
import json
import lzma
import os
import re
import struct
import tempfile
import threading
import time
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import IO, Any, Awaitable, Callable, TypeVar

from fastapi import HTTPException, Request
from python_multipart.multipart import (
    MultipartParseError,
    MultipartParser,
    parse_options_header,
)
from starlette.responses import StreamingResponse

from app.config import settings
from app.services import archive_json

#: How much is read, decompressed or written at a time.
CHUNK = 64 * 1024

#: How much of an export is sent at a time. Larger than ``CHUNK``: each one is
#: a hop to a thread, and a gigabyte is a lot of hops.
_SEND_CHUNK = 256 * 1024

#: ``data.json``'s decompressed size, and how many values it may hold. It is
#: the one part of an archive that is read into memory, and parsing costs far
#: more than the file's size: Python holds a string with one emoji in it at
#: four bytes a character, and holds it twice (the decoded text, then the
#: parsed value), and every object is a dict of a few hundred bytes.
#:
#: It is parsed in the worker (#1054, D281), which has 1 GB, stands at about
#: 280 MB once warm, and never has a map's picture in its other slot while an
#: import is read (``tasks/import_jobs``). The two caps are set for the worst
#: file inside both to cost about 300 MB while it is parsed. Measured in a
#: 1 GB container, in a process that starts at 100 MB, the dearest found
#: (dicts nested in dicts, each under a key of its own, up to the value
#: count, then one long string with an emoji in it) took 309 MB, and 24 MB of
#: ordinary session text with emoji 212 MB, imported to its commit. That
#: leaves the reading process under the 500 MB at which an import is stopped
#: for what it builds (``IMPORT_MEMORY_BYTES``), and the worker under 600 MB.
#: Until #1054 this was parsed in the backend, which has 512 MB and 120 MB to
#: spare, and the caps were 8 MB and 400,000. A long campaign's export can
#: pass the cap with its older transcript versions (#1491), so
#: ``versions_archive`` leaves the oldest out.
DATA_JSON_MAX_BYTES = 24 * 1024 * 1024

#: Counted before parsing by :func:`count_json_values`: every comma, colon and
#: opening bracket outside a string, which is every value and every key. A
#: size cap alone does not bound what parsing costs: 24 MB of ``[],[],…`` is
#: sixteen million lists from a file that deflates to a few kilobytes. Text
#: inside strings is not counted, so a long transcript full of commas is as
#: many values as it has fields. A genuine file reaches the size cap before
#: this one unless it is nothing but short fields.
#:
#: It bounds the parse, not the import: what the rows an import makes cost is
#: bounded where they are made (``tasks/import_jobs``).
DATA_JSON_MAX_VALUES = 1_200_000

#: A JSON string (or the start of one that never ends), or one of the four
#: characters that are counted. The string half is possessive and always
#: matches from an opening quote (a string cut off at the end of the file is
#: taken to the end), so the scan is one pass however the file is written: a
#: pattern that could fail from a quote would be tried again from every later
#: one.
_JSON_TOKEN = re.compile(rb'"(?:[^"\\]|\\.)*+(?:"|\\?\Z)|([,:\[{])', re.DOTALL)


def count_json_values(raw: bytes | bytearray, stop_after: int | None = None) -> int:
    """How many values and keys the JSON text *raw* holds, without parsing
    it: its commas, colons and opening brackets, outside strings.

    With *stop_after*, the count stops one past it: enough to know the text
    is over, without walking the rest. Nothing is built while counting; a
    substitution or a list of matches would cost more memory than the parse
    this exists to prevent.
    """
    # Most files are settled without looking inside strings at all: the four
    # characters cannot be more outside strings than they are in total.
    total = raw.count(b",") + raw.count(b":") + raw.count(b"[") + raw.count(b"{")
    if stop_after is not None and total <= stop_after:
        return total
    counted = 0
    for token in _JSON_TOKEN.finditer(raw):
        if token.lastindex:
            counted += 1
            if stop_after is not None and counted > stop_after:
                break
    return counted


#: An archive with more entries than this is refused. A campaign of several
#: hundred sessions and a few thousand pages has a few thousand.
MAX_ENTRIES = 20_000

#: The central directory's size, checked before ``zipfile`` reads it. That
#: read builds an object per entry and stops when the directory's bytes run
#: out, whatever count the file declares, so this is the bound that holds for
#: a file that lies about its count. An entry is 46 bytes and its name.
MAX_DIRECTORY_BYTES = MAX_ENTRIES * 256

#: What a multipart body may carry beyond the file itself: the boundaries and
#: the part's headers. The limit is the file's size; this is the allowance
#: that lets ``Content-Length`` be judged before the file has been seen.
MULTIPART_OVERHEAD_BYTES = 64 * 1024

#: How many imports may be under way at once on a server: arriving, waiting
#: for the worker, or being read. Counted from the ``import_jobs`` table
#: (``app.services.import_jobs.open_job``), so it holds across the backend's
#: processes; before #1054 it was a count in each process, and a server with
#: two of them allowed four. One more is refused before its body is read.
MAX_CONCURRENT_IMPORTS = 2

#: If no body bytes arrive for this long while an upload is spooling, it is
#: abandoned (408). A real upload of a gigabyte sends steadily; a client
#: trickling a byte at a time to hold a spool open does not.
UPLOAD_STALL_SECONDS = 120


#: An upload has to keep up, once it has had this long to get going.
UPLOAD_GRACE_SECONDS = 120

#: The slowest an upload may arrive, averaged from its start: 64 KiB a
#: second, about half a megabit. The stall bound alone ends an upload that
#: goes quiet for two minutes, and a client that sends one byte every
#: hundred seconds never does: two accounts doing that held both of the
#: server's places for as long as they liked (#1054, reviewed). With a floor
#: a place is held for at most the import limit at this rate: 4.6 hours for
#: 1 GB, and only by really sending the gigabyte. It is set a tenth of an
#: ordinary home uplink down: 1 GB at 5 Mbit/s takes 27 minutes and at
#: 1 Mbit/s 2.3 hours, and both pass.
UPLOAD_MIN_BYTES_PER_SECOND = 64 * 1024

#: The clock an upload's progress is measured by. A name, so a test can
#: stand in for it.
_now = time.monotonic


def too_slow_upload() -> HTTPException:
    return HTTPException(
        status_code=408,
        detail=(
            "Wayside Table stopped the upload because it was too slow. Nothing was imported. Try again on a faster connection, or later."
        ),
    )


def too_many_in_flight() -> HTTPException:
    return HTTPException(
        status_code=503,
        detail=(
            "Another import is in progress on this server. "
            "Try again in a few minutes."
        ),
        headers={"Retry-After": str(UPLOAD_STALL_SECONDS)},
    )


def already_importing() -> HTTPException:
    return HTTPException(
        status_code=429,
        detail=(
            "You already have an import in progress. "
            "Wait for it to finish before starting another."
        ),
    )


_END = b"PK\x05\x06"
_END64_LOCATOR = b"PK\x06\x07"
_END64 = b"PK\x06\x06"

#: Everything ``zipfile`` and its decompressors raise for a file that is not
#: what it says it is. ``NotImplementedError`` is a compression method or a
#: zip version this Python cannot read; ``RuntimeError`` is its word for an
#: entry that wants a password.
_DAMAGED = (
    zipfile.BadZipFile,
    zlib.error,
    lzma.LZMAError,
    EOFError,
    NotImplementedError,
    RuntimeError,
    OSError,
    ValueError,
    struct.error,
)

NOT_A_ZIP = "Uploaded file is not a valid zip archive."


class Refused(archive_json.Refused):
    """An archive, or one entry of it, that will not be read. The message is
    the one the person importing reads."""


def _mb(size: int) -> str:
    """A byte count as the megabytes a person would say."""
    whole, rest = divmod(size, 1024 * 1024)
    if rest == 0:
        return f"{whole:,} MB"
    return f"{size / (1024 * 1024):,.1f} MB"


T = TypeVar("T")

#: The one thread an archive is opened and read on. One, not the event loop's
#: default pool, because of what reading does to memory: an entry is read
#: whole (a picture is 8 MB), and glibc gives every thread an arena of its own
#: that keeps what was freed in it. Read through ``asyncio.to_thread``, 120
#: pictures in a row left about 17 MB behind in each of the pool's threads,
#: 136 MB on a six-core host and more on a larger one, in a backend that has
#: 512 MB. One thread is one arena. An import's reads are short and imports
#: are rate-limited, so they can wait their turn.
#:
#: Made on first use and made again in a forked child, as the broker's thread
#: is (``app.enqueue``): the worker reads imports now (#1054), its tasks run
#: in forked processes, and an executor's threads do not survive ``fork``.
_reader: ThreadPoolExecutor | None = None
_reader_pid: int | None = None
_reader_lock = threading.Lock()


def _the_reader() -> ThreadPoolExecutor:
    global _reader, _reader_pid
    with _reader_lock:
        if _reader is None or _reader_pid != os.getpid():
            _reader = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qb-archive")
            _reader_pid = os.getpid()
        return _reader


async def off_loop(fn: Callable[..., T], /, *args: Any) -> T:
    """Open or read an archive off the event loop: ``fn(*args)`` on the
    archive thread, awaited."""
    loop = asyncio.get_running_loop()
    call = functools.partial(contextvars.copy_context().run, fn, *args)
    return await loop.run_in_executor(_the_reader(), call)


def after_reads(fn: Callable[..., T], /, *args: Any) -> asyncio.Future[T]:
    """Queue ``fn(*args)`` on the archive thread, behind whatever it is doing
    now, and return a future for it. The call is queued before this returns
    and runs whether or not the future is ever awaited.

    For clearing up after an import that failed. A request that is cancelled
    stops waiting for a read, but the read itself runs on to its end on the
    archive thread, and may still write a file. What is queued here runs
    after it, so nothing is written behind the clear-up's back.
    """
    return asyncio.wrap_future(_the_reader().submit(fn, *args))


def wait_for_reads() -> None:
    """Block until the archive thread has finished what it was given.

    For the worker's task, on its way out (#1054): a read the import stopped
    waiting for (it was cancelled, or a limit fired while it waited) runs on
    to its end on the archive thread, holding what a parse holds and perhaps
    with a file still to write. The task lets go of nothing (its lock, the
    files it stored) until that has ended. Not for the event loop.
    """
    _the_reader().submit(lambda: None).result()


def new_spool() -> IO[bytes]:
    """An anonymous temp file, in the spool directory if one is set."""
    return tempfile.TemporaryFile(dir=settings.transfer_spool_dir or None)


# ── Receiving an upload ──────────────────────────────────────────────────────


@dataclass
class Upload:
    """A received file. The caller closes ``file``; for an anonymous temp
    file that removes it, and a file the caller handed in is the caller's to
    remove."""

    file: IO[bytes]
    filename: str
    size: int


def too_large(limit_bytes: int) -> HTTPException:
    return HTTPException(
        status_code=413,
        detail=(
            f"This file is larger than the {_mb(limit_bytes)} limit on imports. "
            "An administrator can raise it in Admin → Import a campaign."
        ),
    )


def _unreadable_upload() -> HTTPException:
    return HTTPException(
        status_code=422,
        detail="Wayside Table couldn't read the upload. Choose the export's .zip file and try again.",
    )


def stalled_upload() -> HTTPException:
    return HTTPException(
        status_code=408,
        detail="The upload stopped partway. Nothing was imported. Try again.",
    )


async def spool_upload(
    request: Request,
    limit_bytes: int,
    *,
    field: str = "file",
    suffix: str = ".zip",
    spool: Callable[[], IO[bytes]] | None = None,
    arriving: Callable[[], Awaitable[None]] | None = None,
) -> Upload:
    """Receive the multipart file *field* of *request* into an anonymous temp
    file, refusing one over *limit_bytes* with a 413.

    *spool*, when given, opens the file to receive into instead (an import's
    has a name, so the worker can read it: ``app.services.import_jobs``). It
    is called once the request has passed the checks that need no body, and
    its file is closed on a failure like any other; removing it is the
    caller's. *arriving* is awaited after each piece is written, for a caller
    that wants to say the upload is alive.

    The limit is the file's own size. It is judged twice: on
    ``Content-Length`` when the request has one (so an honest oversize upload
    is refused before a byte of it is read), and on the running count as the
    body arrives (so a chunked body, which has no length, is caught the
    moment it goes over). Nothing over the limit is ever written.

    The file's name must end in *suffix*; that is checked when the part's
    headers arrive, before its contents. Other parts of the form are ignored,
    and their bytes count only against the body's allowance.

    Raises ``HTTPException`` (408 for one that stalls or is too slow, 413,
    422, 507). On any failure the temp
    file is closed, and so gone, before the exception leaves.
    """
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            declared_bytes = int(declared)
        except ValueError:
            raise _unreadable_upload() from None
        if declared_bytes > limit_bytes + MULTIPART_OVERHEAD_BYTES:
            raise too_large(limit_bytes)

    content_type, options = parse_options_header(
        request.headers.get("content-type", "")
    )
    boundary = options.get(b"boundary")
    if content_type != b"multipart/form-data" or not boundary:
        raise _unreadable_upload()

    # The parser calls back as it finds each piece. Only the wanted part's
    # bytes are kept, and only until the chunk that held them has been parsed.
    wanted = field.encode()
    pending: list[bytes] = []
    header_name = bytearray()
    header_value = bytearray()
    headers: dict[bytes, bytes] = {}
    state = {"taking": False, "found": False, "filename": "", "size": 0}

    def on_part_begin() -> None:
        headers.clear()
        state["taking"] = False

    def on_header_field(data: bytes, start: int, end: int) -> None:
        header_name.extend(data[start:end])

    def on_header_value(data: bytes, start: int, end: int) -> None:
        header_value.extend(data[start:end])

    def on_header_end() -> None:
        headers[bytes(header_name).lower()] = bytes(header_value)
        header_name.clear()
        header_value.clear()

    def on_headers_finished() -> None:
        _, disposition = parse_options_header(headers.get(b"content-disposition", b""))
        if disposition.get(b"name") != wanted or b"filename" not in disposition:
            return
        if state["found"]:
            return  # a second file under the same name: the first is the one
        filename = disposition[b"filename"].decode("utf-8", "replace")
        if not filename.lower().endswith(suffix):
            raise HTTPException(
                status_code=422,
                detail="That file isn't a .zip archive. Choose the export's .zip file.",
            )
        state.update(taking=True, found=True, filename=filename)

    def on_part_data(data: bytes, start: int, end: int) -> None:
        if state["taking"]:
            state["size"] += end - start
            pending.append(data[start:end])

    def on_part_end() -> None:
        state["taking"] = False

    parser = MultipartParser(
        boundary,
        {
            "on_part_begin": on_part_begin,
            "on_header_field": on_header_field,
            "on_header_value": on_header_value,
            "on_header_end": on_header_end,
            "on_headers_finished": on_headers_finished,
            "on_part_data": on_part_data,
            "on_part_end": on_part_end,
        },
    )

    spool = new_spool() if spool is None else spool()
    try:
        received = 0
        started = _now()
        # Iterated by hand so each receive can be bounded: a client that sends
        # the first byte and then nothing holds the connection, request
        # buffering is off, and uvicorn sets no body timeout. A gap longer
        # than the stall bound ends it with a 408 rather than a held spool.
        stream = request.stream().__aiter__()
        while True:
            try:
                chunk = await asyncio.wait_for(stream.__anext__(), UPLOAD_STALL_SECONDS)
            except StopAsyncIteration:
                break
            except asyncio.TimeoutError:
                spool.close()
                raise stalled_upload() from None
            received += len(chunk)
            if received > limit_bytes + MULTIPART_OVERHEAD_BYTES:
                raise too_large(limit_bytes)
            # A floor on progress, not only on silence: see
            # ``UPLOAD_MIN_BYTES_PER_SECOND``.
            elapsed = _now() - started
            if (
                elapsed > UPLOAD_GRACE_SECONDS
                and received < elapsed * UPLOAD_MIN_BYTES_PER_SECOND
            ):
                raise too_slow_upload()
            parser.write(chunk)
            if state["size"] > limit_bytes:
                raise too_large(limit_bytes)
            if pending:
                piece = b"".join(pending)
                pending.clear()
                await asyncio.to_thread(spool.write, piece)
                if arriving is not None:
                    await arriving()
        parser.finalize()
        if not state["found"]:
            raise HTTPException(
                status_code=422,
                detail="You didn't upload a file. Choose the export's .zip file.",
            )
        await asyncio.to_thread(spool.flush)
    except MultipartParseError:
        spool.close()
        raise _unreadable_upload() from None
    except OSError as exc:
        spool.close()
        if exc.errno in (errno.ENOSPC, errno.EDQUOT):
            raise HTTPException(
                status_code=507,
                detail=(
                    "This server ran out of room while receiving the file. "
                    "Nothing was imported."
                ),
            ) from None
        raise
    except BaseException:
        # A refusal above, the client going away, or the request being
        # cancelled: whichever it is, the file goes with it.
        spool.close()
        raise
    return Upload(file=spool, filename=state["filename"], size=state["size"])


# ── Reading an archive ───────────────────────────────────────────────────────


def _mirror_declared_directory(fileobj: IO[bytes]) -> tuple[int, int] | None:
    """The entry count and central directory size, read with ``struct`` the
    way ``zipfile._EndRecData`` does: find the classic end record, then
    **always** look for a zip64 locator just before it — not only when the
    classic record holds the 0xFFFF / 0xFFFFFFFF sentinels — and when the
    locator is there, read the record it sits in front of. A file whose
    classic record says "1 entry" but which carries a zip64 locator and a
    record saying 400,000 is read by ``zipfile`` as 400,000, so this must be
    too, or the pre-check it feeds is a hole (reviewer finding 2).
    """
    fileobj.seek(0, io.SEEK_END)
    size = fileobj.tell()
    if size < 22:
        return None
    span = min(size, 22 + 0xFFFF)
    fileobj.seek(size - span)
    tail = fileobj.read(span)
    at = tail.rfind(_END)
    if at < 0 or len(tail) - at < 22:
        return None
    count, directory_bytes = struct.unpack_from("<HL", tail, at + 10)
    end_at = size - span + at
    # The locator sits 20 bytes before the classic end record, whatever the
    # classic record says of itself.
    locator_at = end_at - 20
    if locator_at >= 0:
        fileobj.seek(locator_at)
        locator = fileobj.read(20)
        if len(locator) == 20 and locator[:4] == _END64_LOCATOR:
            # zipfile reads the zip64 record from the 56 bytes directly before
            # the locator, not from the locator's offset field (which it only
            # uses to validate). Mirror that.
            record_at = locator_at - 56
            if record_at >= 0:
                fileobj.seek(record_at)
                record = fileobj.read(56)
                if len(record) == 56 and record[:4] == _END64:
                    count, directory_bytes = struct.unpack_from("<QQ", record, 32)
    # Sentinels still in place means the classic record pointed at a zip64
    # record that is not there: a malformed file, whose count cannot be read.
    if count == 0xFFFF or directory_bytes == 0xFFFFFFFF:
        return None
    return count, directory_bytes


def _zipfile_declared_directory(fileobj: IO[bytes]) -> tuple[int, int] | None:
    """The same, from ``zipfile`` itself: the one function
    ``zipfile.ZipFile`` uses to locate the directory. This is the authority —
    whatever it returns is what the constructor will act on — guarded so a
    future Python that renames it cannot silently drop the pre-check."""
    end_rec_data = getattr(zipfile, "_EndRecData", None)
    if end_rec_data is None:  # pragma: no cover - the private name is gone
        return None
    endrec = end_rec_data(fileobj)
    if endrec is None:
        return None
    return endrec[zipfile._ECD_ENTRIES_TOTAL], endrec[zipfile._ECD_SIZE]


def _declared_directory(fileobj: IO[bytes]) -> tuple[int, int] | None:
    """The entry count and central directory size ``zipfile`` will act on,
    judged before it builds a :class:`~zipfile.ZipInfo` for every entry (its
    constructor reads the whole directory and offers no public way to ask
    first). ``None`` means no readable end record.

    Two readings are taken — one mirrored by hand, one from ``zipfile`` — and
    a disagreement refuses the file: it means this module and the library it
    guards no longer read the same bytes, which is exactly the hole finding 2
    was. ``tests/export/test_archive_zip.py`` pins the mirror to the library
    on crafted files so the two are known to agree on the shapes that matter.
    """
    mine = _mirror_declared_directory(fileobj)
    try:
        theirs = _zipfile_declared_directory(fileobj)
    except _DAMAGED:
        theirs = None
    if theirs is not None and mine != theirs:
        raise Refused(NOT_A_ZIP)
    # The library's answer is the authority when it has one.
    return theirs if theirs is not None else mine


#: The Markdown an export writes for a person to read. ``data.json`` never
#: names one, so an import never opens it.
_READING_COPY = re.compile(r"(?:sessions|wiki)/[^/]+\.md")


def _too_many_entries() -> Refused:
    return Refused(
        f"This archive has more than {MAX_ENTRIES:,} files in it, which is "
        "more than a Wayside Table export holds. Nothing was imported."
    )


class Archive:
    """A zip on disk, read one named entry at a time and never on trust.

    *fileobj* is the spooled upload; the caller owns it and closes it.
    *budget_bytes* is the most this archive may decompress to in total, over
    every read: each one is charged the bytes it really produced.

    Opening refuses (:class:`Refused`) a file that is not a zip, one with
    more than :data:`MAX_ENTRIES` entries, one where two entries share a
    name (but for the Markdown a person reads, :data:`_READING_COPY`), and one with an encrypted entry. The entry count is judged from the
    file's end record first, before ``zipfile`` reads the directory, and
    again from what it actually read.

    Blocking: open it and read from it through :func:`off_loop`.
    """

    def __init__(self, fileobj: IO[bytes], budget_bytes: int) -> None:
        self._left = budget_bytes
        self._budget = budget_bytes
        try:
            declared = _declared_directory(fileobj)
            if declared is None:
                raise Refused(NOT_A_ZIP)
            count, directory_bytes = declared
            if count > MAX_ENTRIES or directory_bytes > MAX_DIRECTORY_BYTES:
                raise _too_many_entries()
            fileobj.seek(0)
            self._zip = zipfile.ZipFile(fileobj)
        except Refused:
            raise
        except _DAMAGED:
            raise Refused(NOT_A_ZIP) from None
        entries = self._zip.infolist()
        if len(entries) > MAX_ENTRIES:
            raise _too_many_entries()
        self._entries: dict[str, zipfile.ZipInfo] = {}
        repeated: set[str] = set()
        for info in entries:
            if info.filename in self._entries:
                # An export made before #1652 gave two pages of one title one
                # file name. Nothing reads those files, so a repeat costs the
                # import nothing, and neither can be read under that name.
                if _READING_COPY.fullmatch(info.filename):
                    repeated.add(info.filename)
                    continue
                raise Refused(
                    f"This archive holds two files named '{info.filename}'. "
                    "A Wayside Table export never does. Nothing was imported."
                )
            if info.flag_bits & 0x1:
                raise Refused(
                    "This archive is password-protected, and an import cannot "
                    "read it. Import the export as Wayside Table made it."
                )
            # Refused here, before any read (reviewer finding 1). ``zipfile``
            # decompresses a bzip2 or LZMA block whole before truncating to the
            # declared size, so a tiny entry declaring two bytes but holding
            # 800 MB of compressed zeros takes the whole 800 MB before the
            # bounded reader can refuse it. The export writes only stored and
            # deflated entries, and deflate ``zipfile`` does feed in bounded
            # chunks, so anything else is refused outright.
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise Refused(
                    f"'{info.filename}' in this archive is compressed in a way "
                    "a Wayside Table export never uses. Nothing was imported."
                )
            self._entries[info.filename] = info
        for name in repeated:
            del self._entries[name]

    @classmethod
    def from_bytes(cls, content: bytes, budget_bytes: int | None = None) -> Archive:
        """An archive over bytes already in memory: for tests and tools,
        which have a zip in hand and no upload. The budget defaults to no
        tighter than each read's own cap."""
        budget = 1 << 62 if budget_bytes is None else budget_bytes
        return cls(io.BytesIO(content), budget)

    def has(self, name: Any) -> bool:
        """Whether there is an entry called *name*. A name that is not text
        (``data.json`` is hand-editable) is no entry."""
        return isinstance(name, str) and name in self._entries

    def declared_size(self, name: Any) -> int | None:
        """What entry *name* says it unpacks to, or ``None`` for no such
        entry. Only what the archive says: a read still counts the bytes."""
        info = self._entries.get(name) if isinstance(name, str) else None
        return None if info is None else info.file_size

    @property
    def files_size(self) -> int:
        """What everything but ``data.json`` says it unpacks to. An entry that
        turns out larger is refused as it is read."""
        return sum(
            info.file_size
            for name, info in self._entries.items()
            if name != "data.json"
        )

    def fits(self, name: Any) -> bool:
        """Whether entry *name*, at the size it declares, is within what the
        archive has left to unpack. For a file that may be **left out**
        rather than refuse the import (#991, schema 18): asked before the
        read, so a file that would go over is not read at all and what is
        left stays for the files after it. An entry that declares less than
        it holds passes here and is refused by the read, as ever."""
        size = self.declared_size(name)
        return size is not None and size <= self._left

    def _read(self, name: str, cap: int, sink: Callable[[bytes], Any]) -> int:
        """Decompress entry *name* into *sink*, at most *cap* bytes and no
        more than the archive has left. Returns the bytes produced."""
        info = self._entries.get(name) if isinstance(name, str) else None
        if info is None:
            raise Refused(f"This archive has no file named '{name}'.")
        # What the entry says of itself, before a byte is decompressed.
        if info.file_size > cap:
            raise Refused(
                f"'{name}' in this archive is larger than an import takes "
                f"({_mb(cap)}). Nothing was imported."
            )
        if info.file_size > self._left:
            raise self._over_budget()
        # Then what it really holds. ``zipfile`` stops at the declared size
        # and fails the CRC of an entry that had more; the count below does
        # not rely on either.
        produced = 0
        try:
            with self._zip.open(info) as entry:
                while True:
                    chunk = entry.read(CHUNK)
                    if not chunk:
                        break
                    produced += len(chunk)
                    if produced > info.file_size or produced > cap:
                        raise Refused(
                            f"'{name}' in this archive is larger than the "
                            "archive says it is. Nothing was imported."
                        )
                    if produced > self._left:
                        raise self._over_budget()
                    sink(chunk)
        except Refused:
            raise
        except _DAMAGED:
            raise Refused(
                f"'{name}' in this archive is damaged and could not be read. "
                "Nothing was imported."
            ) from None
        if produced != info.file_size:
            raise Refused(
                f"'{name}' in this archive is not the size the archive says "
                "it is. Nothing was imported."
            )
        self._left -= produced
        return produced

    def _over_budget(self) -> Refused:
        return Refused(
            f"This archive unpacks to more than the {_mb(self._budget)} this "
            "server takes in an import. Nothing was imported."
        )

    def read_bytes(self, name: str, cap: int) -> bytes:
        """Entry *name*, whole, if it is no more than *cap* bytes."""
        held = bytearray()
        self._read(name, cap, held.extend)
        return bytes(held)

    def copy_to(self, name: str, dest: IO[bytes], cap: int) -> int:
        """Write entry *name* into *dest*, 64 KB at a time. Returns its size.
        On a refusal *dest* holds part of the entry: discard it."""
        return self._read(name, cap, dest.write)

    def read_json(self, name: str, cap: int) -> Any:
        """Entry *name* parsed as JSON, if it is no more than *cap* bytes and
        :data:`DATA_JSON_MAX_VALUES` values."""
        held = bytearray()
        self._read(name, cap, held.extend)
        if count_json_values(held, DATA_JSON_MAX_VALUES) > DATA_JSON_MAX_VALUES:
            raise Refused(
                f"{name} holds more than an import reads "
                f"({DATA_JSON_MAX_VALUES:,} values). Nothing was imported."
            )
        try:
            text = held.decode("utf-8")
            del held
            return json.loads(text)
        except RecursionError:
            raise Refused(f"{name} is nested too deeply to read.") from None
        except ValueError as exc:
            # ``ValueError`` covers ``JSONDecodeError`` and the
            # ``UnicodeDecodeError`` of a bad decode, and also the bare
            # ``ValueError`` ``json.loads`` raises for an integer of more than
            # 4,300 digits (Python's int-string-conversion guard), which would
            # otherwise leave the route as a 500 (reviewer finding 4).
            raise Refused(f"{name} is not valid JSON: {exc}") from exc

    def close(self) -> None:
        """Let go of the zip. The file under it is the caller's to close."""
        self._zip.close()


# ── Writing an export ────────────────────────────────────────────────────────


def write_json(zf: zipfile.ZipFile, name: str, data: Any) -> None:
    """Write *data* as entry *name*, encoded as it is written: the text is
    never held whole. The same bytes ``json.dumps(…, ensure_ascii=False,
    indent=2)`` gives."""
    with zf.open(name, "w") as entry:
        with io.TextIOWrapper(entry, encoding="utf-8", newline="\n") as text:
            json.dump(data, text, ensure_ascii=False, indent=2)


def write_zip(spool: IO[bytes], fill: Callable[[zipfile.ZipFile], None]) -> int:
    """Build a zip in *spool* by calling ``fill(zf)``, and return its size.

    Blocking, and meant for a thread: *fill* does the writing, with
    ``zf.write(path, arcname)`` for anything that is already a file.
    """
    with zipfile.ZipFile(spool, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        fill(zf)
    spool.flush()
    return spool.seek(0, io.SEEK_END)


class SpoolResponse(StreamingResponse):
    """A spooled file, sent with its length and closed when the response is
    over: sent in full, failed, or abandoned by the client.

    The closing is in ``__call__``'s ``finally`` rather than a background
    task or the iterator's own, because neither of those runs when the
    client goes away half-way through.
    """

    def __init__(
        self,
        spool: IO[bytes],
        size: int,
        *,
        filename: str,
        media_type: str = "application/zip",
    ) -> None:
        self._spool = spool
        super().__init__(
            self._chunks(),
            media_type=media_type,
            headers={
                "Content-Length": str(size),
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )

    async def _chunks(self):
        await asyncio.to_thread(self._spool.seek, 0)
        while True:
            chunk = await asyncio.to_thread(self._spool.read, _SEND_CHUNK)
            if not chunk:
                return
            yield chunk

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._spool.close()
