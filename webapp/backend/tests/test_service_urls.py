"""Where a campaign's own AI address may lead (#1691).

A GM may point a campaign at an AI service of its own. The address is judged
as it is written when it is saved, and again by where it leads when the
connection is made, because a name says nothing about the address behind it.
The administrator's own address is not checked at the connection: it is often
a name for a machine on the local network.

DNS answers are faked and the connection is a stand-in that records where it
would have gone, so nothing here reaches the network.
"""

from __future__ import annotations

import socket
import wave
from types import SimpleNamespace

import httpcore
import httpx
import pytest

from app.config import settings
from app.providers import asr
from app.providers.llm import LLMConfig
from app.providers.registry import asr_provider_for
from app.services import (
    audio_service,
    guarded_http,
    llm_service,
    recorded_tracks,
    summary_writer,
)
from app.services.guarded_http import AddressRefused
from app.services.settings_service import WhisperConfig
from app.services.url_policy_service import normalize_service_url

PUBLIC = "93.184.216.34"
NAME = "ai.example.test"
URL = f"http://{NAME}:9000"

INSIDE = [
    "127.0.0.1",
    "10.1.1.7",
    "192.168.0.10",
    "169.254.169.254",
    "0.0.0.0",
    "::1",
    "fd00:ec2::254",
    "::ffff:10.0.0.1",
]


class _Dialled(Exception):
    """The stand-in connection was opened."""


@pytest.fixture
def dns(monkeypatch):
    """Set what a name resolves to; ``dns.dialled`` is where connections went."""
    state = SimpleNamespace(answers=[PUBLIC], dialled=[], refuse=set())

    def fake(host, port, *args, **kwargs):
        return [
            (
                socket.AF_INET6 if ":" in ip else socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                (ip, port),
            )
            for ip in state.answers
        ]

    async def connect(self, host, port, **kwargs):
        state.dialled.append((host, port))
        if host in state.refuse:
            raise httpcore.ConnectError("unreachable")
        raise _Dialled

    monkeypatch.setattr(guarded_http.socket, "getaddrinfo", fake)
    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", connect)
    return state


def _llm(provider: str, *, campaign_address: bool = True) -> LLMConfig:
    return LLMConfig(
        endpoint_url=URL,
        api_key="k",
        model="m",
        provider=provider,
        campaign_address=campaign_address,
    )


def test_a_checked_client_ignores_a_proxy_from_the_environment(monkeypatch):
    """A proxy would connect to the address on the server's behalf, unchecked."""
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example:3128")
    for address in ("http://ai.example/v1", "https://ai.example/v1"):
        url = httpx.URL(address)
        checked = guarded_http.ai_client(timeout=5, campaign_address=True)
        assert checked._transport_for_url(url) is checked._transport
        plain = guarded_http.ai_client(timeout=5, campaign_address=False)
        assert plain._transport_for_url(url) is not plain._transport


def _whisper(provider: str, *, campaign_address: bool = True) -> WhisperConfig:
    return WhisperConfig(
        endpoint_url=URL,
        api_key="k",
        provider=provider,
        model="whisper-1",
        campaign_address=campaign_address,
    )


@pytest.fixture
def clip(tmp_path):
    path = tmp_path / "1.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\0\0" * 16000)
    return path


# ── The connection ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("inside", INSIDE)
async def test_a_name_that_leads_inside_is_not_connected_to(dns, inside):
    dns.answers = [inside]

    with pytest.raises(AddressRefused) as refused:
        await llm_service.generate_structured_text("hello", _llm("ollama"))

    assert dns.dialled == []
    assert inside not in str(refused.value)


@pytest.mark.parametrize("provider", ["ollama", "llamacpp", "openai", "anthropic"])
async def test_every_writing_adapter_is_checked(dns, provider):
    dns.answers = ["10.1.1.7"]

    with pytest.raises(AddressRefused):
        await llm_service.generate_structured_text("hello", _llm(provider))

    assert dns.dialled == []


@pytest.mark.parametrize("provider", ["ollama", "llamacpp", "openai", "anthropic"])
async def test_every_summary_adapter_is_checked(dns, provider):
    dns.answers = ["10.1.1.7"]

    with pytest.raises(AddressRefused):
        await summary_writer.summarise(
            "Wren: hello there.", "Amberwake", None, _llm(provider), use_beats=False
        )

    assert dns.dialled == []


@pytest.mark.real_asr_probe
@pytest.mark.parametrize("provider", ["local_whisper", "openai"])
async def test_a_transcription_is_checked(dns, clip, provider):
    dns.answers = ["10.1.1.7"]
    config = _whisper(provider)

    with pytest.raises(AddressRefused):
        await audio_service.transcribe_with_optional_vad(
            [recorded_tracks.Track(path=clip, label="Wren", owner_id="1")],
            config.endpoint_url,
            config.api_key,
            None,
            asr_provider=config.provider,
            asr_model=config.model,
            asr_campaign_address=config.campaign_address,
        )

    assert dns.dialled == []


async def test_one_answer_inside_turns_the_name_down(dns):
    dns.answers = [PUBLIC, "127.0.0.1"]

    with pytest.raises(AddressRefused):
        await llm_service.generate_structured_text("hello", _llm("ollama"))

    assert dns.dialled == []


async def test_the_connection_goes_to_the_address_that_was_checked(dns):
    """Not to the name, which could answer differently the second time."""
    with pytest.raises(_Dialled):
        await llm_service.generate_structured_text("hello", _llm("ollama"))

    assert dns.dialled == [(PUBLIC, 9000)]


async def test_the_next_address_is_tried_when_the_first_does_not_answer(dns):
    first = "2606:2800:220:1:248:1893:25c8:1946"
    dns.answers = [first, PUBLIC]
    dns.refuse = {first}

    with pytest.raises(_Dialled):
        await llm_service.generate_structured_text("hello", _llm("ollama"))

    assert [host for host, _port in dns.dialled] == [first, PUBLIC]


async def test_the_administrators_address_is_connected_to_as_before(dns):
    dns.answers = ["10.1.1.7"]

    with pytest.raises(_Dialled):
        await llm_service.generate_structured_text(
            "hello", _llm("ollama", campaign_address=False)
        )

    assert dns.dialled == [(NAME, 9000)]


async def test_private_addresses_can_be_allowed_but_not_this_machine(dns, monkeypatch):
    monkeypatch.setattr(settings, "allow_private_service_urls", True)
    dns.answers = ["10.1.1.7"]
    with pytest.raises(_Dialled):
        await llm_service.generate_structured_text("hello", _llm("ollama"))

    for never in ("127.0.0.1", "169.254.169.254", "::1", "100.100.100.200"):
        dns.answers = [never]
        with pytest.raises(AddressRefused):
            await llm_service.generate_structured_text("hello", _llm("ollama"))
    assert dns.dialled == [("10.1.1.7", 9000)]


async def test_a_trusted_host_may_be_inside(dns, monkeypatch):
    monkeypatch.setattr(settings, "trusted_internal_service_hosts", NAME)
    dns.answers = ["172.18.0.5"]
    with pytest.raises(_Dialled):
        await llm_service.generate_structured_text("hello", _llm("ollama"))

    dns.answers = ["169.254.169.254"]
    with pytest.raises(AddressRefused):
        await llm_service.generate_structured_text("hello", _llm("ollama"))
    assert dns.dialled == [("172.18.0.5", 9000)]


@pytest.mark.real_asr_probe
async def test_a_refused_probe_is_not_remembered_for_the_administrator(
    dns, monkeypatch
):
    """The cache is keyed by address, and the administrator may use the same one."""
    dns.answers = ["10.1.1.7"]
    asr._capability_cache.pop(URL, None)
    await asr.resolve_capabilities(asr_provider_for(_whisper("local_whisper")))
    assert URL not in asr._capability_cache

    async def healthy(self, url, **kwargs):
        return httpx.Response(
            200, json={"api_version": 2, "capabilities": {"word_timestamps": True}}
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", healthy)
    try:
        found = await asr.resolve_capabilities(
            asr_provider_for(_whisper("local_whisper", campaign_address=False))
        )
    finally:
        asr._capability_cache.pop(URL, None)
    assert found.word_timestamps is True


# ── The address as it is written ──────────────────────────────────────────────


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:9000",
        "http://169.254.169.254/latest",
        "http://[::1]:9000",
        "http://[::ffff:127.0.0.1]:9000",
        "http://[::ffff:169.254.169.254]/",
        "http://[fd00:ec2::254]/",
        "http://100.100.100.200/",
        "http://0.0.0.0:9000",
        "http://localhost.:9000",
        "http://127.1:9000",
        "http://2130706433:9000",
        "http://0x7f.0.0.1:9000",
    ],
)
def test_this_machine_and_metadata_are_refused_with_private_allowed(url):
    with pytest.raises(ValueError):
        normalize_service_url(url, allow_private_ip_targets=True)


@pytest.mark.parametrize(
    ("url", "kept"),
    [
        ("http://10.1.1.7:9000/v1/", "http://10.1.1.7:9000/v1"),
        ("http://[fd12:3456::7]:9000", "http://[fd12:3456::7]:9000"),
        ("http://[::ffff:10.1.1.7]:9000", "http://[::ffff:10.1.1.7]:9000"),
    ],
)
def test_a_private_address_is_kept_whole_when_allowed(url, kept):
    assert normalize_service_url(url, allow_private_ip_targets=True) == kept
    with pytest.raises(ValueError):
        normalize_service_url(url)


def test_a_trusted_host_can_never_be_a_metadata_service():
    with pytest.raises(ValueError):
        normalize_service_url(
            "http://169.254.169.254/", allowed_internal_hosts={"169.254.169.254"}
        )


def test_a_public_name_keeps_its_port_and_path():
    assert (
        normalize_service_url("https://API.example.com.:8443/v1/")
        == "https://api.example.com:8443/v1"
    )
