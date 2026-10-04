"""nginx lets through every upload the backend accepts (#1057, #991 part 2).

nginx's default ``client_max_body_size`` is 1 MB. With none set, a deployed
build refused every map, handout file, larger picture and campaign import with
nginx's own 413, before the backend, which has the real limits and says them in
words, ever saw the request. The backend suite calls the app directly and the
journeys upload small files, so nothing noticed.

Two locations carry uploads:

* ``/api/`` has a fixed limit, which has to stay above every fixed limit the
  backend has.
* The campaign import has a location of its own (#991 part 2). Its limit is
  an admin setting, which nginx cannot know, so that location sets none and
  does not buffer: the backend counts the upload as it arrives and refuses it
  in words. A limit left there would be a second one that the Admin page does
  not move, and buffering would have nginx write the whole upload to a file
  of its own before the backend saw a byte of it.
"""

import re
from pathlib import Path

import pytest

from app.config import settings
from app.main import app

NGINX_CONF = Path(__file__).resolve().parents[2] / "frontend" / "nginx.conf"

_UNITS = {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3}


def _conf() -> str:
    if not NGINX_CONF.is_file():
        pytest.skip("nginx.conf not found in this checkout layout")
    return NGINX_CONF.read_text(encoding="utf-8")


def _block(opening: str) -> str:
    conf = _conf()
    assert opening in conf, f"nginx.conf has no '{opening}'"
    return conf.split(opening, 1)[1].split("}", 1)[0]


def _api_block() -> str:
    return _block("location /api/ {")


def _limit_bytes(block: str) -> int:
    match = re.search(r"^\s*client_max_body_size\s+(\d+)([kKmMgG]?)\s*;", block, re.M)
    assert (
        match
    ), "the /api/ location sets no client_max_body_size: nginx's default is 1 MB"
    return int(match.group(1)) * _UNITS[match.group(2).lower()]


def test_the_api_proxy_sets_an_upload_limit():
    assert _limit_bytes(_api_block()) > 1024 * 1024


def test_the_proxy_limit_is_above_every_upload_the_backend_accepts():
    # Every upload that goes through /api/. The campaign import does not: it
    # has its own location, below.
    largest = max(
        settings.media_max_upload_bytes,
        settings.map_max_upload_bytes,
    )
    # A multipart body is a little larger than the file inside it.
    assert _limit_bytes(_api_block()) >= largest + 1024 * 1024


# ── The campaign import's own location (#991 part 2) ─────────────────────────


def _import_path() -> str:
    """The import route's path, as the app documents it: the one POST that
    takes a multipart ``file``. Read from the app, so a route that moves
    fails here and does not quietly fall back to ``/api/``'s limit."""
    path = "/api/campaigns/import"
    operation = app.openapi()["paths"].get(path, {}).get("post")
    assert operation, f"the app has no POST {path}"
    assert "multipart/form-data" in operation["requestBody"]["content"]
    return path


def _import_block() -> str:
    return _block(f"location = {_import_path()} {{")


def _seconds(block: str, directive: str) -> int:
    match = re.search(rf"^\s*{directive}\s+(\d+)s\s*;", block, re.M)
    assert match, f"the import location sets no {directive}"
    return int(match.group(1))


def test_the_import_has_a_location_of_its_own():
    assert "proxy_pass $backend;" in _import_block()


def test_the_import_location_sets_no_limit_and_does_not_buffer():
    block = _import_block()
    assert re.search(r"^\s*client_max_body_size\s+0\s*;", block, re.M)
    assert re.search(r"^\s*proxy_request_buffering\s+off\s*;", block, re.M)
    # A chunked upload is only handed on unbuffered over HTTP/1.1.
    assert re.search(r"^\s*proxy_http_version\s+1\.1\s*;", block, re.M)


def test_the_import_location_waits_long_enough_for_a_gigabyte():
    block = _import_block()
    assert _seconds(block, "proxy_read_timeout") >= 1800
    assert _seconds(block, "proxy_send_timeout") >= 1800


def test_the_import_location_forwards_what_the_api_one_does():
    ours = _import_block()
    for line in _api_block().splitlines():
        if line.strip().startswith("proxy_set_header"):
            assert line.strip() in ours


def test_the_api_location_keeps_a_limit_of_its_own():
    """Lifting the import's limit must not lift everyone's: ``0`` on /api/
    would hand every route an unbounded body."""
    limit = _limit_bytes(_api_block())
    assert 1024 * 1024 < limit <= 1024**3
    assert "proxy_request_buffering" not in _api_block()
