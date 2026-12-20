"""Search pipeline shared by the API and the price monitor: retrieve → match → rank."""

from dataclasses import dataclass, field

from ..connectors import Connector, SourceStatus
from ..orchestrator import search_all
from .matching import describe_groups, group_offers
from .ranking import rank_offers, summarize_top


@dataclass
class SearchOutcome:
    results: list[dict]
    excluded: list[dict]
    matches: list[dict]
    statuses: list[SourceStatus]
    summary: str | None
    raw_count: int = 0
    notes: list[str] = field(default_factory=list)


def drop_duplicate_listings(offers: list[dict]) -> tuple[list[dict], int]:
    """Same retailer + same title + same total is the same listing shown twice (e.g. several seller ids)."""
    seen: set[tuple[str, str, float]] = set()
    unique: list[dict] = []
    for offer in offers:
        key = (offer["retailer"].lower(), offer["title"].strip().lower(), float(offer["total"]))
        if key not in seen:
            seen.add(key)
            unique.append(offer)
    return unique, len(offers) - len(unique)


async def search_and_rank(
    connectors: list[Connector],
    query: str,
    max_price_eur: float | None = None,
    limit: int = 12,
    per_source: int = 10,
) -> SearchOutcome:
    # Budget filtering happens in the Ranking Agent (on EUR-equivalent totals), not per connector.
    offers, statuses = await search_all(connectors, query, None, per_source)
    offers, duplicates = drop_duplicate_listings(offers)
    enriched, groups = group_offers(offers)
    described = describe_groups(groups)
    ranked, excluded = rank_offers(enriched, described, query, max_price_eur, limit)
    return SearchOutcome(
        results=ranked,
        excluded=excluded,
        matches=described,
        statuses=statuses,
        summary=summarize_top(ranked),
        raw_count=len(offers) + duplicates,
        notes=[f"Removed {duplicates} duplicate listing(s)"] if duplicates else [],
    )
