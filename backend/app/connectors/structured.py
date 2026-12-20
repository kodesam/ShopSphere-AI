import json
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .webstore import _parse_price, parse_products


def _first(value):
    return value[0] if isinstance(value, list) and value else value


def _image_url(value) -> str:
    value = _first(value)
    if isinstance(value, dict):
        value = value.get("url") or value.get("contentUrl")
    return value if isinstance(value, str) else ""


def _types(node: dict) -> list[str]:
    raw = node.get("@type", [])
    return [raw] if isinstance(raw, str) else [t for t in raw if isinstance(t, str)]


def _walk(node):
    """Yield every dict inside a JSON-LD document, including @graph, ItemList and nested items."""
    if isinstance(node, list):
        for entry in node:
            yield from _walk(entry)
    elif isinstance(node, dict):
        yield node
        for value in node.values():
            if isinstance(value, (dict, list)):
                yield from _walk(value)


def _offer_price(offers) -> tuple[float | None, str]:
    offer = _first(offers)
    if not isinstance(offer, dict):
        return None, "USD"
    if "AggregateOffer" in _types(offer) or "lowPrice" in offer:
        raw = offer.get("lowPrice", offer.get("price"))
    else:
        raw = offer.get("price")
        if raw is None and isinstance(_first(offer.get("offers")), dict):
            return _offer_price(offer["offers"])
    price = float(raw) if isinstance(raw, (int, float)) else _parse_price(str(raw or ""))
    return price, str(offer.get("priceCurrency") or "USD")


def parse_json_ld_products(html: str, base_url: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    items: list[dict] = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or script.get_text() or "")
        except ValueError:
            continue
        for node in _walk(data):
            if "Product" not in _types(node) or not node.get("name"):
                continue
            price, currency = _offer_price(node.get("offers"))
            if price is None:
                continue
            offer = _first(node.get("offers"))
            url = node.get("url") or (offer.get("url") if isinstance(offer, dict) else None)
            items.append(
                {
                    "title": str(node["name"]).strip(),
                    "description": str(node.get("description") or "")[:300],
                    "price": price,
                    "currency": currency,
                    "url": urljoin(base_url, url) if isinstance(url, str) and url else base_url,
                    "image": urljoin(base_url, _image_url(node.get("image"))) if node.get("image") else "",
                }
            )
    return items


def parse_structured_products(html: str, base_url: str) -> list[dict]:
    """Reads products a page declares for search engines: JSON-LD and schema.org microdata."""
    seen: set[tuple[str, float]] = set()
    unique: list[dict] = []
    for item in [*parse_json_ld_products(html, base_url), *parse_products(html, base_url)]:
        key = (item["title"].lower(), item["price"])
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique
