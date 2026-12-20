from dataclasses import dataclass
from typing import Protocol


@dataclass
class SourceStatus:
    source: str
    ok: bool
    count: int = 0
    error: str | None = None
    elapsed_ms: int = 0


class Connector(Protocol):
    name: str

    async def search(self, query: str, max_price: float | None, limit: int) -> list[dict]: ...
