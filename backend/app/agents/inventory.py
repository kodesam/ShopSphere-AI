"""Inventory Agent: maintains recurring items, but only acts on items the user has approved."""

from datetime import datetime, timedelta, timezone

from ..store import Store


def _parse(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


class InventoryAgent:
    def __init__(self, store: Store):
        self.store = store

    @staticmethod
    def due_at(item: dict) -> datetime:
        return _parse(item["replenished_at"]) + timedelta(days=item["replenishment_days"])

    def is_due(self, item: dict) -> bool:
        return datetime.now(timezone.utc) >= self.due_at(item)

    def snapshot(self, item: dict) -> dict:
        due = self.due_at(item)
        days_left = (due - datetime.now(timezone.utc)).total_seconds() / 86400
        return {
            **item,
            "replenish_due_at": due.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "days_until_due": round(days_left, 1),
            "needs_replenishment": days_left <= 0,
        }

    def list(self) -> list[dict]:
        return [self.snapshot(item) for item in self.store.list_inventory()]

    def approve(self, item_id: str, approved: bool) -> dict | None:
        item = self.store.set_inventory_approval(item_id, approved)
        return self.snapshot(item) if item else None

    def mark_replenished(self, item_id: str) -> dict | None:
        item = self.store.mark_replenished(item_id)
        return self.snapshot(item) if item else None
