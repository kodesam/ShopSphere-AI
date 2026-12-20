"""Notification Agent: delivers threshold-based alerts (in-app + optional webhook) with deduplication."""

import os
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

from ..store import Store


def _age_hours(created_at: str) -> float:
    created = datetime.strptime(created_at, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - created).total_seconds() / 3600


class NotificationAgent:
    """Dedup policy: for the same item + offer, only alert again if the price fell by at least
    `min_drop_pct` since the last alert, or `cooldown_hours` have passed (a gentle reminder)."""

    def __init__(
        self,
        store: Store,
        webhook_url: str | None = None,
        cooldown_hours: float = 24.0,
        min_drop_pct: float = 1.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.store = store
        self.cooldown_hours = cooldown_hours
        self.min_drop_pct = min_drop_pct
        self._transport = transport
        url = webhook_url if webhook_url is not None else os.environ.get("NOTIFY_WEBHOOK_URL", "")
        parts = urlparse(url)
        self.webhook_url = url if parts.scheme in ("http", "https") and parts.netloc else None

    @staticmethod
    def dedupe_key(kind: str, item_id: str, url: str | None) -> str:
        return f"{kind}:{item_id}:{(url or '').split('?')[0]}"

    def should_send(self, key: str, price: float | None) -> tuple[bool, str]:
        last = self.store.latest_notification(key)
        if last is None:
            return True, "first alert"
        if price is not None and last["price"] is not None and price <= last["price"] * (1 - self.min_drop_pct / 100):
            return True, "price dropped further"
        if _age_hours(last["created_at"]) >= self.cooldown_hours:
            return True, "reminder after cooldown"
        return False, "duplicate within cooldown"

    async def notify(
        self, *, kind: str, item_id: str, title: str, message: str, price: float | None, currency: str | None, url: str | None
    ) -> dict | None:
        key = self.dedupe_key(kind, item_id, url)
        send, _reason = self.should_send(key, price)
        if not send:
            return None
        channels = {"in_app": "delivered"}
        channels["webhook"] = await self._webhook({"kind": kind, "title": title, "message": message, "price": price, "currency": currency, "url": url})
        return self.store.add_notification(
            {"dedupe_key": key, "kind": kind, "item_id": item_id, "title": title, "message": message,
             "price": price, "currency": currency, "url": url, "channels": channels}
        )

    async def _webhook(self, payload: dict) -> str:
        if not self.webhook_url:
            return "not configured"
        try:
            async with httpx.AsyncClient(timeout=5.0, transport=self._transport, follow_redirects=False) as client:
                response = await client.post(self.webhook_url, json=payload)
            return "delivered" if response.status_code < 300 else f"failed: HTTP {response.status_code}"
        except httpx.HTTPError as exc:
            return f"failed: {type(exc).__name__}"
