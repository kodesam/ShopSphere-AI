import asyncio

import httpx

from app.connectors import SchemaOrgStoreConnector
from app.connectors.webstore import parse_products
from app.orchestrator import search_all

LISTING = """
<div itemscope itemtype="https://schema.org/Product">
  <img itemprop="image" src="/img/a.png">
  <h4 itemprop="offers" itemscope itemtype="https://schema.org/Offer">
    <span itemprop="price">$1,199.50</span><meta itemprop="priceCurrency" content="USD">
  </h4>
  <a href="/product/1" title="Lenovo ThinkPad X1" itemprop="name">Lenovo ThinkPad X1</a>
  <p itemprop="description">14", 16GB</p>
</div>
<div itemscope itemtype="https://schema.org/Product">
  <span itemprop="price">$299.00</span>
  <a href="/product/2" title="Acer Aspire" itemprop="name">Acer Aspire</a>
</div>
"""


def make_connector(robots: str = "User-agent: *\nDisallow: /blocked/"):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=robots)
        return httpx.Response(200, text=LISTING)

    return SchemaOrgStoreConnector(
        name="fake-store",
        retailer="Fake Store",
        base_url="https://shop.test/",
        listing_paths={"laptops": "laptops"},
        transport=httpx.MockTransport(handler),
    )


def test_parse_products_reads_microdata():
    products = parse_products(LISTING, "https://shop.test/laptops")
    assert [p["price"] for p in products] == [1199.5, 299.0]
    assert products[0]["url"] == "https://shop.test/product/1"
    assert products[0]["currency"] == "USD"


def test_connector_filters_by_query_and_price():
    connector = make_connector()
    results = asyncio.run(connector.search("lenovo", None, 10))
    assert [r["title"] for r in results] == ["Lenovo ThinkPad X1"]
    assert asyncio.run(connector.search("laptops", 500, 10))[0]["title"] == "Acer Aspire"


def test_connector_respects_robots_txt():
    connector = make_connector(robots="User-agent: *\nDisallow: /")
    results, statuses = asyncio.run(search_all([connector], "lenovo", None))
    assert results == []
    assert statuses[0].ok is False and "robots.txt" in statuses[0].error


def test_failing_source_does_not_break_others():
    class Boom:
        name = "boom"

        async def search(self, query, max_price, limit):
            raise RuntimeError("down")

    results, statuses = asyncio.run(search_all([Boom(), make_connector()], "lenovo", None))
    assert len(results) == 1
    assert [s.ok for s in statuses] == [False, True]


def test_connector_reads_multiple_pages_per_category():
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="")
        requested.append(str(request.url.query, "ascii"))
        return httpx.Response(200, text=LISTING)

    connector = SchemaOrgStoreConnector(
        name="fake-store",
        retailer="Fake Store",
        base_url="https://shop.test/",
        listing_paths={"laptops": "laptops"},
        pages={"laptops": 3},
        transport=httpx.MockTransport(handler),
    )
    asyncio.run(connector.search("lenovo", None, 10))
    assert sorted(requested) == ["", "page=2", "page=3"]
