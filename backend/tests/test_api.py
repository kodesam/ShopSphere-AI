from fastapi.testclient import TestClient

from app.main import app, store

client = TestClient(app)


def test_health():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_search_returns_ranked_demo_results():
    response = client.get("/api/search", params={"query": "Samsung 55", "max_price": 600})
    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 2
    assert data["results"][0]["model"] == "QN55QN90C"
    assert data["results"][0]["total"] <= 600


def test_watchlist_and_inventory_crud():
    store.clear_all()

    response = client.post("/api/watchlist", json={
        "id": "tv-sam-qn55-1",
        "title": "Samsung 55-inch 4K TV",
        "target_price": 550,
    })
    assert response.status_code == 201
    assert len(client.get("/api/watchlist").json()["items"]) == 1
    assert client.delete("/api/watchlist/tv-sam-qn55-1").status_code == 204

    response = client.post("/api/inventory", json={
        "id": "coffee-filters",
        "title": "Coffee filters",
        "quantity": 2,
        "replenishment_days": 30,
    })
    assert response.status_code == 201
    assert len(client.get("/api/inventory").json()["items"]) == 1


def test_search_includes_amazon_and_flipkart_deep_links():
    data = client.get("/api/search", params={"query": "Lenovo laptop & bag"}).json()
    links = {link["id"]: link["url"] for link in data["deep_links"]}
    assert links["amazon-in"] == "https://www.amazon.in/s?k=Lenovo+laptop+%26+bag"
    assert links["flipkart"] == "https://www.flipkart.com/search?q=Lenovo+laptop+%26+bag"


def test_peer_consent_accepts_json_body():
    ok = client.post("/api/peer-consent", json={"origin": "https://example.app.github.dev/peer-demo"})
    assert ok.status_code == 200 and ok.json()["approved"] is True
    bad = client.post("/api/peer-consent", json={"origin": "http://evil.example"})
    assert bad.status_code == 400


def test_price_observations_track_history_per_product():
    from app.main import price_observations

    price_observations.clear()
    url = "https://www.amazon.in/dp/B0TEST12345?tag=ref&utm=x#reviews"
    payload = {"url": url, "title": "Test Phone", "price": 12999, "currency": "inr", "retailer": "Amazon.in"}

    first = client.post("/api/price-observations", json=payload)
    assert first.status_code == 201 and first.json()["url"] == "https://www.amazon.in/dp/B0TEST12345"
    assert first.json()["currency"] == "INR"

    client.post("/api/price-observations", json=payload)  # same price: not stored twice
    client.post("/api/price-observations", json={**payload, "price": 11999})

    history = client.get("/api/price-observations", params={"url": "https://www.amazon.in/dp/B0TEST12345?x=1"}).json()
    assert history["count"] == 2 and history["min"] == 11999 and history["max"] == 12999
    assert history["latest"]["price"] == 11999


def test_price_observations_reject_bad_input():
    bad_url = client.post("/api/price-observations", json={"url": "javascript:alert(1)", "title": "x y", "price": 5, "currency": "EUR"})
    bad_price = client.post("/api/price-observations", json={"url": "https://a.example/p", "title": "x y", "price": -1, "currency": "EUR"})
    assert bad_url.status_code == 422 and bad_price.status_code == 422


def test_search_is_enriched_by_matching_and_ranking_agents():
    data = client.get("/api/search", params={"query": "Samsung 55", "max_price": 600}).json()
    top = data["results"][0]
    assert top["rank"] == 1 and 0 < top["score"] <= 100
    assert top["normalized"]["model"] == "QN55QN90C" and top["normalized"]["size_inch"] == 55.0
    assert top["explanation"] and data["summary"].startswith(top["title"])
    assert data["matches"][0]["offer_count"] == 2
    assert data["fx"]["approximate"] is True


def test_budget_is_applied_by_ranking_agent_with_reasons():
    data = client.get("/api/search", params={"query": "Samsung 55", "max_price": 596}).json()
    assert data["count"] == 1
    assert any("budget" in e["reason"] for e in data["excluded"])


def test_inventory_requires_approval_before_agent_checks():
    store.clear_all()
    client.post("/api/inventory", json={"id": "i1", "title": "Coffee filters", "quantity": 1, "replenishment_days": 30})
    item = client.get("/api/inventory").json()["items"][0]
    assert item["approved"] is False and item["days_until_due"] > 29

    assert client.post("/api/inventory/i1/check").status_code == 409  # no consent yet
    approved = client.post("/api/inventory/i1/approval", json={"approved": True}).json()
    assert approved["approved"] is True
    assert client.post("/api/inventory/missing/approval", json={"approved": True}).status_code == 404

    done = client.post("/api/inventory/i1/replenished").json()
    assert done["needs_replenishment"] is False


def test_notifications_and_agent_status_endpoints():
    store.clear_all()
    store.add_notification({"dedupe_key": "k", "kind": "price_drop", "item_id": "w", "title": "t", "message": "m", "price": 1.0, "currency": "EUR", "url": None})
    body = client.get("/api/notifications").json()
    assert body["unread"] == 1 and body["items"][0]["read"] is False

    agents = {a["id"]: a for a in client.get("/api/agents").json()["agents"]}
    assert {"matching", "ranking", "inventory", "monitor", "notifications"} <= set(agents)
    assert agents["notifications"]["detail"].startswith("1 unread")

    note_id = body["items"][0]["id"]
    assert client.post(f"/api/notifications/{note_id}/read").json()["unread"] == 0
    assert client.post("/api/notifications/999/read").status_code == 404
    assert client.get("/api/monitor/status").json()["watch_interval_minutes"] > 0


def test_watchlist_keeps_matched_identity_and_currency():
    store.clear_all()
    client.post("/api/watchlist", json={"id": "w1", "title": "Samsung Galaxy F07", "target_price": 10000, "currency": "inr", "brand": "Samsung", "model": "F07"})
    item = client.get("/api/watchlist").json()["items"][0]
    assert item["currency"] == "INR" and item["match_model"] == "F07" and item["history"] == []


def test_watchlist_accepts_very_long_marketplace_titles():
    store.clear_all()
    long_title = "SAMSUNG MB-MB256T/WW T7 256 GB MicroSDXC Class 10 170 MB/s " + "Memory Card Compatible with Camera, Computer " * 8
    response = client.post("/api/watchlist", json={"id": "w-long", "title": long_title, "target_price": 5000, "currency": "INR", "query": long_title, "brand": "SAMSUNG", "model": "M" * 200})
    assert response.status_code == 201
    item = client.get("/api/watchlist").json()["items"][0]
    assert len(item["query"]) == 200 and len(item["match_model"]) == 80 and item["title"] == long_title
