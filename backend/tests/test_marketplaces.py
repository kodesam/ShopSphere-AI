import asyncio
import json

import httpx

from app.connectors.fetch import BlockedError, PoliteFetcher
from app.connectors.marketplaces import MarketplaceConnector, parse_flipkart
from app.orchestrator import search_all

FLIPKART_HTML = """
<script type="application/ld+json">__LD__</script>
<div><a href="/lenovo-ideapad/p/itm111?pid=PID1&amp;lid=x"><img alt="Lenovo IdeaPad..." src="https://img/1.jpg">
  <div>4.2</div><div>₹55,990</div><div>₹1,12,351</div><div>50% off</div></a></div>
<div><a href="/lenovo-ideapad/p/itm111?pid=PID1">Title only</a></div>
<div><a href="/other/p/itm222?pid=PID2"><div>No price here</div></a></div>
""".replace("__LD__", json.dumps(
    [{"@type": "ItemList", "itemListElement": [
        {"name": "Lenovo IdeaPad Slim 3 Full Name", "url": "https://www.flipkart.com/lenovo-ideapad/p/itm111?pid=PID1"}]}]
))

def fetcher(status=200, body="", robots="User-agent: *\nAllow: /"):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=robots)
        return httpx.Response(status, text=body)

    return PoliteFetcher(transport=httpx.MockTransport(handler))


def test_parse_flipkart_dedupes_and_uses_full_title():
    items = parse_flipkart(FLIPKART_HTML, "https://www.flipkart.com/search?q=lenovo")
    assert len(items) == 1
    assert items[0]["title"] == "Lenovo IdeaPad Slim 3 Full Name"
    assert items[0]["price"] == 55990.0
    assert items[0]["url"] == "https://www.flipkart.com/lenovo-ideapad/p/itm111?pid=PID1"


def test_blocked_marketplace_is_reported_not_evaded():
    connector = MarketplaceConnector(
        "flipkart", "Flipkart", "https://www.flipkart.com/search", "q", parse_flipkart, fetcher=fetcher(status=503)
    )
    results, statuses = asyncio.run(search_all([connector], "lenovo", None))
    assert results == []
    assert "blocked automated access" in statuses[0].error


def test_fetcher_raises_blocked_error():
    try:
        asyncio.run(fetcher(status=503).get_text("https://www.flipkart.com/search?q=x"))
    except BlockedError:
        return
    raise AssertionError("expected BlockedError")


def test_results_group_by_currency_and_skip_euro_max_price():
    connector = MarketplaceConnector(
        "flipkart", "Flipkart", "https://www.flipkart.com/search", "q", parse_flipkart,
        fetcher=fetcher(body=FLIPKART_HTML),
    )

    class Euro:
        name = "euro"

        async def search(self, query, max_price, limit):
            return [{"title": "Euro item", "total": 90.0, "currency": "EUR"}]

    results, _ = asyncio.run(search_all([connector, Euro()], "lenovo", 100))
    assert [r["currency"] for r in results] == ["EUR", "INR"]
    assert results[1]["total"] == 55990.0
