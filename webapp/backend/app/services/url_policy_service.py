"""Validation helpers for admin-configured outbound service URLs."""

from ipaddress import ip_address
from urllib.parse import SplitResult, urlsplit, urlunsplit


def normalize_service_url(
    raw_url: str | None,
    *,
    allowed_internal_hosts: set[str] | None = None,
    allow_private_ip_targets: bool = False,
) -> str:
    """Normalize and validate an outbound service URL."""
    if raw_url is None:
        return ""

    trimmed = raw_url.strip()
    if not trimmed:
        return ""

    allowed_internal_hosts = {host.lower() for host in (allowed_internal_hosts or set())}

    parsed = urlsplit(trimmed)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Service URL must use http or https")
    if not parsed.hostname:
        raise ValueError("Service URL must include a hostname")
    if parsed.username or parsed.password:
        raise ValueError("Service URL must not include embedded credentials")

    hostname = parsed.hostname.lower()
    if hostname in {"localhost"} or hostname.endswith(".localhost"):
        raise ValueError("Localhost service URLs are not allowed")

    if hostname in allowed_internal_hosts:
        pass
    else:
        try:
            addr = ip_address(hostname)
        except ValueError:
            if "." not in hostname:
                raise ValueError("Untrusted internal hostname is not allowed")
        else:
            if (
                addr.is_loopback
                or addr.is_link_local
                or addr.is_multicast
                or addr.is_reserved
                or addr.is_unspecified
            ):
                raise ValueError("Private or local service URLs are not allowed")
            if addr.is_private and not allow_private_ip_targets:
                raise ValueError("Private or local service URLs are not allowed")

    path = parsed.path.rstrip("/")
    normalized = SplitResult(
        scheme=parsed.scheme,
        netloc=f"{hostname}:{parsed.port}" if parsed.port else hostname,
        path=path,
        query="",
        fragment="",
    )
    return urlunsplit(normalized)
