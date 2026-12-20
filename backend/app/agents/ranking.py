"""Ranking Agent: filters out ineligible offers, scores the rest transparently and explains the top results."""

import re
from datetime import datetime, timezone

# Score weights (sum = 100).
WEIGHTS = {"price": 45, "relevance": 20, "availability": 10, "trust": 10, "match": 10, "freshness": 5}
SOURCE_TRUST = {"demo-catalog": 0.7, "flipkart": 0.9, "webscraper-test-store": 0.4}
DEFAULT_TRUST = 0.6  # user-supplied websites
_UNAVAILABLE = re.compile(r"out of stock|sold out|unavailable|currently unavailable", re.I)
_WORD = re.compile(r"[a-z0-9]+", re.I)
_FILLER = {"inch", "inches", "in", "the", "and", "for", "with"}


def _query_terms(query: str) -> list[str]:
    return [t for t in (w.lower() for w in _WORD.findall(query)) if len(t) > 1 and t not in _FILLER]


def _relevance(offer: dict, terms: list[str]) -> float:
    if not terms:
        return 1.0
    haystack = f"{offer['title']} {offer.get('brand', '')} {offer.get('category', '')}".lower()
    return sum(1 for term in terms if term in haystack) / len(terms)


def _freshness(offer: dict) -> float:
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(offer["retrieved_at"])).total_seconds()
    except (KeyError, ValueError):
        return 0.5
    return 1.0 if age < 900 else 0.7 if age < 3600 else 0.4


_SYMBOLS = {"EUR": "€", "USD": "$", "INR": "₹", "GBP": "£"}


def _money(amount: float, currency: str) -> str:
    code = currency.upper()
    symbol = _SYMBOLS.get(code)
    if not symbol:
        return f"{amount:,.2f} {code}"
    return f"{symbol}{amount:,.0f}" if code == "INR" else f"{symbol}{amount:,.2f}"


def rank_offers(
    offers: list[dict],
    groups: list[dict],
    query: str,
    max_price_eur: float | None = None,
    limit: int = 12,
) -> tuple[list[dict], list[dict]]:
    """Returns (ranked eligible offers with score + explanation, excluded offers with reasons)."""
    terms = _query_terms(query)
    group_info = {g["group_id"]: g for g in groups}
    eligible: list[dict] = []
    excluded: list[dict] = []

    for offer in offers:
        info = offer["normalized"]
        reason = None
        if offer["price"] <= 0:
            reason = "invalid price"
        elif info["total_eur"] is None:
            reason = f"currency {offer['currency']} can't be compared"
        elif _UNAVAILABLE.search(offer.get("availability", "")):
            reason = "out of stock"
        elif terms and _relevance(offer, terms) == 0:
            reason = "doesn't match your search terms"
        elif max_price_eur is not None and info["total_eur"] > max_price_eur:
            reason = f"over your €{max_price_eur:,.0f} budget"
        if reason:
            excluded.append({"id": offer["id"], "title": offer["title"], "retailer": offer["retailer"], "reason": reason})
        else:
            eligible.append(offer)

    if not eligible:
        return [], excluded

    global_min = min(o["normalized"]["total_eur"] for o in eligible)
    # Prices are only directly comparable for the same product *and* variant.
    reference: dict[tuple[str, str | None], float] = {}
    for o in eligible:
        key = (o["match"]["group_id"], o["normalized"]["variant"])
        reference[key] = min(reference.get(key, float("inf")), o["normalized"]["total_eur"])

    scored: list[dict] = []
    for offer in eligible:
        info, match = offer["normalized"], offer["match"]
        total_eur = info["total_eur"]
        peers = reference[(match["group_id"], info["variant"])]
        relevance = _relevance(offer, terms)
        trust = SOURCE_TRUST.get(offer.get("source", ""), DEFAULT_TRUST)
        parts = {
            # Cheap but off-topic offers must not win: price points scale with relevance squared.
            "price": WEIGHTS["price"] * (0.55 * (peers / total_eur) + 0.45 * (global_min / total_eur)) * relevance**2,
            "relevance": WEIGHTS["relevance"] * relevance,
            "availability": WEIGHTS["availability"] * (1.0 if info["shipping_known"] else 0.6),
            "trust": WEIGHTS["trust"] * trust,
            "match": WEIGHTS["match"] * match["confidence"],
            "freshness": WEIGHTS["freshness"] * _freshness(offer),
        }
        scored.append({**offer, "score": round(sum(parts.values()), 1), "score_breakdown": {k: round(v, 1) for k, v in parts.items()}})

    scored.sort(key=lambda o: (-o["score"], o["normalized"]["total_eur"], o["title"]))
    ranked = scored[:limit]

    for position, offer in enumerate(ranked, start=1):
        offer["rank"] = position
        offer["explanation"] = _explain(offer, eligible, group_info, reference, terms, position)
    return ranked, excluded


def _explain(offer: dict, eligible: list[dict], groups: dict, reference: dict, terms: list[str], position: int) -> list[str]:
    info, match = offer["normalized"], offer["match"]
    key = (match["group_id"], info["variant"])
    same = [o for o in eligible if (o["match"]["group_id"], o["normalized"]["variant"]) == key]
    group = groups.get(match["group_id"], {})
    notes: list[str] = []

    if len(same) > 1 and info["total_eur"] == reference[key]:
        notes.append(f"Lowest total price among {len(same)} offers for this exact product")
    elif len(same) > 1:
        cheapest = min(o["normalized"]["total_eur"] for o in same)
        notes.append(f"{_money(info['total_eur'] - cheapest, 'EUR')} above the cheapest offer for this product")
    elif info["total_eur"] == min(o["normalized"]["total_eur"] for o in eligible):
        notes.append("Lowest total price among all results")

    if group.get("offer_count", 1) > 1 and len(group.get("retailers", [])) > 1:
        notes.append(f"Same product listed by {len(group['retailers'])} retailers")
    if len(group.get("variants", [])) > 1:
        notes.append(f"Other variants exist ({', '.join(group['variants'])}); only like-for-like prices are compared")
    if terms:
        coverage = _relevance(offer, terms)
        notes.append("Matches all your search terms" if coverage == 1 else f"Matches {coverage:.0%} of your search terms")
    if info["shipping_known"]:
        notes.append("Delivery included in the total" if offer.get("shipping", 0) else "Free delivery")
    else:
        notes.append("Retailer doesn't show delivery cost, so the real total may be higher")
    if info["currency_converted"]:
        notes.append(f"Price converted from {offer['currency']} at an approximate rate (≈ {_money(info['total_eur'], 'EUR')})")
    if offer["match"]["confidence"] < 1:
        notes.append(f"Product match confidence {offer['match']['confidence']:.0%}")
    return notes


def summarize_top(ranked: list[dict]) -> str | None:
    if not ranked:
        return None
    top = ranked[0]
    reasons = "; ".join(top["explanation"][:2]).lower()
    title = top["title"] if len(top["title"]) <= 70 else top["title"][:67].rstrip() + "…"
    return f"{title} from {top['retailer']} ranks #1 (score {top['score']:g}): {reasons}."
