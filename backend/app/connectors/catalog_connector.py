from ..catalog import search_catalog


class CatalogConnector:
    name = "demo-catalog"

    async def search(self, query: str, max_price: float | None, limit: int) -> list[dict]:
        return search_catalog(query, max_price, limit)
