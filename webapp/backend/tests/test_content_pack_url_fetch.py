"""Fetching a pack from a URL, and everything the fetcher refuses (#553 §4).

An endpoint that takes a URL from a user and fetches it server-side is an SSRF
primitive unless it is bounded, so the bounds are tested rather than assumed:
the scheme, the resolved address, the redirect chain, the content type and the
size. The redirect case is the one worth having a test for on its own — a
public URL that 302s to ``127.0.0.1`` passes every check made on the URL the
user typed.
"""

from __future__ import annotations

import logging
import socket

import httpx
import pytest

from app.reference import import_service
from app.reference.import_service import PackFetchError, fetch_pack
from tests.content_pack_support import json_array_bytes

JSON_HEADERS = {"content-type": "application/json"}

#: A genuinely public address for the invented hostnames below. ``.invalid``
#: never resolves, so without this the guard would refuse every test URL for
#: the wrong reason and prove nothing about the checks that follow resolution.
#: Not a documentation range (192.0.2/24, 198.51.100/24, 203.0.113/24): Python
#: reports those as ``is_private``, which is exactly what must not be true here.
PUBLIC_ADDRESS = "93.184.216.34"


@pytest.fixture
def public_dns(monkeypatch):
    """Resolve invented hostnames to a public address; leave literal IPs alone.

    Deliberately not a stub of ``_is_private_host``: that function is the
    control under test in half this file, and stubbing it would make the
    redirect test pass whether or not the redirect target is checked at all.
    """

    def _resolve(host, *args, **kwargs):
        bare = host.strip("[]")
        try:
            socket.inet_pton(socket.AF_INET6, bare)
        except OSError:
            pass
        else:
            return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", (bare, 0, 0, 0))]
        try:
            socket.inet_aton(bare)
        except OSError:
            address = PUBLIC_ADDRESS
        else:
            address = bare
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))]

    monkeypatch.setattr(import_service.socket, "getaddrinfo", _resolve)


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler), follow_redirects=False
    )


# ── What is refused before a request is made at all ───────────────────────────


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/pack.json",
        "http://localhost/pack.json",
        "http://10.0.0.5/pack.json",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/pack.json",
    ],
)
async def test_a_private_or_loopback_address_is_refused(url):
    with pytest.raises(PackFetchError) as caught:
        await fetch_pack(url)
    assert "own network" in str(caught.value)


async def test_a_proxy_named_in_the_environment_is_not_used(monkeypatch):
    """A proxy would make the connection, so the check where it is made would
    judge the proxy's address and not the pack's."""
    monkeypatch.setattr(import_service, "_check_fetch_target", lambda url: "x")
    for name in ("NO_PROXY", "no_proxy", "HTTP_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    with pytest.raises(PackFetchError) as caught:
        await fetch_pack("http://10.0.0.5/pack.json")
    assert "own network" in str(caught.value)


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.invalid/pack.json",
        "gopher://example.invalid/pack.json",
    ],
)
async def test_only_http_and_https_are_fetched(url):
    with pytest.raises(PackFetchError) as caught:
        await fetch_pack(url)
    assert "http or https" in str(caught.value)


async def test_embedded_credentials_are_refused():
    with pytest.raises(PackFetchError) as caught:
        await fetch_pack("https://user:secret@example.invalid/pack.json")
    assert "credentials" in str(caught.value)


async def test_a_hostname_that_does_not_resolve_says_so(monkeypatch):
    def _no_such_host(*_args, **_kwargs):
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(import_service.socket, "getaddrinfo", _no_such_host)
    with pytest.raises(PackFetchError) as caught:
        await fetch_pack("https://nothing-here.invalid/pack.json")
    assert "Could not resolve" in str(caught.value)


# ── Redirects ─────────────────────────────────────────────────────────────────


async def test_a_redirect_to_a_private_address_is_refused(public_dns):
    """The check runs on every hop, not only on the URL that was typed."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "example.invalid":
            return httpx.Response(
                302, headers={"location": "http://127.0.0.1/pack.json"}
            )
        raise AssertionError("the redirect target must never be requested")

    async with _client(handler) as client:
        with pytest.raises(PackFetchError) as caught:
            await fetch_pack("https://example.invalid/pack.json", client=client)
    assert "own network" in str(caught.value)


async def test_a_redirect_to_a_public_address_is_followed(public_dns):
    payload = json_array_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "example.invalid":
            return httpx.Response(
                302, headers={"location": "https://cdn.invalid/emberhollow.json"}
            )
        return httpx.Response(200, headers=JSON_HEADERS, content=payload)

    async with _client(handler) as client:
        data, filename = await fetch_pack(
            "https://example.invalid/pack.json", client=client
        )
    assert data == payload
    assert filename == "emberhollow.json"


async def test_a_redirect_loop_stops_after_the_limit(public_dns):
    hops = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        hops["count"] += 1
        return httpx.Response(302, headers={"location": "/again"})

    async with _client(handler) as client:
        with pytest.raises(PackFetchError) as caught:
            await fetch_pack("https://example.invalid/pack.json", client=client)
    assert "redirected more than" in str(caught.value)
    assert hops["count"] == import_service.MAX_REDIRECTS + 1


# ── Size and type ─────────────────────────────────────────────────────────────


async def test_a_declared_content_length_over_the_cap_is_refused(public_dns):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={
                **JSON_HEADERS,
                "content-length": str(import_service.MAX_UPLOAD_BYTES + 1),
            },
            content=b"[]",
        )

    async with _client(handler) as client:
        with pytest.raises(PackFetchError) as caught:
            await fetch_pack("https://example.invalid/pack.json", client=client)
    assert "the limit is" in str(caught.value)


async def test_an_oversized_body_is_stopped_mid_stream(public_dns, monkeypatch):
    """A server that declares no length must not be able to fill the disk."""
    monkeypatch.setattr(import_service, "MAX_UPLOAD_BYTES", 4096)
    sent = {"bytes": 0}

    async def _endless():
        while True:
            sent["bytes"] += 1024
            yield b"x" * 1024

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers=JSON_HEADERS, content=_endless())

    async with _client(handler) as client:
        with pytest.raises(PackFetchError) as caught:
            await fetch_pack("https://example.invalid/pack.json", client=client)
    assert "larger than" in str(caught.value)
    # Stopped near the cap rather than after reading forever.
    assert sent["bytes"] <= 4096 * 2


async def test_an_html_error_page_is_refused_by_content_type(public_dns):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            content=b"<html><body>Sign in to continue</body></html>",
        )

    async with _client(handler) as client:
        with pytest.raises(PackFetchError) as caught:
            await fetch_pack("https://example.invalid/pack.json", client=client)
    assert "text/html" in str(caught.value)


async def test_an_error_status_is_reported_as_itself(public_dns):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, headers=JSON_HEADERS, content=b"[]")

    async with _client(handler) as client:
        with pytest.raises(PackFetchError) as caught:
            await fetch_pack("https://example.invalid/pack.json", client=client)
    assert "404" in str(caught.value)


async def test_a_good_url_returns_the_body_and_a_filename(public_dns):
    payload = json_array_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers=JSON_HEADERS, content=payload)

    async with _client(handler) as client:
        data, filename = await fetch_pack(
            "https://example.invalid/packs/emberhollow.json", client=client
        )
    assert data == payload
    assert filename == "emberhollow.json"


async def test_a_connection_failure_says_nothing_the_library_said(public_dns, caplog):
    """#781 — a raw httpx exception must not reach the importer as `detail`.

    The message is plain words about the request, not `str(httpx.ConnectError)`;
    the real exception is logged server-side instead.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection reset by peer", request=request)

    async with _client(handler) as client:
        with caplog.at_level(logging.WARNING, logger="app.reference.import_service"):
            with pytest.raises(PackFetchError) as caught:
                await fetch_pack("https://example.invalid/pack.json", client=client)

    detail = str(caught.value)
    assert "ConnectError" not in detail
    assert "Connection reset by peer" not in detail
    assert "Could not fetch that URL" in detail
    assert any(
        "Connection reset by peer" in record.getMessage() for record in caplog.records
    )


# ── The endpoint that uses it ─────────────────────────────────────────────────


async def test_an_unaffirmed_url_import_never_makes_the_request(
    admin_client, game_systems, monkeypatch
):
    """The endpoint is not usable as a blind fetcher without the affirmation."""
    called = {"n": 0}

    async def _fake_fetch(url, *, client=None):
        called["n"] += 1
        return json_array_bytes(), "pack.json"

    monkeypatch.setattr(import_service, "fetch_pack", _fake_fetch)

    resp = await admin_client.post(
        "/api/admin/content-packs",
        json={
            "url": "https://example.invalid/pack.json",
            "system_key": "dnd5e",
        },
    )
    assert resp.status_code == 422
    assert called["n"] == 0
    # Same body as the upload path: a sentence under `detail`, the wording to
    # agree to beside it.
    body = resp.json()
    assert isinstance(body["detail"], str)
    assert body["affirmation"]["text"]


async def test_a_refused_url_reaches_the_caller_as_a_400(
    admin_client, game_systems, monkeypatch
):
    from app.reference.affirmation import AFFIRMATION_VERSION

    async def _refuse(url, *, client=None):
        raise PackFetchError("That address is on this server's own network.")

    monkeypatch.setattr(import_service, "fetch_pack", _refuse)

    resp = await admin_client.post(
        "/api/admin/content-packs",
        json={
            "url": "http://127.0.0.1/pack.json",
            "system_key": "dnd5e",
            "affirmed": True,
            "affirmation_version": AFFIRMATION_VERSION,
        },
    )
    assert resp.status_code == 400
    assert "own network" in resp.json()["detail"]


@pytest.mark.allow_network
@pytest.mark.parametrize("proxy", [None, "http://127.0.0.1:9"])
async def test_a_name_that_changes_its_answer_is_refused(monkeypatch, proxy):
    """A public address for the check, this server's own for the connection
    (#1738). A proxy named in the environment would connect on our behalf,
    past the check, so it is not used."""
    if proxy:
        for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.setenv(name, proxy)
    answers = [PUBLIC_ADDRESS]

    def _resolve(host, port, *args, **kwargs):
        address = answers.pop() if answers else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port or 0))]

    monkeypatch.setattr(import_service.socket, "getaddrinfo", _resolve)
    with pytest.raises(PackFetchError) as caught:
        await fetch_pack("http://packs.invalid/pack.json")
    assert answers == []
    assert "own network" in str(caught.value)
