import asyncio
import ipaddress
import socket
import time
from typing import Awaitable, Callable
from urllib import robotparser
from urllib.parse import urljoin, urlparse

import httpx

from .fetch import BlockedError
from .webstore import USER_AGENT

MAX_BYTES = 2_000_000
MAX_REDIRECTS = 3
ALLOWED_PORTS = {None, 80, 443}

Resolver = Callable[[str, int], Awaitable[list[str]]]


class UnsafeURLError(ValueError):
    """The URL points somewhere this server must not fetch (internal network, odd scheme, ...)."""


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global


async def resolve_public(host: str, port: int) -> list[str]:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeURLError(f"Cannot resolve {host}") from exc
    addresses = list(dict.fromkeys(info[4][0] for info in infos))
    if not addresses or not all(_is_public(address) for address in addresses):
        raise UnsafeURLError(f"{host} does not resolve to a public internet address")
    return addresses


def validate_url_syntax(url: str) -> None:
    parts = urlparse(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UnsafeURLError("Only http:// and https:// website URLs are allowed")
    if parts.username or parts.password:
        raise UnsafeURLError("URLs with embedded credentials are not allowed")
    try:
        port = parts.port
    except ValueError as exc:
        raise UnsafeURLError("Invalid port in URL") from exc
    if port not in ALLOWED_PORTS:
        raise UnsafeURLError("Only the standard web ports 80 and 443 are allowed")


class SafeFetcher:
    """Fetches user-supplied URLs with SSRF protection.

    Every hop (including redirects) is validated and the connection is pinned to the validated
    public IP, so a hostname can't be switched to an internal address after the check.
    Also honours robots.txt, limits response size and caches pages.
    """

    def __init__(
        self,
        ttl_seconds: int = 300,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: Resolver = resolve_public,
    ):
        self.ttl_seconds = ttl_seconds
        self._transport = transport
        self._resolver = resolver
        self._robots: dict[str, robotparser.RobotFileParser] = {}
        self._pages: dict[str, tuple[float, str]] = {}

    async def _request(self, client: httpx.AsyncClient, url: str, max_bytes: int) -> httpx.Response:
        validate_url_syntax(url)
        parts = urlparse(url)
        host = parts.hostname or ""
        port = parts.port or (443 if parts.scheme == "https" else 80)
        ip = (await self._resolver(host, port))[0]
        netloc_ip = f"[{ip}]" if ":" in ip else ip
        target = parts._replace(netloc=f"{netloc_ip}:{port}").geturl()
        host_header = host if parts.port is None else f"{host}:{parts.port}"
        async with client.stream(
            "GET",
            target,
            headers={"Host": host_header},
            extensions={"sni_hostname": host},
        ) as response:
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > max_bytes:
                    raise UnsafeURLError("Page is too large to read")
            # aiter_bytes() already decoded the body, so drop headers describing the wire encoding.
            headers = {
                key: value
                for key, value in response.headers.items()
                if key.lower() not in ("content-encoding", "content-length", "transfer-encoding")
            }
            return httpx.Response(
                response.status_code,
                headers=headers,
                content=bytes(body),
                request=response.request,
            )

    async def _allowed(self, client: httpx.AsyncClient, url: str) -> bool:
        parts = urlparse(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            parser = robotparser.RobotFileParser()
            try:
                response = await self._request(client, f"{origin}/robots.txt", 200_000)
                parser.parse(response.text.splitlines() if response.status_code == 200 else [])
            except (httpx.HTTPError, UnsafeURLError):
                parser.parse(["User-agent: *", "Disallow: /"])
            self._robots[origin] = parser
        return self._robots[origin].can_fetch(USER_AGENT, url)

    async def _check_host(self, url: str) -> None:
        validate_url_syntax(url)
        parts = urlparse(url)
        await self._resolver(parts.hostname or "", parts.port or (443 if parts.scheme == "https" else 80))

    async def get_text(self, url: str) -> str:
        cached = self._pages.get(url)
        if cached and time.monotonic() - cached[0] < self.ttl_seconds:
            return cached[1]
        async with httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en,en-IN;q=0.8"},
            timeout=10.0,
            follow_redirects=False,
            trust_env=False,
            transport=self._transport,
        ) as client:
            current = url.strip()
            for _ in range(MAX_REDIRECTS + 1):
                await self._check_host(current)
                if not await self._allowed(client, current):
                    raise PermissionError(f"robots.txt disallows {current}")
                response = await self._request(client, current, MAX_BYTES)
                if response.status_code in (301, 302, 303, 307, 308) and response.headers.get("location"):
                    current = urljoin(current, response.headers["location"])
                    continue
                break
            else:
                raise UnsafeURLError("Too many redirects")

        host = urlparse(current).netloc
        if response.status_code in (403, 429, 503):
            raise BlockedError(f"{host} blocked automated access (HTTP {response.status_code})")
        if response.status_code >= 400:
            # Don't use raise_for_status(): its message contains the IP-pinned URL.
            raise httpx.HTTPError(f"{host} returned HTTP {response.status_code}")
        if "html" not in response.headers.get("content-type", "html").lower():
            raise UnsafeURLError("The URL did not return a web page")
        self._pages[url] = (time.monotonic(), response.text)
        return response.text
