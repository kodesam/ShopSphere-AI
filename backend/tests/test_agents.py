import asyncio
import tempfile
from pathlib import Path

import httpx
import pytest

from app.agents import fx
from app.agents.inventory import InventoryAgent
from app.agents.matching import describe_groups, group_offers, same_product
from app.agents.monitor import PriceMonitor, build_query
from app.agents.notifications import NotificationAgent
from app.agents.ranking import rank_offers
from app.store import Store, iso, utcnow


def offer(id_, title, price, *, retailer="Shop", currency="EUR", shipping=0.0, source="demo-catalog", model=None, availability="In stock"):
    return {
        "id": id_, "title": title, "brand": title.split()[0], "model": model or title, "category": "", "retailer": retailer,
        "price": price, "currency": currency, "shipping": shipping, "total": price + shipping, "availability": availability,
        "url": f"https://{retailer.lower()}.example/{id_}", "image": "", "source": source,
        "retrieved_at": iso(utcnow()).replace("Z", "+00:00"),
    }


# ---- Product Matching Agent ------------------------------------------------------
def test_matching_groups_same_model_and_normalizes_fields():
    offers = [
        offer("a", "Samsung 55-inch QN55 4K Neo QLED", 579.99, shipping=19.99, model="QN55QN90C", retailer="A"),
        offer("b", 'Samsung 55" 4K Neo QLED, QN90C', 594.0, model="QN55QN90C", retailer="B"),
        offer("c", "Samsung Galaxy F07 (Green, 64 GB)", 11999, currency="INR", source="flipkart", retailer="Flipkart"),
        offer("d", "Samsung Galaxy F07 (Black, 128 GB)", 12999, currency="INR", source="flipkart", retailer="Flipkart"),
    ]
    enriched, groups = group_offers(offers)
    by_id = {o["id"]: o for o in enriched}

    assert by_id["a"]["match"]["group_id"] == by_id["b"]["match"]["group_id"]
    assert by_id["a"]["normalized"]["size_inch"] == 55.0
    assert by_id["a"]["normalized"]["total_eur"] == 599.98 and by_id["a"]["normalized"]["shipping_known"] is True
    # Scraped sources don't show delivery, so shipping is flagged unknown; INR is converted.
    assert by_id["c"]["normalized"]["shipping_known"] is False
    assert by_id["c"]["normalized"]["total_eur"] == fx.to_eur(11999, "INR")
    assert by_id["c"]["normalized"]["variant"] == "green · 64gb"
    galaxy = next(g for g in describe_groups(groups) if g["model"] == "F07")
    assert galaxy["variants"] == ["black · 128gb", "green · 64gb"]


def test_same_product_prefers_stored_model_over_title():
    candidate = offer("x", "Samsung 55-inch QN55 4K Neo QLED", 599, model="QN55QN90C")
    assert same_product("Samsung 55-inch QN55 4K Neo QLED", candidate) is False  # title alone yields QN55
    assert same_product("Samsung 55-inch QN55 4K Neo QLED", candidate, "Samsung", "QN55QN90C") is True
    assert same_product("Sony WH-1000XM5", candidate) is False


# ---- Ranking Agent ----------------------------------------------------------------
def ranked(offers, query, max_price=None):
    enriched, groups = group_offers(offers)
    return rank_offers(enriched, describe_groups(groups), query, max_price)


def test_ranking_scores_explains_and_excludes():
    offers = [
        offer("a", "Samsung 55-inch QN55 4K Neo QLED", 579.99, shipping=19.99, model="QN55QN90C", retailer="A"),
        offer("b", 'Samsung 55" 4K Neo QLED, QN90C', 594.0, model="QN55QN90C", retailer="B"),
        offer("c", "Samsung Galaxy F07 (Green, 64 GB)", 11999, currency="INR", source="flipkart", retailer="Flipkart"),
        offer("d", "Samsung 55 OLED", 500, model="S95C", availability="Out of stock", retailer="D"),
        offer("e", "Samsung Soundbar 55 Pro", 2000, model="HW55", retailer="E"),
    ]
    results, excluded = ranked(offers, "samsung 55", max_price=1000)

    assert [o["rank"] for o in results] == list(range(1, len(results) + 1))
    assert results[0]["id"] == "b"  # cheapest like-for-like offer of the on-topic product wins
    assert any("Lowest total price among 2 offers" in line for line in results[0]["explanation"])
    assert all(0 <= o["score"] <= 100 for o in results)
    reasons = {e["id"]: e["reason"] for e in excluded}
    assert reasons["d"] == "out of stock" and "budget" in reasons["e"]
    # off-topic cheap phone must not beat the on-topic TV
    assert [o["id"] for o in results].index("c") > 1


def test_ranking_treats_unknown_shipping_as_a_caveat():
    results, _ = ranked([offer("c", "Lenovo IdeaPad 3", 500, source="flipkart", currency="EUR")], "lenovo ideapad")
    assert any("delivery cost" in line for line in results[0]["explanation"])


# ---- Notification Agent -----------------------------------------------------------
def test_notifications_are_deduplicated_until_price_drops_further():
    store = Store(":memory:")
    agent = NotificationAgent(store, cooldown_hours=24, min_drop_pct=1.0)
    send = lambda price: asyncio.run(
        agent.notify(kind="price_drop", item_id="w1", title="t", message="m", price=price, currency="EUR", url="https://s.example/p?ref=1")
    )

    assert send(100.0) is not None  # first alert
    assert send(100.0) is None  # duplicate
    assert send(99.5) is None  # drop smaller than 1%
    assert send(95.0) is not None  # meaningful further drop
    assert store.unread_count() == 2


def test_notification_webhook_delivery_and_failure_are_recorded():
    store = Store(":memory:")
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return httpx.Response(500)

    agent = NotificationAgent(store, webhook_url="https://hooks.example/notify", transport=httpx.MockTransport(handler))
    note = asyncio.run(agent.notify(kind="price_drop", item_id="w", title="t", message="m", price=1.0, currency="EUR", url=None))
    assert seen and note["channels"] == {"in_app": "delivered", "webhook": "failed: HTTP 500"}
    assert NotificationAgent(store, webhook_url="file:///etc/passwd").webhook_url is None


# ---- Inventory Agent + Price Monitor ------------------------------------------------
class FakeConnector:
    name = "fake"

    def __init__(self, offers):
        self.offers = offers

    async def search(self, query, max_price, limit):
        return self.offers


def make_monitor(offers):
    store = Store(":memory:")
    notifier = NotificationAgent(store)
    agent = InventoryAgent(store)
    return store, agent, PriceMonitor(store, lambda: [FakeConnector(offers)], notifier, agent, watch_interval_minutes=60)


def test_monitor_alerts_once_when_target_is_met():
    store, _, monitor = make_monitor([offer("a", 'Samsung 55" 4K Neo QLED, QN90C', 594.0, model="QN55QN90C")])
    store.upsert_watch({"id": "w1", "title": "Samsung 55-inch QN55 4K Neo QLED", "target_price": 600.0, "retailer": None,
                        "currency": "EUR", "query": None, "brand": "Samsung", "model": "QN55QN90C"})

    first = asyncio.run(monitor.run_cycle())
    assert first["checked"] == 1 and first["alerts"] == 1
    watch = store.get_watch("w1")
    assert watch["last_status"] == "below_target" and watch["last_price"] == 594.0
    assert store.unread_count() == 1

    asyncio.run(monitor.run_cycle(force=True))  # same price again: checked, but not re-alerted
    assert store.unread_count() == 1 and len(store.price_checks("watch", "w1")) == 2


def test_monitor_only_runs_due_items_and_never_for_unapproved_inventory():
    store, agent, monitor = make_monitor([offer("a", "Acme Coffee Filters 100 pack", 4.5)])
    store.upsert_inventory({"id": "i1", "title": "Acme Coffee Filters", "quantity": 1, "replenishment_days": 30})

    assert asyncio.run(monitor.run_cycle())["checked"] == 0  # not approved → untouched
    agent.approve("i1", True)
    assert asyncio.run(monitor.run_cycle())["checked"] == 1
    item = store.get_inventory("i1")
    assert item["suggestion"]["price"] == 4.5 and item["suggestion"]["retailer"] == "Shop"
    assert asyncio.run(monitor.run_cycle())["checked"] == 0  # next check is in the future


def test_inventory_restock_alert_when_due():
    store, agent, monitor = make_monitor([offer("a", "Acme Coffee Filters 100 pack", 4.5)])
    store.upsert_inventory({"id": "i1", "title": "Acme Coffee Filters", "quantity": 1, "replenishment_days": 1})
    agent.approve("i1", True)
    store._run("UPDATE inventory SET replenished_at = ? WHERE id = 'i1'", ("2000-01-01T00:00:00.000000Z",))
    assert agent.snapshot(store.get_inventory("i1"))["needs_replenishment"] is True

    summary = asyncio.run(monitor.run_cycle())
    assert summary["alerts"] == 1 and store.list_notifications()[0]["kind"] == "restock"


def test_one_failing_item_does_not_stop_the_cycle():
    class Boom:
        name = "boom"

        async def search(self, *args):
            raise RuntimeError("down")

    store = Store(":memory:")
    monitor = PriceMonitor(store, lambda: [Boom()], NotificationAgent(store), InventoryAgent(store))
    store.upsert_watch({"id": "w1", "title": "Acme Phone X1", "target_price": 1.0, "retailer": None, "currency": "EUR", "query": None, "brand": None, "model": None})
    result = asyncio.run(monitor.run_cycle())
    assert result["results"][0]["status"] == "source_error" and result["errors"] == 1


def test_state_is_durable_across_restarts():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "shop.db"
        first = Store(path)
        first.upsert_watch({"id": "w1", "title": "Acme Phone X1", "target_price": 10.0, "retailer": None, "currency": "EUR", "query": None, "brand": None, "model": None})
        first.upsert_inventory({"id": "i1", "title": "Filters", "quantity": 1, "replenishment_days": 30})
        first.set_inventory_approval("i1", True)

        reopened = Store(path)  # simulates a server restart
        assert reopened.get_watch("w1")["title"] == "Acme Phone X1"
        assert reopened.get_inventory("i1")["approved"] is True
        assert [w["id"] for w in reopened.due_watch("9999-01-01T00:00:00.000000Z")] == ["w1"]


def test_build_query_keeps_the_identifying_words():
    assert build_query("Samsung Galaxy M35 5G (Moonlight Blue, 6GB RAM) | Slim Design") == "Samsung Galaxy M35 5G Slim Design"


def test_duplicate_listings_are_removed_before_matching():
    from app.agents.pipeline import drop_duplicate_listings

    a = offer("a", "Samsung Galaxy F07 (Green, 64 GB)", 11999, retailer="Flipkart")
    b = {**a, "id": "b"}
    c = {**a, "id": "c", "price": 12999, "total": 12999}
    unique, removed = drop_duplicate_listings([a, b, c])
    assert [o["id"] for o in unique] == ["a", "c"] and removed == 1
