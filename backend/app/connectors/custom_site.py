import hashlib
import re
from datetime import datetime, timezone
from typing import ClassVar
from urllib.parse import quote_plus, urlparse

import httpx

from .fetch import BlockedError
from .safeweb import SafeFetcher, UnsafeURLError, validate_url_syntax
from .search_discovery import discover_search_url, guess_search_urls
from .structured import parse_structured_products

MAX_CUSTOM_SITES = 5
QUERY_PLACEHOLDER = "{query}"
MAX_SEARCH_ATTEMPTS = 5
_FETCH_ERRORS = (httpx.HTTPError, PermissionError, BlockedError, UnsafeURLError)
_NOT_TRIED = object()


class NoProductDataError(Exception):
    pass


class CustomSiteConnector:
    """Searches a website the user supplied.

    Given just a website address, it finds how the site searches (its search form, a declared
    schema.org SearchAction, or a common search path), runs the search, and reads the products the
    result page declares (JSON-LD / schema.org). If no search can be found it falls back to reading
    the given page and filtering its products locally. A URL containing {query} is used as-is.
    """

    currency = None  # varies by site; the € max-price filter is applied per offer instead
    # origin -> search URL template that worked (None = discovery failed). Shared across requests.
    _discovered: ClassVar[dict[str, str | None]] = {}

    def __init__(self, url: str, name: str, fetcher: SafeFetcher):
        validate_url_syntax(url.replace(QUERY_PLACEHOLDER, "x"))
        self.url = url.strip()
        self.name = name
        self.retailer = urlparse(self.url).hostname or name
        self._fetcher = fetcher

    async def _products_at(self, url: str) -> list[dict]:
        return parse_structured_products(await self._fetcher.get_text(url), url)

    async def _find_products(self, query: str) -> tuple[list[dict], bool]:
        """Returns (products, searched_by_site). searched_by_site=False means local filtering is needed."""
        encoded = quote_plus(query.strip())
        if QUERY_PLACEHOLDER in self.url:
            return await self._products_at(self.url.replace(QUERY_PLACEHOLDER, encoded)), True

        origin = "{0.scheme}://{0.netloc}".format(urlparse(self.url))
        known = self._discovered.get(origin, _NOT_TRIED)
        if isinstance(known, str):
            return await self._products_at(known.replace(QUERY_PLACEHOLDER, encoded)), True

        page_html = await self._fetcher.get_text(self.url)
        page_products = parse_structured_products(page_html, self.url)
        if known is _NOT_TRIED:
            found = discover_search_url(page_html, self.url)
            candidates = list(dict.fromkeys([*([found] if found else []), *guess_search_urls(self.url)]))
            for template in candidates[:MAX_SEARCH_ATTEMPTS]:
                try:
                    products = await self._products_at(template.replace(QUERY_PLACEHOLDER, encoded))
                except _FETCH_ERRORS:
                    continue
                if products:
                    if len(self._discovered) > 200:
                        self._discovered.clear()
                    self._discovered[origin] = template
                    return products, True
            self._discovered[origin] = None
        return page_products, False

    async def search(self, query: str, max_price: float | None, limit: int) -> list[dict]:
        products, searched_by_site = await self._find_products(query)
        if not products:
            raise NoProductDataError(
                "Couldn't find products to search on this website. It may load them with JavaScript; "
                "try the address of one of its search or category pages."
            )

        terms = [t.lower() for t in query.replace('"', "").split() if len(t) > 1]
        slug = re.sub(r"\W+", "-", self.name)
        retrieved_at = datetime.now(timezone.utc).isoformat()
        offers: list[dict] = []
        for item in products:
            haystack = f"{item['title']} {item['description']}".lower()
            if not searched_by_site and terms and not all(term in haystack for term in terms):
                continue
            digest = hashlib.sha1(f"{item['url']}{item['title']}".encode()).hexdigest()[:10]
            offers.append(
                {
                    "id": f"{slug}-{digest}",
                    "title": item["title"],
                    "brand": item["title"].split()[0],
                    "model": item["title"],
                    "category": "",
                    "retailer": self.retailer,
                    "price": item["price"],
                    "currency": item["currency"],
                    "shipping": 0.0,
                    "total": item["price"],
                    "availability": "See retailer",
                    "url": item["url"],
                    "image": item["image"],
                    "source": self.name,
                    "retrieved_at": retrieved_at,
                }
            )
        offers.sort(key=lambda o: (o["total"], o["title"]))
        return offers[:limit]


def build_custom_connectors(urls: list[str], fetcher: SafeFetcher) -> list[CustomSiteConnector]:
    unique = list(dict.fromkeys(url.strip() for url in urls if url.strip()))
    if len(unique) > MAX_CUSTOM_SITES:
        raise ValueError(f"You can add at most {MAX_CUSTOM_SITES} websites")
    connectors, used = [], {}
    for url in unique:
        host = urlparse(url.replace(QUERY_PLACEHOLDER, "x")).hostname or "site"
        used[host] = used.get(host, 0) + 1
        name = host if used[host] == 1 else f"{host} #{used[host]}"
        connectors.append(CustomSiteConnector(url, name, fetcher))
    return connectors
