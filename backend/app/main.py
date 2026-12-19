from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import Literal

from .catalog import search_catalog

app = FastAPI(
    title="ShopSphere AI API",
    version="0.1.0",
    description="Transparent, consent-aware shopping comparison demo.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class SearchResponse(BaseModel):
    query: str
    max_price: float | None
    count: int
    results: list[dict]
    agents: list[str]


class WatchlistItem(BaseModel):
    id: str
    title: str
    target_price: float = Field(gt=0)
    retailer: str | None = None


class InventoryItem(BaseModel):
    id: str
    title: str
    quantity: int = Field(default=1, ge=1)
    replenishment_days: int = Field(default=30, ge=1)


watchlist: dict[str, WatchlistItem] = {}
inventory: dict[str, InventoryItem] = {}


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "shopsphere-ai"}


@app.get("/api/search", response_model=SearchResponse)
def search(query: str = Query(min_length=2), max_price: float | None = Query(default=None, gt=0)):
    results = search_catalog(query, max_price)
    return SearchResponse(
        query=query,
        max_price=max_price,
        count=len(results),
        results=results,
        agents=["Shopping Orchestrator", "Retailer Connector", "Matching Agent", "Ranking Agent"],
    )


@app.post("/api/watchlist", status_code=201)
def add_watchlist(item: WatchlistItem):
    watchlist[item.id] = item
    return item


@app.get("/api/watchlist")
def list_watchlist():
    return {"items": list(watchlist.values())}


@app.delete("/api/watchlist/{item_id}", status_code=204)
def delete_watchlist(item_id: str):
    watchlist.pop(item_id, None)


@app.post("/api/inventory", status_code=201)
def add_inventory(item: InventoryItem):
    inventory[item.id] = item
    return item


@app.get("/api/inventory")
def list_inventory():
    return {"items": list(inventory.values())}


@app.delete("/api/inventory/{item_id}", status_code=204)
def delete_inventory(item_id: str):
    inventory.pop(item_id, None)


@app.post("/api/peer-consent")
def grant_peer_consent(origin: str):
    if not origin.startswith(("http://localhost:", "https://")):
        raise HTTPException(status_code=400, detail="Peer origin must use localhost or HTTPS")
    return {"approved": True, "origin": origin}


@app.get("/api/agent-manifest")
def agent_manifest():
    return {
        "name": "shopsphere-shopping-network",
        "version": "0.1.0",
        "description": "A transparent demo shopping agent network.",
        "entrypoint": "/api/search",
        "trust": {"requires_consent": True, "credentials": False},
        "agents": ["orchestrator", "retailer-connector", "matcher", "ranker"],
    }
