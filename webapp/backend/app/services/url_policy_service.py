"""Validation helpers for admin-configured outbound service URLs."""

import socket
from ipaddress import ip_address
from urllib.parse import SplitResult, urlsplit, urlunsplit

from app.services.guarded_http import is_local_or_metadata_ip, is_metadata_ip

# Exact hosts only — a suffix match would accept discord.com.evil.example.
DISCORD_WEBHOOK_HOSTS = frozenset(
    {
        "discord.com",
        "discordapp.com",
        "ptb.discord.com",
        "canary.discord.com",
    }
)
_DISCORD_WEBHOOK_PATH_PREFIX = "/api/webhooks/"

DISCORD_WEBHOOK_ERROR = (
    "discord_webhook_url must be a Discord webhook URL "
    "(https://discord.com/api/webhooks/...)"
)


def validate_discord_webhook_url(raw_url: str | None) -> str | None:
    """Return the trimmed Discord webhook URL, or raise ValueError.

    Stored webhook URLs are POSTed server-side from the Celery worker, so any
    non-Discord host is an SSRF primitive against the deployment's network.
    Empty/None means "no webhook configured" and is accepted.
    """
    if raw_url is None:
        return None

    trimmed = raw_url.strip()
    if not trimmed:
        return None

    parsed = urlsplit(trimmed)
    if parsed.scheme != "https":
        raise ValueError(DISCORD_WEBHOOK_ERROR)
    if parsed.username or parsed.password:
        raise ValueError(DISCORD_WEBHOOK_ERROR)
    if (parsed.hostname or "").lower() not in DISCORD_WEBHOOK_HOSTS:
        raise ValueError(DISCORD_WEBHOOK_ERROR)
    if parsed.port not in (None, 443):
        raise ValueError(DISCORD_WEBHOOK_ERROR)
    if not parsed.path.startswith(_DISCORD_WEBHOOK_PATH_PREFIX):
        raise ValueError(DISCORD_WEBHOOK_ERROR)
    return trimmed


def is_discord_webhook_url(raw_url: str | None) -> bool:
    """Return True only for a well-formed, non-empty Discord webhook URL."""
    try:
        return validate_discord_webhook_url(raw_url) is not None
    except ValueError:
        return False


def url_host(raw_url: str | None) -> str:
    """Return the host of a URL for logging.  Never returns the path (token)."""
    try:
        return urlsplit((raw_url or "").strip()).hostname or "<none>"
    except ValueError:
        return "<unparsable>"


_DEFAULT_PORTS = {"http": 80, "https": 443}


def same_service_address(one: str | None, other: str | None) -> bool:
    """True when two addresses reach the same service.

    A stored key or password was entered for one service, so it is only used
    again for that service: the same scheme, host and port. The path does not
    matter, because correcting ``/v1`` is not a change of provider. Two blanks
    are the same; anything that does not parse is only the same as itself.
    """
    one, other = (one or "").strip(), (other or "").strip()
    if one == other:
        return True

    def origin(url: str) -> tuple[str, str, int | None] | None:
        try:
            parts = urlsplit(url)
            if not parts.hostname:
                return None
            port = parts.port or _DEFAULT_PORTS.get(parts.scheme)
            return parts.scheme, parts.hostname, port
        except ValueError:
            return None

    return origin(one) is not None and origin(one) == origin(other)


def _is_shortened_ip(hostname: str) -> bool:
    """Whether the resolver would read *hostname* as an IPv4 address although
    it is not written as one: ``127.1``, ``0x7f.0.0.1``, ``2130706433``."""
    try:
        socket.inet_aton(hostname)
    except (OSError, UnicodeEncodeError):
        return False
    return True


def normalize_service_url(
    raw_url: str | None,
    *,
    allowed_internal_hosts: set[str] | None = None,
    allow_private_ip_targets: bool = False,
) -> str:
    """Normalize and validate an outbound service URL.

    This judges what is written. Where a name leads is only known when the
    connection is made, and a campaign's own address is checked again there
    (``app.services.guarded_http``).
    """
    if raw_url is None:
        return ""

    trimmed = raw_url.strip()
    if not trimmed:
        return ""

    allowed_internal_hosts = {
        host.lower() for host in (allowed_internal_hosts or set())
    }

    parsed = urlsplit(trimmed)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Service URL must use http or https")
    if not parsed.hostname:
        raise ValueError("Service URL must include a hostname")
    if parsed.username or parsed.password:
        raise ValueError("Service URL must not include embedded credentials")

    # "localhost." is localhost: a trailing dot only says the name is complete.
    hostname = parsed.hostname.lower().removesuffix(".")
    if not hostname:
        raise ValueError("Service URL must include a hostname")
    if hostname in {"localhost"} or hostname.endswith(".localhost"):
        raise ValueError("Localhost service URLs are not allowed")

    try:
        addr = ip_address(hostname)
    except ValueError:
        addr = None

    if addr is not None and is_metadata_ip(hostname):
        # No setting allows these: they hand out the host's credentials.
        raise ValueError("Private or local service URLs are not allowed")

    if hostname not in allowed_internal_hosts:
        if addr is None:
            if _is_shortened_ip(hostname):
                raise ValueError("Service URL must write its IP address in full")
            if "." not in hostname:
                raise ValueError("Untrusted internal hostname is not allowed")
        else:
            # An IPv4 address written as an IPv6 one is the IPv4 address.
            addr = getattr(addr, "ipv4_mapped", None) or addr
            if (
                is_local_or_metadata_ip(hostname)
                or addr.is_loopback
                or addr.is_link_local
                or addr.is_multicast
                or addr.is_reserved
                or addr.is_unspecified
            ):
                raise ValueError("Private or local service URLs are not allowed")
            if addr.is_private and not allow_private_ip_targets:
                raise ValueError("Private or local service URLs are not allowed")

    path = parsed.path.rstrip("/")
    host = f"[{hostname}]" if ":" in hostname else hostname
    normalized = SplitResult(
        scheme=parsed.scheme,
        netloc=f"{host}:{parsed.port}" if parsed.port else host,
        path=path,
        query="",
        fragment="",
    )
    return urlunsplit(normalized)
