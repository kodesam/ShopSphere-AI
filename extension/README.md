# ShopSphere Price Companion (prototype browser extension)

When you view a product on Amazon (India / US) or Flipkart, a small **ShopSphere** pill appears at the
bottom-right showing the detected price. Click it to:

- **Compare prices** – searches ShopSphere's sources for the same product.
- **Save this price** – records the price in ShopSphere's price history (lowest / highest seen).

Nothing leaves your browser until you click one of those buttons.

## Install (Chrome / Edge / Brave)

1. Start the ShopSphere backend (`http://localhost:8000`).
2. Open `chrome://extensions`, switch on **Developer mode**.
3. Click **Load unpacked** and select this `extension/` folder.
4. Open any Amazon or Flipkart product page.

If your backend isn't at `http://localhost:8000` (for example a Codespaces forwarded URL, which must be
set to **Public**), open the extension's **Options** page and enter its address.

## How it reads the page

Locally, in the page: JSON-LD `Product` data first, then Amazon / Flipkart page elements, then
`og:`/`product:` meta tags. The background service worker is the only part that talks to the API.

## Limits of this prototype

- Selectors for Amazon and Flipkart can change; JSON-LD is the most stable source.
- Price history is stored in the backend's memory and resets when it restarts.
- The price-observation endpoint has no authentication, so it is for local demos only.
