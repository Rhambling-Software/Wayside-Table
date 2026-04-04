"""Shared slowapi rate-limiter instance."""

from ipaddress import ip_address

from fastapi import Request
from slowapi import Limiter


def _is_private_or_loopback(host: str) -> bool:
    """Return True when the immediate peer is a private/loopback address."""
    try:
        addr = ip_address(host)
    except ValueError:
        return host in {"localhost", "testclient"}
    return addr.is_private or addr.is_loopback or addr.is_link_local


def get_rate_limit_key(request: Request) -> str:
    """Use proxy-forwarded client IP only when the immediate peer is trusted."""
    client_host = request.client.host if request.client else "unknown"
    forwarded_for = request.headers.get("x-forwarded-for", "")
    if forwarded_for and _is_private_or_loopback(client_host):
        original_ip = forwarded_for.split(",")[0].strip()
        if original_ip:
            return original_ip
    return client_host


limiter = Limiter(key_func=get_rate_limit_key)
