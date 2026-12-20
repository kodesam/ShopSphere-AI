import asyncio
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

from .agents import fx
from .agents.inventory import InventoryAgent
from .agents.monitor import PriceMonitor
from .agents.notifications import NotificationAgent
from .agents.pipeline import search_and_rank
from .connectors import (
    CatalogConnector,
    SafeFetcher,
    UnsafeURLError,
    build_custom_connectors,
    default_live_connectors,
    marketplace_connectors,
)
from .connectors.deeplink import build_deep_links
from .store import Store

# ---- wiring ------------------------------------------------------------------
store = Store()
catalog_connector = CatalogConnector()
live_connectors = [*default_live_connectors(), *marketplace_connectors()]
custom_site_fetcher = SafeFetcher()

notifier = NotificationAgent(store)
inventory_agent = InventoryAgent(store)
monitor = PriceMonitor(
    store,
    connectors=lambda: [catalog_connector, *live_connectors],
    notifier=notifier,
    inventory=inventory_agent,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    worker = None
    if os.environ.get("PRICE_MONITOR_ENABLED", "1") != "0":
        worker = asyncio.create_task(monitor.run_forever())
    try:
        yield
    finally:
        if worker:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)


app = FastAPI(
    title="ShopSphere AI API",
    version="0.2.0",
    description="Transparent, consent-aware shopping comparison with matching, ranking, inventory, monitoring and alert agents.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---- models ------------------------------------------------------------------
class SearchResponse(BaseModel):
    query: str
    max_price: float | None
    count: int
    results: list[dict]
    agents: list[str]
    sources: list[dict] = []
    deep_links: list[dict] = []
    excluded: list[dict] = []
    matches: list[dict] = []
    summary: str | None = None
    fx: dict = {}


class WatchlistItem(BaseModel):
    id: str
    title: str
    target_price: float = Field(gt=0)
    retailer: str | None = None
    currency: str = Field(default="EUR", pattern=r"^[A-Za-z]{3}$")
    query: str | None = None
    brand: str | None = None
    model: str | None = None

    @field_validator("query", "brand", "model")
    @classmethod
    def trim_long_text(cls, value: str | None, info) -> str | None:
        # Marketplace titles can be very long; keep what the monitor needs instead of rejecting the item.
        limit = 200 if info.field_name == "query" else 80
        return value.strip()[:limit] if value else None

    @field_validator("currency")
    @classmethod
    def upper_currency(cls, value: str) -> str:
        return value.upper()


class InventoryItem(BaseModel):
    id: str
    title: str
    quantity: int = Field(default=1, ge=1)
    replenishment_days: int = Field(default=30, ge=1)


class Approval(BaseModel):
    approved: bool


def normalize_product_url(url: str) -> str:
    """Drops query string and fragment so tracking parameters don't split one product into many."""
    parts = urlparse(url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("url must be an http(s) address")
    return f"{parts.scheme}://{parts.netloc}{parts.path}"


class PriceObservation(BaseModel):
    url: str = Field(max_length=2000)
    title: str = Field(min_length=2, max_length=300)
    price: float = Field(gt=0, lt=1_000_000_000)
    currency: str = Field(pattern=r"^[A-Za-z]{3}$")
    retailer: str | None = Field(default=None, max_length=100)

    @field_validator("url")
    @classmethod
    def clean_url(cls, value: str) -> str:
        return normalize_product_url(value)

    @field_validator("currency")
    @classmethod
    def upper_currency(cls, value: str) -> str:
        return value.upper()


class PeerConsent(BaseModel):
    origin: str


MAX_PRICE_OBSERVATIONS = 5000
price_observations: list[dict] = []


# ---- basics ------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def root():
    return {
        "service": "shopsphere-ai",
        "message": "This is the API. Open the app on port 5173.",
        "docs": "/docs",
        "health": "/api/health",
        "search": "/api/search?query=samsung",
    }


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "shopsphere-ai"}


# ---- search (orchestrator → matching → ranking) --------------------------------
@app.get("/api/search", response_model=SearchResponse)
async def search(
    query: str = Query(min_length=2),
    max_price: float | None = Query(default=None, gt=0, description="Maximum total in EUR (other currencies are converted)"),
    live: bool = Query(default=False, description="Also search live retailer websites by reading public pages"),
    sources: str | None = Query(default=None, description="Comma-separated live source ids, e.g. flipkart,webscraper-test-store"),
    site: list[str] = Query(default=[], description="Website URLs to search. Max 5."),
):
    wanted = {name.strip() for name in sources.split(",")} if sources else None
    chosen = [c for c in live_connectors if wanted is None or c.name in wanted]
    try:
        custom = build_custom_connectors(site, custom_site_fetcher)
    except (ValueError, UnsafeURLError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    connectors = [catalog_connector, *(chosen if live else []), *custom]

    outcome = await search_and_rank(connectors, query, max_price)
    return SearchResponse(
        query=query,
        max_price=max_price,
        count=len(outcome.results),
        results=outcome.results,
        agents=["Shopping Orchestrator", "Retailer Connector", "Product Matching Agent", "Ranking Agent"],
        sources=[vars(status) for status in outcome.statuses],
        deep_links=build_deep_links(query),
        excluded=outcome.excluded,
        matches=outcome.matches,
        summary=outcome.summary,
        fx={"base": fx.BASE_CURRENCY, "approximate": True, "rates": fx.rates()},
    )


# ---- browser-extension price observations ------------------------------------
@app.post("/api/price-observations", status_code=201)
def record_price(observation: PriceObservation):
    """Stores a price a user chose to share (e.g. from the browser extension)."""
    for existing in reversed(price_observations):
        if existing["url"] == observation.url:
            if existing["price"] == observation.price:
                return existing  # unchanged since the last observation
            break
    record = {**observation.model_dump(), "observed_at": datetime.now(timezone.utc).isoformat()}
    price_observations.append(record)
    del price_observations[:-MAX_PRICE_OBSERVATIONS]
    return record


@app.get("/api/price-observations")
def price_history(url: str = Query(min_length=8, max_length=2000)):
    try:
        key = normalize_product_url(url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    items = [o for o in price_observations if o["url"] == key]
    prices = [o["price"] for o in items]
    return {
        "url": key,
        "count": len(items),
        "min": min(prices) if prices else None,
        "max": max(prices) if prices else None,
        "latest": items[-1] if items else None,
        "items": items[-50:],
    }


# ---- watchlist (monitored by the Price Monitor) -------------------------------
def _watch_view(item: dict) -> dict:
    history = [
        {"price": c["price"], "currency": c["currency"], "checked_at": c["checked_at"]}
        for c in store.price_checks("watch", item["id"], 20)
        if c["price"] is not None
    ]
    return {**item, "history": history}


@app.post("/api/watchlist", status_code=201)
def add_watchlist(item: WatchlistItem):
    return _watch_view(store.upsert_watch(item.model_dump()))


@app.get("/api/watchlist")
def list_watchlist():
    return {"items": [_watch_view(item) for item in store.list_watch()]}


@app.delete("/api/watchlist/{item_id}", status_code=204)
def delete_watchlist(item_id: str):
    store.delete_watch(item_id)


@app.post("/api/watchlist/{item_id}/check")
async def check_watchlist_item(item_id: str):
    result = await monitor.check_one("watch", item_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Watchlist item not found")
    return {"result": result, "item": _watch_view(store.get_watch(item_id))}


# ---- inventory (Inventory Agent, user-approved only) ---------------------------
@app.post("/api/inventory", status_code=201)
def add_inventory(item: InventoryItem):
    store.upsert_inventory(item.model_dump())
    return inventory_agent.snapshot(store.get_inventory(item.id))


@app.get("/api/inventory")
def list_inventory():
    return {"items": inventory_agent.list()}


@app.delete("/api/inventory/{item_id}", status_code=204)
def delete_inventory(item_id: str):
    store.delete_inventory(item_id)


@app.post("/api/inventory/{item_id}/approval")
def approve_inventory(item_id: str, approval: Approval):
    item = inventory_agent.approve(item_id, approval.approved)
    if item is None:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    return item


@app.post("/api/inventory/{item_id}/replenished")
def replenished_inventory(item_id: str):
    item = inventory_agent.mark_replenished(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    return item


@app.post("/api/inventory/{item_id}/check")
async def check_inventory_item(item_id: str):
    item = store.get_inventory(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    if not item["approved"]:
        raise HTTPException(status_code=409, detail="Approve this item before the agent checks prices for it")
    result = await monitor.check_one("inventory", item_id)
    return {"result": result, "item": inventory_agent.snapshot(store.get_inventory(item_id))}


# ---- notifications -------------------------------------------------------------
@app.get("/api/notifications")
def list_notifications():
    return {"items": store.list_notifications(), "unread": store.unread_count()}


@app.post("/api/notifications/read-all")
def read_all_notifications():
    store.mark_read()
    return {"unread": 0}


@app.post("/api/notifications/{note_id}/read")
def read_notification(note_id: int):
    if store.get_notification(note_id) is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    store.mark_read(note_id)
    return {"unread": store.unread_count()}


# ---- monitor / agents ------------------------------------------------------------
@app.get("/api/monitor/status")
def monitor_status():
    return monitor.status()


@app.post("/api/monitor/run")
async def run_monitor():
    """Checks every watched item and every approved inventory item right now."""
    return await monitor.run_cycle(force=True)


@app.get("/api/agents")
def agent_status():
    status = monitor.status()
    inventory_items = inventory_agent.list()
    approved = [i for i in inventory_items if i["approved"]]
    due = [i for i in approved if i["needs_replenishment"]]
    return {
        "agents": [
            {"id": "orchestrator", "name": "Shopping Orchestrator", "state": "active", "detail": "Runs every retailer connector in parallel"},
            {"id": "connectors", "name": "Retailer Connectors", "state": "active", "detail": f"{1 + len(live_connectors)} sources + your websites"},
            {"id": "matching", "name": "Product Matching", "state": "active", "detail": "Brand · model · size · variant · currency"},
            {"id": "ranking", "name": "Transparent Ranking", "state": "active", "detail": "Scored and explained"},
            {"id": "inventory", "name": "Inventory", "state": "active" if approved else "idle",
             "detail": f"{len(approved)} approved · {len(due)} due" if inventory_items else "No recurring items yet"},
            {"id": "monitor", "name": "Price Monitor", "state": "active" if status["running"] else "paused",
             "detail": f"Watching {status['watching']} · every {status['watch_interval_minutes']:g} min"},
            {"id": "notifications", "name": "Notifications", "state": "active",
             "detail": f"{store.unread_count()} unread" + (" · webhook on" if notifier.webhook_url else "")},
        ]
    }


# ---- peer network ----------------------------------------------------------------
@app.post("/api/peer-consent")
def grant_peer_consent(consent: PeerConsent):
    origin = consent.origin
    if not origin.startswith(("http://localhost:", "https://")):
        raise HTTPException(status_code=400, detail="Peer origin must use localhost or HTTPS")
    return {"approved": True, "origin": origin}


@app.get("/api/agent-manifest")
def agent_manifest():
    return {
        "name": "shopsphere-shopping-network",
        "version": "0.2.0",
        "description": "A transparent demo shopping agent network.",
        "entrypoint": "/api/search",
        "trust": {"requires_consent": True, "credentials": False},
        "agents": ["orchestrator", "retailer-connector", "matcher", "ranker", "inventory", "price-monitor", "notifier"],
    }
