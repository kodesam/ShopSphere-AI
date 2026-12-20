import asyncio
import re
import time
from datetime import datetime, timezone
from urllib import robotparser
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

USER_AGENT = "ShopSphereBot/0.1 (+demo; respects robots.txt)"
_PRICE_RE = re.compile(r"[\d.,]+")


def _parse_price(raw: str) -> float | None:
    match = _PRICE_RE.search(raw.replace(",", ""))
    try:
        return float(match.group()) if match else None
    except ValueError:
        return None


def parse_products(html: str, base_url: str) -> list[dict]:
    """Extract schema.org Product microdata (itemtype .../Product) from a listing page."""
    soup = BeautifulSoup(html, "html.parser")
    products: list[dict] = []
    for node in soup.select('[itemtype$="schema.org/Product"]'):
        name_el = node.select_one('[itemprop="name"]')
        price_el = node.select_one('[itemprop="price"]')
        if not name_el or not price_el:
            continue
        price = _parse_price(price_el.get("content") or price_el.get_text())
        title = (name_el.get("title") or name_el.get_text()).strip()
        if price is None or not title:
            continue
        currency_el = node.select_one('[itemprop="priceCurrency"]')
        desc_el = node.select_one('[itemprop="description"]')
        image_el = node.select_one('[itemprop="image"]')
        link = name_el if name_el.name == "a" else node.find("a", href=True)
        products.append(
            {
                "title": title,
                "description": desc_el.get_text(strip=True) if desc_el else "",
                "price": price,
                "currency": (currency_el.get("content") if currency_el else None) or "USD",
                "url": urljoin(base_url, link["href"]) if link and link.get("href") else base_url,
                "image": urljoin(base_url, image_el["src"]) if image_el and image_el.get("src") else "",
            }
        )
    return products


class SchemaOrgStoreConnector:
    """Searches a retailer by reading its public listing pages and extracting product microdata.

    No retailer API is used. It checks robots.txt, identifies itself, caches pages and
    filters the extracted products against the query locally.
    """

    currency = "USD"

    def __init__(
        self,
        name: str,
        retailer: str,
        base_url: str,
        listing_paths: dict[str, str],
        pages: dict[str, int] | None = None,
        ttl_seconds: int = 300,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.name = name
        self.retailer = retailer
        self.base_url = base_url
        self.listing_paths = listing_paths
        self.pages = pages or {}
        self.ttl_seconds = ttl_seconds
        self._transport = transport
        self._cache: dict[str, tuple[float, list[dict]]] = {}
        self._robots: robotparser.RobotFileParser | None = None

    async def _allowed(self, client: httpx.AsyncClient, url: str) -> bool:
        if self._robots is None:
            parts = urlparse(self.base_url)
            robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
            parser = robotparser.RobotFileParser()
            try:
                response = await client.get(robots_url)
                if response.status_code == 200:
                    parser.parse(response.text.splitlines())
                else:
                    parser.parse([])
            except httpx.HTTPError:
                # If robots.txt can't be read, stay conservative.
                parser.parse(["User-agent: *", "Disallow: /"])
            self._robots = parser
        return self._robots.can_fetch(USER_AGENT, url)

    async def _listing(self, client: httpx.AsyncClient, category: str, path: str) -> list[dict]:
        url = urljoin(self.base_url, path)
        cached = self._cache.get(url)
        if cached and time.monotonic() - cached[0] < self.ttl_seconds:
            return cached[1]
        if not await self._allowed(client, url):
            raise PermissionError(f"robots.txt disallows {url}")
        response = await client.get(url)
        response.raise_for_status()
        items = parse_products(response.text, url)
        for item in items:
            item["category"] = category
        self._cache[url] = (time.monotonic(), items)
        return items

    async def search(self, query: str, max_price: float | None, limit: int) -> list[dict]:
        terms = [t.lower() for t in query.replace('"', "").split() if len(t) > 1]
        async with httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT},
            timeout=10.0,
            follow_redirects=True,
            transport=self._transport,
        ) as client:
            await self._allowed(client, self.base_url)  # load robots.txt once before fetching in parallel
            gate = asyncio.Semaphore(4)

            async def fetch(category: str, path: str) -> list[dict]:
                async with gate:
                    return await self._listing(client, category, path)

            pages = await asyncio.gather(
                *(
                    fetch(cat, path if n == 1 else f"{path}?page={n}")
                    for cat, path in self.listing_paths.items()
                    for n in range(1, self.pages.get(cat, 1) + 1)
                )
            )

        retrieved_at = datetime.now(timezone.utc).isoformat()
        results: list[dict] = []
        for item in (i for page in pages for i in page):
            haystack = f"{item['title']} {item['description']} {item['category']}".lower()
            if terms and not all(term in haystack for term in terms):
                continue
            if max_price is not None and item["price"] > max_price:
                continue
            slug = re.sub(r"\W+", "-", item["url"].split("//", 1)[-1]).strip("-")
            results.append(
                {
                    "id": f"{self.name}-{slug}",
                    "title": item["title"],
                    "brand": item["title"].split()[0],
                    "model": item["title"],
                    "category": item["category"],
                    "retailer": self.retailer,
                    "price": item["price"],
                    "currency": item["currency"],
                    "shipping": 0.0,
                    "total": item["price"],
                    "availability": "Unknown",
                    "url": item["url"],
                    "image": item["image"],
                    "source": self.name,
                    "retrieved_at": retrieved_at,
                }
            )
        results.sort(key=lambda r: (r["total"], r["title"]))
        return results[:limit]


def default_live_connectors() -> list[SchemaOrgStoreConnector]:
    return [
        SchemaOrgStoreConnector(
            name="webscraper-test-store",
            retailer="WebScraper Test Store",
            base_url="https://webscraper.io/test-sites/e-commerce/static/",
            listing_paths={
                "laptops": "computers/laptops",
                "tablets": "computers/tablets",
                "phones": "phones/touch",
            },
            pages={"laptops": 20, "tablets": 4, "phones": 2},
        )
    ]
