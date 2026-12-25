"""What a pack file may hold that Wayside Table can't store (#1744).

PostgreSQL refuses a NUL in text and JSON, a lone surrogate can't be encoded at
all, and NaN and Infinity aren't JSON. Python's own reader accepts all four, so
each used to get as far as the INSERT and fail there. :func:`cleaned` takes them
out of everything an adapter hands over, in one place, so an adapter doesn't
have to think of them.

:func:`readable` does the other half: a file that is damaged, locked or shaped
to break its reader makes the reader's library raise something of its own, and
the person who loaded the file is owed a sentence instead.
"""

from __future__ import annotations

import csv
import dataclasses
import logging
import math
import re
import zipfile
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TypeVar

from app.reference.adapters.base import AdapterError

logger = logging.getLogger(__name__)

T = TypeVar("T")

#: How deep the data of one record may be nested. Real ones stay under twenty.
MAX_DEPTH = 100

#: The longest name, in bytes, a file is kept under. The usual limit of a file
#: system is 255.
MAX_FILENAME_BYTES = 200

_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")

DAMAGED = (
    "This file is damaged, or holds something Wayside Table can't read. Check that "
    "it opens on your own computer, then upload it again."
)
LOCKED = (
    "This zip file is protected with a password. Make one without a password and "
    "upload that."
)
TOO_DEEP = f"This file has data nested more than {MAX_DEPTH} levels deep."
LONG_CELL = (
    f"A cell in this file is longer than {csv.field_size_limit():,} characters. "
    "Shorten it, then upload the file again."
)


def cleaned(value: T, _depth: int = 0) -> T:
    """*value* without anything the database refuses.

    Goes through dicts, lists and dataclasses. A number that isn't finite
    becomes ``None``. Raises :class:`AdapterError` past :data:`MAX_DEPTH`.
    """
    if isinstance(value, str):
        return _UNSTORABLE.sub("", value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if _depth > MAX_DEPTH:
        raise AdapterError(TOO_DEEP)
    below = _depth + 1
    if isinstance(value, dict):
        return {cleaned(k, below): cleaned(v, below) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(cleaned(item, below) for item in value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.replace(
            value,
            **{
                f.name: cleaned(getattr(value, f.name), below)
                for f in dataclasses.fields(value)
            },
        )
    return value


def filename(name: str | None) -> str:
    """*name* as a file of ours may be called: no folders, nothing the file
    system refuses, and short enough for it. Its ending is kept."""
    path = Path(cleaned(name or "").replace("\\", "/"))
    suffix = _shortened(path.suffix, 16)
    stem = _shortened(path.stem, MAX_FILENAME_BYTES - len(suffix.encode()))
    return f"{stem}{suffix}" if stem.strip(". ") else "content-pack"


def _shortened(text: str, limit: int) -> str:
    return text.encode()[:limit].decode(errors="ignore")


@contextmanager
def readable(name: str) -> Iterator[None]:
    """Turn what a broken file makes its reader raise into an
    :class:`AdapterError` the importer can be shown. *name* is for the log."""
    try:
        yield
    except AdapterError:
        raise
    except (
        ValueError,
        ArithmeticError,
        RuntimeError,
        EOFError,
        csv.Error,
        zlib.error,
        zipfile.BadZipFile,
    ) as exc:
        logger.warning("Content pack %r could not be read", name, exc_info=True)
        raise AdapterError(_why(exc)) from exc


def _why(exc: Exception) -> str:
    if isinstance(exc, RecursionError):
        return TOO_DEEP
    if isinstance(exc, RuntimeError) and "password" in str(exc):
        return LOCKED
    if isinstance(exc, csv.Error) and "field limit" in str(exc):
        return LONG_CELL
    return DAMAGED


__all__ = ["cleaned", "filename", "readable", "MAX_DEPTH"]
