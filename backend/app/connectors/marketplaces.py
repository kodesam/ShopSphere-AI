import json
import re
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

from bs4 import BeautifulSoup

from .fetch import PoliteFetcher

_RUPEE_RE = re.compile(r"₹\s*([\d,]+(?:\.\d+)?)")


def _rupees(text: str) -> float | None:
    match = _RUPEE_RE.search(text)
    return float(match.group(1).replace(",", "")) if match else None


def parse_flipkart(html: str, base_url: str) -> list[dict]:
    """Reads Flipkart search results. Class names are obfuscated and change often, so this
    relies on stable signals: product links (/p/itm...), schema.org ItemList names and ₹ text."""
    soup = BeautifulSoup(html, "html.parser")
    names: dict[str, str] = {}
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except ValueError:
            continue
        for block in data if isinstance(data, list) else [data]:
            for entry in block.get("itemListElement", []) if isinstance(block, dict) else []:
                if entry.get("url") and entry.get("name"):
                    names[urlparse(entry["url"]).path] = entry["name"]

    seen: set[str] = set()
    items: list[dict] = []
    for anchor in soup.select('a[href*="/p/itm"]'):
        href = urljoin(base_url, anchor["href"])
        parsed = urlparse(href)
        if parsed.path in seen:
            continue
        price = _rupees(anchor.get_text(" ", strip=True))
        image = anchor.find("img")
        title = names.get(parsed.path) or (image.get("alt") if image else "")
        if price is None or not title:
            continue
        seen.add(parsed.path)
        pid = parse_qs(parsed.query).get("pid", [""])[0]
        items.append(
            {
                "id": pid or parsed.path.rsplit("/", 1)[-1],
                "title": title.strip(),
                "price": price,
                "url": f"{parsed.scheme}://{parsed.netloc}{parsed.path}" + (f"?pid={pid}" if pid else ""),
                "image": image.get("src", "") if image else "",
            }
        )
    return items


class MarketplaceConnector:
    """Reads a marketplace's public search page. Prices are in the marketplace's own currency."""

    def __init__(
        self,
        name: str,
        retailer: str,
        search_url: str,
        query_param: str,
        parser: Callable[[str, str], list[dict]],
        currency: str = "INR",
        fetcher: PoliteFetcher | None = None,
    ):
        self.name = name
        self.retailer = retailer
        self.currency = currency
        self._search_url = search_url
        self._query_param = query_param
        self._parser = parser
        self._fetcher = fetcher or PoliteFetcher()

    async def search(self, query: str, max_price: float | None, limit: int) -> list[dict]:
        url = f"{self._search_url}?{urlencode({self._query_param: query.strip()})}"
        html = await self._fetcher.get_text(url)
        retrieved_at = datetime.now(timezone.utc).isoformat()
        offers = []
        for item in self._parser(html, url)[:limit]:
            offers.append(
                {
                    "id": f"{self.name}-{item['id']}",
                    "title": item["title"],
                    "brand": item["title"].split()[0],
                    "model": item["title"],
                    "category": "",
                    "retailer": self.retailer,
                    "price": item["price"],
                    "currency": self.currency,
                    "shipping": 0.0,
                    "total": item["price"],
                    "availability": "See retailer",
                    "url": item["url"],
                    "image": item["image"],
                    "source": self.name,
                    "retrieved_at": retrieved_at,
                }
            )
        return offers


def marketplace_connectors() -> list[MarketplaceConnector]:
    return [
        MarketplaceConnector("flipkart", "Flipkart", "https://www.flipkart.com/search", "q", parse_flipkart),
    ]
