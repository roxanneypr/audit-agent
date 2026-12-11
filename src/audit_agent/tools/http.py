"""Shared HTTP helpers, including a basic SSRF guard for user-supplied URLs."""

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

import httpx

from audit_agent.config import Settings


class UnsafeURLError(ValueError):
    """The URL points at a non-public host (localhost, private network, etc.)."""


def build_client(settings: Settings) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=settings.http_timeout_s,
        headers={"User-Agent": settings.user_agent},
        follow_redirects=False,  # redirects are followed manually so every hop is checked
    )


async def _resolve_host(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


def _is_public_ip(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    return addr.is_global and not addr.is_multicast


async def ensure_public_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise UnsafeURLError(f"Unsupported URL scheme: {parts.scheme!r}")
    host = parts.hostname
    if not host or host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        raise UnsafeURLError(f"Refusing to fetch non-public host: {host!r}")
    try:
        candidates = [str(ipaddress.ip_address(host))]
    except ValueError:
        try:
            candidates = await _resolve_host(host)
        except socket.gaierror as exc:
            raise UnsafeURLError(f"Could not resolve host {host!r}") from exc
    if not candidates or not all(_is_public_ip(ip) for ip in candidates):
        raise UnsafeURLError(f"Refusing to fetch non-public host: {host!r}")
