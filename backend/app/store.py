"""Durable storage (SQLite) so watchlists, approvals, checks and alerts survive restarts."""

import json
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "shopsphere.db"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(moment: datetime) -> str:
    # Fixed-width format so string comparison in SQL orders correctly.
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def now_iso() -> str:
    return iso(utcnow())


def in_minutes(minutes: float) -> str:
    return iso(utcnow() + timedelta(minutes=minutes))


SCHEMA = """
CREATE TABLE IF NOT EXISTS watchlist (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, target_price REAL NOT NULL, retailer TEXT,
  currency TEXT NOT NULL DEFAULT 'EUR', query TEXT, match_brand TEXT, match_model TEXT, created_at TEXT NOT NULL,
  next_check_at TEXT NOT NULL, last_checked_at TEXT, last_status TEXT,
  last_price REAL, last_currency TEXT, last_retailer TEXT, last_url TEXT
);
CREATE TABLE IF NOT EXISTS inventory (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, quantity INTEGER NOT NULL, replenishment_days INTEGER NOT NULL,
  approved INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, replenished_at TEXT NOT NULL,
  next_check_at TEXT NOT NULL, last_checked_at TEXT, suggestion TEXT
);
CREATE TABLE IF NOT EXISTS price_checks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, item_id TEXT NOT NULL, price REAL, currency TEXT,
  price_eur REAL, retailer TEXT, url TEXT, status TEXT NOT NULL, checked_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_checks_item ON price_checks(kind, item_id, checked_at);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT, dedupe_key TEXT NOT NULL, kind TEXT NOT NULL, item_id TEXT NOT NULL,
  title TEXT NOT NULL, message TEXT NOT NULL, price REAL, currency TEXT, url TEXT,
  channels TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, read INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_notif_key ON notifications(dedupe_key, created_at);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


class Store:
    def __init__(self, path: str | os.PathLike | None = None):
        target = str(path if path is not None else os.environ.get("SHOPSPHERE_DB", DEFAULT_DB))
        if target != ":memory:":
            Path(target).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(target, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.executescript(SCHEMA)
            self._db.commit()

    # ---- helpers -------------------------------------------------------------
    def _all(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, args).fetchall()]

    def _one(self, sql: str, args: tuple = ()) -> dict | None:
        rows = self._all(sql, args)
        return rows[0] if rows else None

    def _run(self, sql: str, args: tuple = ()) -> int:
        with self._lock:
            cursor = self._db.execute(sql, args)
            self._db.commit()
            return cursor.lastrowid or 0

    def clear_all(self) -> None:
        with self._lock:
            for table in ("watchlist", "inventory", "price_checks", "notifications", "meta"):
                self._db.execute(f"DELETE FROM {table}")
            self._db.commit()

    # ---- meta ----------------------------------------------------------------
    def get_meta(self, key: str) -> str | None:
        row = self._one("SELECT value FROM meta WHERE key = ?", (key,))
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        self._run("INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))

    # ---- watchlist -----------------------------------------------------------
    def upsert_watch(self, item: dict) -> dict:
        self._run(
            """INSERT INTO watchlist(id, title, target_price, retailer, currency, query, match_brand, match_model, created_at, next_check_at)
               VALUES(:id, :title, :target_price, :retailer, :currency, :query, :brand, :model, :now, :now)
               ON CONFLICT(id) DO UPDATE SET title = excluded.title, target_price = excluded.target_price,
                 retailer = excluded.retailer, currency = excluded.currency, query = excluded.query,
                 match_brand = excluded.match_brand, match_model = excluded.match_model""",
            {**item, "now": now_iso()},
        )
        return self.get_watch(item["id"])

    def get_watch(self, item_id: str) -> dict | None:
        return self._one("SELECT * FROM watchlist WHERE id = ?", (item_id,))

    def list_watch(self) -> list[dict]:
        return self._all("SELECT * FROM watchlist ORDER BY created_at")

    def delete_watch(self, item_id: str) -> None:
        self._run("DELETE FROM watchlist WHERE id = ?", (item_id,))

    def due_watch(self, now: str) -> list[dict]:
        return self._all("SELECT * FROM watchlist WHERE next_check_at <= ? ORDER BY next_check_at", (now,))

    def record_watch_check(self, item_id: str, *, status: str, next_check_at: str, price=None, currency=None, retailer=None, url=None) -> None:
        self._run(
            """UPDATE watchlist SET last_checked_at = ?, last_status = ?, next_check_at = ?,
                 last_price = ?, last_currency = ?, last_retailer = ?, last_url = ? WHERE id = ?""",
            (now_iso(), status, next_check_at, price, currency, retailer, url, item_id),
        )

    # ---- inventory -----------------------------------------------------------
    def upsert_inventory(self, item: dict) -> dict:
        now = now_iso()
        self._run(
            """INSERT INTO inventory(id, title, quantity, replenishment_days, approved, created_at, replenished_at, next_check_at)
               VALUES(:id, :title, :quantity, :replenishment_days, 0, :now, :now, :now)
               ON CONFLICT(id) DO UPDATE SET title = excluded.title, quantity = excluded.quantity,
                 replenishment_days = excluded.replenishment_days""",
            {**item, "now": now},
        )
        return self.get_inventory(item["id"])

    def get_inventory(self, item_id: str) -> dict | None:
        row = self._one("SELECT * FROM inventory WHERE id = ?", (item_id,))
        return self._decode_inventory(row) if row else None

    def list_inventory(self) -> list[dict]:
        return [self._decode_inventory(row) for row in self._all("SELECT * FROM inventory ORDER BY created_at")]

    @staticmethod
    def _decode_inventory(row: dict) -> dict:
        row["approved"] = bool(row["approved"])
        row["suggestion"] = json.loads(row["suggestion"]) if row["suggestion"] else None
        return row

    def delete_inventory(self, item_id: str) -> None:
        self._run("DELETE FROM inventory WHERE id = ?", (item_id,))

    def set_inventory_approval(self, item_id: str, approved: bool) -> dict | None:
        self._run(
            "UPDATE inventory SET approved = ?, next_check_at = ? WHERE id = ?",
            (1 if approved else 0, now_iso(), item_id),
        )
        return self.get_inventory(item_id)

    def mark_replenished(self, item_id: str) -> dict | None:
        self._run("UPDATE inventory SET replenished_at = ?, suggestion = NULL WHERE id = ?", (now_iso(), item_id))
        return self.get_inventory(item_id)

    def due_inventory(self, now: str) -> list[dict]:
        rows = self._all("SELECT * FROM inventory WHERE approved = 1 AND next_check_at <= ? ORDER BY next_check_at", (now,))
        return [self._decode_inventory(row) for row in rows]

    def record_inventory_check(self, item_id: str, *, next_check_at: str, suggestion: dict | None) -> None:
        self._run(
            "UPDATE inventory SET last_checked_at = ?, next_check_at = ?, suggestion = ? WHERE id = ?",
            (now_iso(), next_check_at, json.dumps(suggestion) if suggestion else None, item_id),
        )

    # ---- price checks --------------------------------------------------------
    def add_price_check(self, kind: str, item_id: str, *, status: str, price=None, currency=None, price_eur=None, retailer=None, url=None) -> None:
        self._run(
            """INSERT INTO price_checks(kind, item_id, price, currency, price_eur, retailer, url, status, checked_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (kind, item_id, price, currency, price_eur, retailer, url, status, now_iso()),
        )

    def price_checks(self, kind: str, item_id: str, limit: int = 30) -> list[dict]:
        return self._all(
            "SELECT * FROM price_checks WHERE kind = ? AND item_id = ? ORDER BY id DESC LIMIT ?", (kind, item_id, limit)
        )[::-1]

    # ---- notifications -------------------------------------------------------
    def add_notification(self, note: dict) -> dict:
        note_id = self._run(
            """INSERT INTO notifications(dedupe_key, kind, item_id, title, message, price, currency, url, channels, created_at)
               VALUES(:dedupe_key, :kind, :item_id, :title, :message, :price, :currency, :url, :channels, :created_at)""",
            {**note, "channels": json.dumps(note.get("channels", {})), "created_at": now_iso()},
        )
        return self.get_notification(note_id)

    def get_notification(self, note_id: int) -> dict | None:
        row = self._one("SELECT * FROM notifications WHERE id = ?", (note_id,))
        return self._decode_note(row) if row else None

    @staticmethod
    def _decode_note(row: dict) -> dict:
        row["read"] = bool(row["read"])
        row["channels"] = json.loads(row["channels"] or "{}")
        return row

    def latest_notification(self, dedupe_key: str) -> dict | None:
        row = self._one("SELECT * FROM notifications WHERE dedupe_key = ? ORDER BY id DESC LIMIT 1", (dedupe_key,))
        return self._decode_note(row) if row else None

    def list_notifications(self, limit: int = 50) -> list[dict]:
        return [self._decode_note(r) for r in self._all("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (limit,))]

    def unread_count(self) -> int:
        return self._one("SELECT COUNT(*) AS n FROM notifications WHERE read = 0")["n"]

    def mark_read(self, note_id: int | None = None) -> None:
        if note_id is None:
            self._run("UPDATE notifications SET read = 1")
        else:
            self._run("UPDATE notifications SET read = 1 WHERE id = ?", (note_id,))
