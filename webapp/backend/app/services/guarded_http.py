"""Which addresses the server may connect to, and connections that keep to it.

Three features send requests to an address somebody other than the administrator
typed: a picture brought in from the web, a content pack read from a link, and a
campaign's own AI service. A
check on the URL's text cannot settle where the request goes, because a name
says nothing about the address behind it, and a DNS server can give a harmless
answer to the check and another to the connection. So the check is made where
the connection is: :class:`GuardedBackend` resolves the name, judges every
answer, and connects to an address it judged.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Callable

import httpcore
import httpx

# Private / reserved IP ranges to block for SSRF protection.
_BLOCKED_NETWORKS = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),  # link-local
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
    # Transition prefixes that carry an IPv4 address inside them. No picture
    # host needs one, and Python calls 64:ff9b::/96 global, so they are
    # blocked outright (and their embedded IPv4 address is checked as well).
    ipaddress.ip_network("64:ff9b::/96"),  # NAT64
    ipaddress.ip_network("64:ff9b:1::/48"),  # local-use NAT64
    ipaddress.ip_network("2002::/16"),  # 6to4
    ipaddress.ip_network("2001::/32"),  # Teredo
    ipaddress.ip_network("fec0::/10"),  # deprecated site-local
    ipaddress.ip_network("::/96"),  # IPv4-compatible (deprecated)
    ipaddress.ip_network("224.0.0.0/4"),  # IPv4 multicast
    ipaddress.ip_network("ff00::/8"),  # IPv6 multicast
]

#: Cloud metadata services: they hand out credentials to whoever asks, so no
#: setting allows them.
_METADATA_IPS = frozenset(
    ipaddress.ip_address(a)
    for a in (
        "169.254.169.254",  # AWS, GCP, Azure, most others
        "169.254.170.2",  # AWS ECS task credentials
        "100.100.100.200",  # Alibaba
        "fd00:ec2::254",  # AWS IPv6
    )
)

#: Addresses that are never a service on somebody's network.
_NOT_A_SERVICE = [
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("240.0.0.0/4"),
    ipaddress.ip_network("::/128"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("ff00::/8"),
]


class AddressRefused(RuntimeError):
    """A campaign's own AI address leads somewhere the server won't connect.

    Not a connection error on purpose: those are retried, and trying again does
    not move the address. The message is safe to show, and names no address.
    """


def is_metadata_ip(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str.split("%", 1)[0])
    except ValueError:
        return True
    candidates = [addr]
    if addr.version == 6:
        candidates += [a for a in (addr.ipv4_mapped, addr.sixtofour) if a is not None]
        if addr in ipaddress.ip_network("64:ff9b::/96"):
            candidates.append(ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF))
    return any(a in _METADATA_IPS for a in candidates)


def is_blocked_ip(ip_str: str, private_ok: bool = False) -> bool:
    """Whether *ip_str* is anything but a public address (#1181).

    The listed ranges, and then anything Python does not call global
    (``0.0.0.0/8``, carrier-grade NAT ``100.64.0.0/10``, documentation and
    benchmarking ranges, multicast, reserved), so a range nobody thought to
    list is refused rather than allowed. An IPv4 address written as an IPv6
    one (``::ffff:10.0.0.1``) is judged as the IPv4 address it is. A scope id
    (``fe80::1%eth0``) is dropped first; an address that does not parse is
    blocked."""
    if is_metadata_ip(ip_str):
        return True
    if private_ok:
        # One trusted host (an administrator listed it): its own private,
        # loopback or link-local address is fine; nothing else changes.
        return False
    try:
        addr = ipaddress.ip_address(ip_str.split("%", 1)[0])
    except ValueError:
        return True
    if addr.version == 6:
        embedded = [addr.ipv4_mapped, addr.sixtofour]
        if addr.teredo is not None:
            embedded.append(addr.teredo[1])
        if addr in ipaddress.ip_network("64:ff9b::/96"):
            embedded.append(ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF))
        if any(v4 is not None and is_blocked_ip(str(v4)) for v4 in embedded):
            return True
    if any(addr in net for net in _BLOCKED_NETWORKS):
        return True
    return not addr.is_global


def is_local_or_metadata_ip(ip_str: str) -> bool:
    """Whether *ip_str* is refused even where private addresses are allowed:
    this machine, link-local, multicast, reserved, or a metadata service. An
    IPv4 address inside an IPv6 one is judged as the IPv4 address."""
    if is_metadata_ip(ip_str):
        return True
    addr = ipaddress.ip_address(ip_str.split("%", 1)[0])
    if addr.version == 6:
        inner = addr.ipv4_mapped or addr.sixtofour
        if addr in ipaddress.ip_network("64:ff9b::/96"):
            inner = ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
        if inner is not None:
            addr = inner
    return any(addr in net for net in _NOT_A_SERVICE)


class GuardedBackend:
    """An httpcore network backend that connects only where *refused* allows.

    *refused* takes the host and one resolved address, and says whether to turn
    it down. One bad answer turns down the name: a host that is sometimes
    inside is not one to trust. TLS still names the host, so certificates are
    checked as always."""

    def __init__(
        self,
        refused: Callable[[str, str], bool],
        error: Callable[[], Exception],
    ) -> None:
        self._inner = httpcore.AnyIOBackend()
        self._refused = refused
        self._error = error

    async def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):
        try:
            # getaddrinfo blocks: off the event loop.
            async with asyncio.timeout(timeout):
                results = await asyncio.to_thread(
                    socket.getaddrinfo, host, port, 0, socket.SOCK_STREAM
                )
        except TimeoutError as exc:
            raise httpcore.ConnectTimeout(str(exc)) from exc
        except OSError as exc:
            raise httpcore.ConnectError(str(exc)) from exc
        addresses = list(dict.fromkeys(sockaddr[0] for *_rest, sockaddr in results))
        if not addresses or any(self._refused(host, ip) for ip in addresses):
            raise self._error()
        for address in addresses:
            try:
                return await self._inner.connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout):
                # The next one may answer: a name often has an IPv6 address
                # this host cannot reach beside an IPv4 one it can.
                if address == addresses[-1]:
                    raise

    async def connect_unix_socket(self, *args, **kwargs):
        raise self._error()

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def guarded_transport(backend: GuardedBackend) -> httpx.AsyncHTTPTransport:
    """An httpx transport whose connections go through *backend*."""
    transport = httpx.AsyncHTTPTransport()
    transport._pool = httpcore.AsyncConnectionPool(
        ssl_context=httpx.create_ssl_context(),
        network_backend=backend,
        http1=True,
        http2=False,
    )
    return transport


def _service_address_refused(host: str, ip: str) -> bool:
    """The policy for a campaign's own AI address, the same one its text is
    held to when it is saved (``url_policy_service.normalize_service_url``)."""
    from app.config import settings
    from app.services.settings_service import allowed_ai_internal_hosts

    if host.lower() in {h.lower() for h in allowed_ai_internal_hosts()}:
        # A name the administrator trusts, such as the bundled ``ollama``.
        return is_metadata_ip(ip)
    if settings.allow_private_service_urls:
        return is_local_or_metadata_ip(ip)
    return is_blocked_ip(ip)


def ai_client(*, timeout, campaign_address: bool) -> httpx.AsyncClient:
    """The HTTP client for one request to an AI service.

    *campaign_address* is true when a GM typed the address (the config's own
    ``campaign_address``): the connection is then checked. The administrator's
    address is theirs to choose, and may well be a name for a machine on the
    local network, so it gets a plain client. A checked client does not use a
    proxy from the environment, which would connect somewhere else on its
    behalf.
    """
    if not campaign_address:
        return httpx.AsyncClient(timeout=timeout)
    backend = GuardedBackend(
        _service_address_refused,
        lambda: AddressRefused(
            "This campaign's own AI address leads to a private or local "
            "address, which this server doesn't connect to. Check it in the "
            "campaign's AI settings."
        ),
    )
    return httpx.AsyncClient(
        timeout=timeout, transport=guarded_transport(backend), trust_env=False
    )
