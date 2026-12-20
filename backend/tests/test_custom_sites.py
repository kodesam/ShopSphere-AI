import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.connectors import CustomSiteConnector, SafeFetcher, UnsafeURLError, build_custom_connectors
from app.connectors.safeweb import resolve_public
from app.main import app
from app.orchestrator import search_all

PAGE = """
<script type="application/ld+json">%s</script>
""" % json.dumps(
    {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Product",
                "name": "Acme Phone X",
                "description": "5G smartphone",
                "image": ["/img/x.jpg"],
                "url": "/p/x",
                "offers": {"@type": "Offer", "price": "499.00", "priceCurrency": "EUR"},
            },
            {
                "@type": "ItemList",
                "itemListElement": [
                    {"@type": "ListItem", "item": {"@type": "Product", "name": "Acme Case", "offers": {"price": 19, "priceCurrency": "EUR"}}}
                ],
            },
        ],
    }
)


async def public_resolver(host: str, port: int) -> list[str]:
    return ["93.184.216.34"]


def html(body: str) -> httpx.Response:
    return httpx.Response(200, text=body, headers={"content-type": "text/html"})


@pytest.fixture(autouse=True)
def clear_discovery_cache():
    CustomSiteConnector._discovered.clear()


def fetcher(routes: dict[str, httpx.Response] | None = None, robots: str = "User-agent: *\nAllow: /", default: httpx.Response | None = None):
    """Fake site. Unknown paths return `default` (a product page unless told otherwise)."""
    routes = routes or {}
    default = default if default is not None else html(PAGE)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=robots)
        key = request.url.path + (f"?{request.url.query.decode()}" if request.url.query else "")
        return routes.get(key, routes.get(request.url.path, default))

    return SafeFetcher(transport=httpx.MockTransport(handler), resolver=public_resolver)


def test_reads_json_ld_products_and_filters_locally():
    only_page = fetcher({"/phones": html(PAGE)}, default=httpx.Response(404))
    connector = CustomSiteConnector("https://shop.example/phones", "shop.example", only_page)
    results = asyncio.run(connector.search("phone", None, 10))
    assert [r["title"] for r in results] == ["Acme Phone X"]
    assert results[0]["url"] == "https://shop.example/p/x"
    assert results[0]["currency"] == "EUR"


def test_query_placeholder_skips_local_filter():
    connector = CustomSiteConnector("https://shop.example/search?q={query}", "shop.example", fetcher())
    results = asyncio.run(connector.search("anything", None, 10))
    assert {r["title"] for r in results} == {"Acme Phone X", "Acme Case"}


def test_page_without_product_data_reports_clear_error():
    plain = fetcher({"/x": html("<html>hi</html>")}, default=httpx.Response(404))
    connector = CustomSiteConnector("https://shop.example/x", "shop.example", plain)
    _, statuses = asyncio.run(search_all([connector], "phone", None))
    assert "find products" in statuses[0].error


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1/", "http://localhost/", "http://169.254.169.254/latest/meta-data", "http://10.0.0.5/", "http://[::1]/"],
)
def test_internal_addresses_are_blocked(url):
    real = SafeFetcher(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=PAGE)))
    with pytest.raises(UnsafeURLError):
        asyncio.run(real.get_text(url))


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/", "https://user:pw@example.com/", "https://example.com:8080/"])
def test_bad_schemes_credentials_and_ports_are_blocked(url):
    with pytest.raises(UnsafeURLError):
        asyncio.run(fetcher().get_text(url))


def test_redirect_to_internal_address_is_blocked():
    async def resolver(host, port):
        return await resolve_public(host, port) if host != "evil.example" else ["93.184.216.34"]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="")
        return httpx.Response(302, headers={"location": "http://127.0.0.1/admin"})

    guarded = SafeFetcher(transport=httpx.MockTransport(handler), resolver=resolver)
    with pytest.raises(UnsafeURLError):
        asyncio.run(guarded.get_text("https://evil.example/start"))


def test_robots_txt_is_respected():
    blocked = fetcher(robots="User-agent: *\nDisallow: /")
    with pytest.raises(PermissionError):
        asyncio.run(blocked.get_text("https://shop.example/phones"))


def test_at_most_five_unique_sites():
    urls = [f"https://s{i}.example/" for i in range(6)]
    with pytest.raises(ValueError):
        build_custom_connectors(urls, fetcher())
    assert len(build_custom_connectors(urls[:2] + urls[:2], fetcher())) == 2


def test_api_rejects_non_http_site_urls():
    client = TestClient(app)
    response = client.get("/api/search", params={"query": "phone", "site": "file:///etc/passwd"})
    assert response.status_code == 400


def test_gzip_encoded_pages_are_decoded_once():
    import gzip

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="")
        return httpx.Response(
            200,
            content=gzip.compress(PAGE.encode()),
            headers={"content-type": "text/html", "content-encoding": "gzip"},
        )

    gz = SafeFetcher(transport=httpx.MockTransport(handler), resolver=public_resolver)
    results = asyncio.run(CustomSiteConnector("https://shop.example/s?q={query}", "shop.example", gz).search("phone", None, 5))
    assert "Acme Phone X" in {r["title"] for r in results}


HOME_WITH_FORM = """
<html><body><form action="/find" method="get" role="search">
  <input type="hidden" name="cat" value="all"><input type="search" name="term">
</form></body></html>
"""


def test_website_only_finds_the_sites_search_form():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="")
        seen.append(request.url.path + "?" + request.url.query.decode())
        if request.url.path == "/find":
            return html(PAGE)
        return html(HOME_WITH_FORM)

    site = SafeFetcher(transport=httpx.MockTransport(handler), resolver=public_resolver)
    connector = CustomSiteConnector("https://shop.example", "shop.example", site)
    results = asyncio.run(connector.search("phone case", None, 10))

    assert {r["title"] for r in results} == {"Acme Phone X", "Acme Case"}  # site did the searching
    assert any(path.startswith("/find?") and "term=phone+case" in path and "cat=all" in path for path in seen)
    assert CustomSiteConnector._discovered["https://shop.example"].startswith("https://shop.example/find?")


def test_website_only_uses_schema_org_search_action():
    home = html(
        '<script type="application/ld+json">'
        + json.dumps({"@type": "WebSite", "potentialAction": {"@type": "SearchAction", "target": {"urlTemplate": "https://shop.example/lookup/{search_term_string}"}}})
        + "</script>"
    )
    site = fetcher({"/": home, "": home, "/lookup/phone": html(PAGE)}, default=httpx.Response(404))
    results = asyncio.run(CustomSiteConnector("https://shop.example/", "shop.example", site).search("phone", None, 10))
    assert len(results) == 2


def test_website_only_falls_back_to_common_search_paths():
    site = fetcher({"/": html("<html><body>No form here</body></html>"), "/search?q=phone": html(PAGE)}, default=httpx.Response(404))
    results = asyncio.run(CustomSiteConnector("https://shop.example", "shop.example", site).search("phone", None, 10))
    assert len(results) == 2


def test_discovery_ignores_post_forms_and_other_domains():
    from app.connectors.search_discovery import discover_search_url

    post = '<form method="post" action="/s"><input type="search" name="q"></form>'
    elsewhere = '<form action="https://other.example/s"><input type="search" name="q"></form>'
    plain = '<form action="/login"><input type="text" name="user"></form>'
    for page in (post, elsewhere, plain):
        assert discover_search_url(page, "https://shop.example/") is None


def test_http_errors_do_not_leak_the_pinned_ip():
    broken = fetcher(default=httpx.Response(500))
    with pytest.raises(httpx.HTTPError) as caught:
        asyncio.run(broken.get_text("https://shop.example/"))
    assert "93.184.216.34" not in str(caught.value) and "shop.example" in str(caught.value)
