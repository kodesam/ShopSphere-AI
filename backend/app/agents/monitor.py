"""Price Monitor: durable checks that run on the server, independent of any browser session.

Due times live in SQLite (`next_check_at`), so after a restart the monitor simply picks up whatever
became due while it was down. Each item is re-checked at most once per interval to stay polite to retailers.
"""

import asyncio
import os
import re
from typing import Callable

from ..connectors import Connector
from ..store import Store, in_minutes, now_iso
from . import fx
from .inventory import InventoryAgent
from .matching import same_product
from .notifications import NotificationAgent
from .pipeline import search_and_rank


def build_query(title: str, words: int = 6) -> str:
    """'Samsung Galaxy M35 5G (Moonlight Blue, 6GB)' -> 'Samsung Galaxy M35 5G'."""
    cleaned = re.sub(r"[(\[{].*?[)\]}]", " ", title)
    cleaned = re.sub(r"[^\w\s.\-]", " ", cleaned)
    return " ".join(cleaned.split()[:words])


def _fmt(amount: float, currency: str) -> str:
    symbol = {"EUR": "€", "USD": "$", "INR": "₹", "GBP": "£"}.get(currency.upper())
    if not symbol:
        return f"{amount:,.2f} {currency}"
    return f"{symbol}{amount:,.0f}" if currency.upper() == "INR" else f"{symbol}{amount:,.2f}"


class PriceMonitor:
    def __init__(
        self,
        store: Store,
        connectors: Callable[[], list[Connector]],
        notifier: NotificationAgent,
        inventory: InventoryAgent,
        watch_interval_minutes: float | None = None,
        inventory_interval_minutes: float | None = None,
        tick_seconds: float | None = None,
    ):
        self.store = store
        self._connectors = connectors
        self.notifier = notifier
        self.inventory = inventory
        self.watch_interval = watch_interval_minutes or float(os.environ.get("WATCH_CHECK_INTERVAL_MINUTES", 60))
        self.inventory_interval = inventory_interval_minutes or float(os.environ.get("INVENTORY_CHECK_INTERVAL_MINUTES", 360))
        self.tick_seconds = tick_seconds or float(os.environ.get("PRICE_MONITOR_TICK_SECONDS", 60))
        self.running = False
        self.next_tick_at: str | None = None
        self._lock = asyncio.Lock()

    # ---- single-item checks --------------------------------------------------
    async def check_watch_item(self, item: dict) -> dict:
        query = build_query(item.get("query") or item["title"])
        outcome = await search_and_rank(self._connectors(), query, limit=25)
        next_at = in_minutes(self.watch_interval)

        if outcome.statuses and not any(s.ok for s in outcome.statuses):
            status, best = "source_error", None
        else:
            candidates = [
                o for o in outcome.results
                if same_product(item["title"], o, item.get("match_brand"), item.get("match_model"))
            ]
            best = min(candidates, key=lambda o: o["normalized"]["total_eur"], default=None)
            status = "checked" if best else "no_match"

        price = currency = None
        notified = False
        if best:
            currency = item["currency"]
            price = fx.convert(best["total"], best["currency"], currency)
            self.store.add_price_check(
                "watch", item["id"], status=status, price=price, currency=currency,
                price_eur=best["normalized"]["total_eur"], retailer=best["retailer"], url=best["url"],
            )
            if price is not None and price <= item["target_price"]:
                status = "below_target"
                note = await self.notifier.notify(
                    kind="price_drop", item_id=item["id"], title=f"Price alert: {item['title'][:70]}",
                    message=f"Now {_fmt(price, currency)} at {best['retailer']} (your target: {_fmt(item['target_price'], currency)}).",
                    price=price, currency=currency, url=best["url"],
                )
                notified = note is not None
        else:
            self.store.add_price_check("watch", item["id"], status=status)

        self.store.record_watch_check(
            item["id"], status=status, next_check_at=next_at, price=price, currency=currency,
            retailer=best["retailer"] if best else None, url=best["url"] if best else None,
        )
        return {"id": item["id"], "kind": "watch", "status": status, "price": price, "currency": currency, "notified": notified}

    async def check_inventory_item(self, item: dict) -> dict:
        outcome = await search_and_rank(self._connectors(), build_query(item["title"]), limit=10)
        next_at = in_minutes(self.inventory_interval)
        best = outcome.results[0] if outcome.results else None
        suggestion = None
        notified = False
        if best:
            suggestion = {
                "title": best["title"], "retailer": best["retailer"], "price": best["total"], "currency": best["currency"],
                "url": best["url"], "score": best["score"], "why": best["explanation"][:2], "checked_at": now_iso(),
            }
            self.store.add_price_check(
                "inventory", item["id"], status="checked", price=best["total"], currency=best["currency"],
                price_eur=best["normalized"]["total_eur"], retailer=best["retailer"], url=best["url"],
            )
            if self.inventory.is_due(item):
                note = await self.notifier.notify(
                    kind="restock", item_id=f"{item['id']}@{item['replenished_at']}", title=f"Time to restock: {item['title'][:60]}",
                    message=f"Best offer now: {_fmt(best['total'], best['currency'])} at {best['retailer']}.",
                    price=best["total"], currency=best["currency"], url=best["url"],
                )
                notified = note is not None
        self.store.record_inventory_check(item["id"], next_check_at=next_at, suggestion=suggestion)
        return {"id": item["id"], "kind": "inventory", "status": "checked" if best else "no_match", "notified": notified}

    # ---- cycles --------------------------------------------------------------
    async def _safe(self, check, item: dict, kind: str) -> dict:
        try:
            return await check(item)
        except Exception as exc:  # never let one item stop the cycle
            retry = in_minutes(min(self.watch_interval, 30))
            if kind == "watch":
                self.store.record_watch_check(item["id"], status="error", next_check_at=retry)
            else:
                self.store.record_inventory_check(item["id"], next_check_at=retry, suggestion=item.get("suggestion"))
            return {"id": item["id"], "kind": kind, "status": "error", "error": f"{type(exc).__name__}: {exc}"[:160]}

    async def run_cycle(self, force: bool = False) -> dict:
        async with self._lock:
            now = now_iso()
            watch = self.store.list_watch() if force else self.store.due_watch(now)
            inventory = [i for i in self.store.list_inventory() if i["approved"]] if force else self.store.due_inventory(now)
            results = [await self._safe(self.check_watch_item, item, "watch") for item in watch]
            results += [await self._safe(self.check_inventory_item, item, "inventory") for item in inventory]
            summary = {
                "ran_at": now,
                "checked": len(results),
                "alerts": sum(1 for r in results if r.get("notified")),
                "errors": sum(1 for r in results if r["status"] in ("error", "source_error")),
            }
            self.store.set_meta("monitor_last_run_at", now)
            self.store.set_meta("monitor_last_summary", repr(summary))
            return {**summary, "results": results}

    async def check_one(self, kind: str, item_id: str) -> dict | None:
        async with self._lock:
            if kind == "watch":
                item = self.store.get_watch(item_id)
                return await self._safe(self.check_watch_item, item, "watch") if item else None
            item = self.store.get_inventory(item_id)
            return await self._safe(self.check_inventory_item, item, "inventory") if item else None

    async def run_forever(self) -> None:
        self.running = True
        try:
            while True:
                try:
                    await self.run_cycle()
                except Exception:  # keep the worker alive
                    pass
                self.next_tick_at = in_minutes(self.tick_seconds / 60)
                await asyncio.sleep(self.tick_seconds)
        finally:
            self.running = False

    def status(self) -> dict:
        return {
            "running": self.running,
            "watch_interval_minutes": self.watch_interval,
            "inventory_interval_minutes": self.inventory_interval,
            "last_run_at": self.store.get_meta("monitor_last_run_at"),
            "next_tick_at": self.next_tick_at,
            "watching": len(self.store.list_watch()),
            "approved_inventory": sum(1 for i in self.store.list_inventory() if i["approved"]),
        }
