from dataclasses import dataclass
from urllib.parse import urlencode


@dataclass(frozen=True)
class DeepLinkAgent:
    """Builds a retailer's own search page URL for a query.

    No requests are made to the retailer, so nothing is scraped; the user finishes the
    search on the retailer's site.
    """

    id: str
    retailer: str
    country: str
    search_url: str
    query_param: str
    currency: str

    def link(self, query: str) -> dict:
        return {
            "id": self.id,
            "retailer": self.retailer,
            "country": self.country,
            "currency": self.currency,
            "url": f"{self.search_url}?{urlencode({self.query_param: query.strip()})}",
            "label": f"Search “{query.strip()}” on {self.retailer}",
        }


DEEP_LINK_AGENTS: tuple[DeepLinkAgent, ...] = (
    DeepLinkAgent("amazon-in", "Amazon.in", "IN", "https://www.amazon.in/s", "k", "INR"),
    DeepLinkAgent("flipkart", "Flipkart", "IN", "https://www.flipkart.com/search", "q", "INR"),
)


def build_deep_links(query: str) -> list[dict]:
    return [agent.link(query) for agent in DEEP_LINK_AGENTS]
