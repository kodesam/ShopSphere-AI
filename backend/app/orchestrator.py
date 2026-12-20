import asyncio
import time

from .connectors import Connector, SourceStatus

CONNECTOR_TIMEOUT_SECONDS = 15.0
BASE_CURRENCY = "EUR"  # the max-price filter is expressed in this currency


async def _run(connector: Connector, query: str, max_price: float | None, limit: int):
    started = time.monotonic()
    try:
        results = await asyncio.wait_for(
            connector.search(query, max_price, limit), timeout=CONNECTOR_TIMEOUT_SECONDS
        )
        status = SourceStatus(connector.name, True, len(results))
    except Exception as exc:  # one failing source must not break the others
        results = []
        status = SourceStatus(connector.name, False, error=f"{type(exc).__name__}: {exc}"[:200])
    status.elapsed_ms = int((time.monotonic() - started) * 1000)
    return results, status


async def search_all(
    connectors: list[Connector], query: str, max_price: float | None, limit: int = 10
) -> tuple[list[dict], list[SourceStatus]]:
    """Runs connectors in parallel. `limit` applies per source; results are grouped by currency
    (base currency first) and ranked by price within each group, since currencies aren't converted."""
    outcomes = await asyncio.gather(
        *(
            _run(
                c,
                query,
                max_price if getattr(c, "currency", BASE_CURRENCY) == BASE_CURRENCY else None,
                limit,
            )
            for c in connectors
        )
    )
    merged = [offer for results, _ in outcomes for offer in results]
    if max_price is not None:
        merged = [o for o in merged if o["currency"] != BASE_CURRENCY or o["total"] <= max_price]
    order: dict[str, int] = {BASE_CURRENCY: 0}
    for offer in merged:
        order.setdefault(offer["currency"], len(order))
    merged.sort(key=lambda o: (order[o["currency"]], o["total"], o["title"]))
    return merged, [status for _, status in outcomes]
