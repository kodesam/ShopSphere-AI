from fastapi.testclient import TestClient

from app.main import app, inventory, watchlist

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
    watchlist.clear()
    inventory.clear()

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
