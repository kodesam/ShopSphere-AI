import time
from urllib import robotparser
from urllib.parse import urlparse

import httpx

from .webstore import USER_AGENT


class BlockedError(Exception):
    """The site refused automated access; we do not try to evade it."""


class PoliteFetcher:
    """Fetches public pages honestly: identifies itself, honours robots.txt, caches responses."""

    def __init__(self, ttl_seconds: int = 300, transport: httpx.AsyncBaseTransport | None = None):
        self.ttl_seconds = ttl_seconds
        self._transport = transport
        self._robots: dict[str, robotparser.RobotFileParser] = {}
        self._pages: dict[str, tuple[float, str]] = {}

    async def _allowed(self, client: httpx.AsyncClient, url: str) -> bool:
        parts = urlparse(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            parser = robotparser.RobotFileParser()
            try:
                response = await client.get(f"{origin}/robots.txt")
                parser.parse(response.text.splitlines() if response.status_code == 200 else [])
            except httpx.HTTPError:
                parser.parse(["User-agent: *", "Disallow: /"])
            self._robots[origin] = parser
        return self._robots[origin].can_fetch(USER_AGENT, url)

    async def get_text(self, url: str) -> str:
        cached = self._pages.get(url)
        if cached and time.monotonic() - cached[0] < self.ttl_seconds:
            return cached[1]
        async with httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en;q=0.9"},
            timeout=12.0,
            follow_redirects=True,
            transport=self._transport,
        ) as client:
            if not await self._allowed(client, url):
                raise PermissionError(f"robots.txt disallows {url}")
            response = await client.get(url)
        host = urlparse(url).netloc
        if response.status_code in (403, 429, 503):
            raise BlockedError(f"{host} blocked automated access (HTTP {response.status_code})")
        response.raise_for_status()
        self._pages[url] = (time.monotonic(), response.text)
        return response.text
