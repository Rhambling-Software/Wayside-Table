"""The app's own pages may use the microphone (#1541, D392).

Recording the room asks the browser for the GM's microphone. A page served with
``microphone=()`` is denied it before the browser ever asks, whatever the GM
allows, and the recorder reads that as "blocked". Everything else the policy
denies stays denied.
"""

import re
from pathlib import Path

import pytest

NGINX_CONF = (
    Path(__file__).resolve().parents[2] / "frontend" / "nginx-security-headers.conf"
)


def _policy() -> dict[str, str]:
    if not NGINX_CONF.is_file():
        pytest.skip("nginx-security-headers.conf not found in this checkout layout")
    text = NGINX_CONF.read_text(encoding="utf-8")
    m = re.search(r'add_header Permissions-Policy "([^"]*)"', text)
    assert m, "nginx sets no Permissions-Policy"
    return dict(part.strip().split("=", 1) for part in m.group(1).split(","))


def test_microphone_is_allowed_to_the_app_itself_only():
    assert _policy()["microphone"] == "(self)"


def test_everything_else_stays_denied():
    policy = _policy()
    for feature in ("camera", "geolocation", "payment", "usb"):
        assert policy[feature] == "()"
