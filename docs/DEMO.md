# ShopSphere AI Demo

## Run locally

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
uvicorn app.main:app --app-dir backend --reload
```

In another terminal:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

## Demo flow

1. Search for "Samsung 55-inch 4K TV" with a €600 maximum.
2. Review ranked demo offers and their landed-cost totals.
3. Save an offer to the watchlist.
4. Save the search to inventory.
5. Review and approve the independent peer-network card.

All catalog products are clearly labeled demo data. The API never fabricates live prices and uses example product links.

## Docker

```bash
docker compose up --build
```
