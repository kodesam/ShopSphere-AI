import json
import re
from urllib.parse import urlencode, urljoin, urlparse

from bs4 import BeautifulSoup

PLACEHOLDER = "{query}"
_SENTINEL = "__SHOPSPHERE_QUERY__"
_SEARCH_FIELD_NAMES = {"q", "query", "s", "search", "keyword", "keywords", "k", "text", "term", "st", "searchterm", "search_query"}

# Tried only when the page itself doesn't reveal how it searches.
COMMON_SEARCH_PATHS = (
    "/search?q={query}",
    "/search?query={query}",
    "/catalogsearch/result/?q={query}",
    "/?s={query}",
    "/search/?q={query}",
    "/products?q={query}",
)


def _same_site(base_url: str, candidate: str) -> bool:
    return urlparse(candidate).netloc.lower() == urlparse(base_url).netloc.lower()


def _from_search_action(soup: BeautifulSoup, base_url: str) -> str | None:
    """schema.org WebSite / SearchAction, e.g. target 'https://shop.example/search?q={search_term_string}'."""
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or script.get_text() or "")
        except ValueError:
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                actions = node.get("potentialAction")
                for action in actions if isinstance(actions, list) else [actions]:
                    if isinstance(action, dict) and "SearchAction" in str(action.get("@type", "")):
                        target = action.get("target")
                        if isinstance(target, dict):
                            target = target.get("urlTemplate")
                        if isinstance(target, str) and "{" in target:
                            url = urljoin(base_url, re.sub(r"\{[^}]+\}", PLACEHOLDER, target, count=1))
                            if _same_site(base_url, url):
                                return url
                stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
    return None


def _form_score(form, field) -> int:
    score = 0
    if form.get("role") == "search":
        score += 4
    if (field.get("type") or "").lower() == "search":
        score += 3
    if (field.get("name") or "").lower() in _SEARCH_FIELD_NAMES:
        score += 2
    if re.search(r"search", " ".join([form.get("id", ""), " ".join(form.get("class", []))]), re.I):
        score += 1
    return score


def _from_search_form(soup: BeautifulSoup, base_url: str) -> str | None:
    """A GET form with a search-like text field, e.g. <form action='/search'><input name='q'>."""
    best: tuple[int, str] | None = None
    for form in soup.find_all("form"):
        if (form.get("method") or "get").lower() != "get":
            continue
        fields = [
            f
            for f in form.find_all("input")
            if (f.get("type") or "text").lower() in ("search", "text") and f.get("name")
        ]
        if not fields:
            continue
        field = max(fields, key=lambda f: _form_score(form, f))
        score = _form_score(form, field)
        if score == 0:
            continue
        action = urljoin(base_url, form.get("action") or base_url)
        if not _same_site(base_url, action):
            continue
        fixed = {
            h["name"]: h.get("value", "")
            for h in form.find_all("input", type="hidden")
            if h.get("name") and h["name"] != field["name"]
        }
        query = urlencode({**fixed, field["name"]: _SENTINEL})
        parts = urlparse(action)
        url = f"{parts.scheme}://{parts.netloc}{parts.path}?{query}".replace(_SENTINEL, PLACEHOLDER)
        if best is None or score > best[0]:
            best = (score, url)
    return best[1] if best else None


def discover_search_url(html: str, base_url: str) -> str | None:
    """Works out a search URL template (containing {query}) from a site's own page, or None."""
    soup = BeautifulSoup(html, "html.parser")
    return _from_search_action(soup, base_url) or _from_search_form(soup, base_url)


def guess_search_urls(base_url: str) -> list[str]:
    parts = urlparse(base_url)
    origin = f"{parts.scheme}://{parts.netloc}"
    return [origin + path for path in COMMON_SEARCH_PATHS]
