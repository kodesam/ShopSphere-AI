from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable


@dataclass(frozen=True)
class Offer:
    id: str
    title: str
    brand: str
    model: str
    category: str
    retailer: str
    price: float
    currency: str
    shipping: float
    availability: str
    url: str
    image: str
    source: str


NOW = datetime.now(timezone.utc).isoformat()

CATALOG: tuple[Offer, ...] = (
    Offer("tv-sam-qn55-1", "Samsung 55-inch QN55 4K Neo QLED", "Samsung", "QN55QN90C", "tv", "NovaElectronics", 579.99, "EUR", 19.99, "In stock", "https://example.com/samsung-qn55qn90c", "", "demo-catalog"),
    Offer("tv-sam-qn55-2", "Samsung 55\" 4K Neo QLED, QN90C", "Samsung", "QN55QN90C", "tv", "PixelMart", 594.00, "EUR", 0.0, "In stock", "https://example.com/pixel-samsung-qn55", "", "demo-catalog"),
    Offer("tv-lg-oled55-1", "LG 55-inch OLED evo 4K TV", "LG", "OLED55C3", "tv", "NovaElectronics", 649.00, "EUR", 14.99, "In stock", "https://example.com/lg-oled55c3", "", "demo-catalog"),
    Offer("tv-lgh-oled55-2", "LG OLED55 C3 55\" 4K HDR", "LG", "OLED55C3", "tv", "ScreenHub", 629.99, "EUR", 9.99, "Only 3 left", "https://example.com/screenhub-lg-oled55", "", "demo-catalog"),
    Offer("tv-tcl-55-1", "TCL 55QLED760 55-inch 4K Smart TV", "TCL", "55QLED760", "tv", "PixelMart", 429.99, "EUR", 12.99, "In stock", "https://example.com/tcl-55qled", "", "demo-catalog"),
    Offer("tv-his-55-1", "Hisense 55A6K 55-inch 4K UHD", "Hisense", "55A6K", "tv", "ScreenHub", 399.00, "EUR", 0.0, "In stock", "https://example.com/hisense-55a6k", "", "demo-catalog"),
    Offer("head-jbl-1", "JBL Tune 770NC Wireless Headphones", "JBL", "JBLT770NC", "headphones", "NovaElectronics", 89.99, "EUR", 4.99, "In stock", "https://example.com/jbl-770nc", "", "demo-catalog"),
    Offer("head-sony-1", "Sony WH-1000XM5 Noise Cancelling Headphones", "Sony", "WH1000XM5", "headphones", "PixelMart", 279.00, "EUR", 0.0, "In stock", "https://example.com/sony-xm5", "", "demo-catalog"),
)


def search_catalog(query: str, max_price: float | None = None, limit: int = 10) -> list[dict]:
    terms = [term.lower() for term in query.replace('"', "").split() if len(term) > 1]
    matches: list[Offer] = []
    for offer in CATALOG:
        haystack = f"{offer.title} {offer.brand} {offer.model} {offer.category}".lower()
        if terms and not all(term in haystack for term in terms if term not in {"inch", "inches"}):
            continue
        total = offer.price + offer.shipping
        if max_price is not None and total > max_price:
            continue
        matches.append(offer)

    ranked = sorted(matches, key=lambda offer: (offer.price + offer.shipping, offer.title))
    return [serialize_offer(offer) for offer in ranked[:limit]]


def serialize_offer(offer: Offer) -> dict:
    return {
        "id": offer.id,
        "title": offer.title,
        "brand": offer.brand,
        "model": offer.model,
        "category": offer.category,
        "retailer": offer.retailer,
        "price": offer.price,
        "currency": offer.currency,
        "shipping": offer.shipping,
        "total": round(offer.price + offer.shipping, 2),
        "availability": offer.availability,
        "url": offer.url,
        "image": offer.image,
        "source": offer.source,
        "retrieved_at": NOW,
    }
