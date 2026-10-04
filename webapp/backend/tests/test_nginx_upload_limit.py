"""nginx lets through every upload the backend accepts (#1057).

nginx's default ``client_max_body_size`` is 1 MB. With none set, a deployed
build refused every map, handout file, larger picture and campaign import with
nginx's own 413, before the backend, which has the real limits and says them in
words, ever saw the request. The backend suite calls the app directly and the
journeys upload small files, so nothing noticed.
"""

import re
from pathlib import Path

import pytest

from app.config import settings

NGINX_CONF = Path(__file__).resolve().parents[2] / "frontend" / "nginx.conf"

# The campaign import's own cap (routers/campaigns.py, import_campaign_endpoint).
IMPORT_MAX_BYTES = 100 * 1024 * 1024

_UNITS = {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3}


def _api_block() -> str:
    if not NGINX_CONF.is_file():
        pytest.skip("nginx.conf not found in this checkout layout")
    conf = NGINX_CONF.read_text(encoding="utf-8")
    assert "location /api/ {" in conf
    return conf.split("location /api/ {", 1)[1].split("}", 1)[0]


def _limit_bytes(block: str) -> int:
    match = re.search(r"^\s*client_max_body_size\s+(\d+)([kKmMgG]?)\s*;", block, re.M)
    assert (
        match
    ), "the /api/ location sets no client_max_body_size: nginx's default is 1 MB"
    return int(match.group(1)) * _UNITS[match.group(2).lower()]


def test_the_api_proxy_sets_an_upload_limit():
    assert _limit_bytes(_api_block()) > 1024 * 1024


def test_the_proxy_limit_is_above_every_upload_the_backend_accepts():
    largest = max(
        settings.media_max_upload_bytes,
        settings.map_max_upload_bytes,
        IMPORT_MAX_BYTES,
    )
    # A multipart body is a little larger than the file inside it.
    assert _limit_bytes(_api_block()) >= largest + 1024 * 1024
