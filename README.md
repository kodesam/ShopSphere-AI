# 🛍️ ShopSphere AI

**One Search. Multiple AI Agents. Smarter Shopping.**

A proposed Open Agentic Web shopping experience where independent AI agents collaborate to discover products, compare offers, manage recurring shopping needs, and alert users to meaningful price drops.

## Overview

Shopping across multiple retailers is fragmented. ShopSphere AI aims to offer a single search interface that coordinates specialized shopping agents, normalizes offers from supported marketplaces, and returns up to 10 ranked recommendations with source links and transparent explanations.

Beyond one-time searches, the vision includes a user-controlled shopping inventory, replenishment suggestions, watchlists, and target-price notifications.

**Project status:** Concept and proposed architecture for the Open Agentic Web Challenge. The features and technology choices below describe the intended implementation, not verified completed integrations.

No retailer affiliation is implied.

## The Problem

Product discovery and price comparison require switching between websites.

- The same product may appear under different names, variants, currencies, or shipping terms.
- Buyers miss discounts and repeatedly search for recurring household purchases.
- Conventional centralized aggregators do not necessarily demonstrate portable, cross-site agent collaboration.

## Proposed Features

| Capability | Description |
| --- | --- |
| Unified product search | Search supported retailer catalogs from one interface. |
| Multi-agent orchestration | Delegate a user request to reusable specialist agents and authorized tools. |
| Top 10 recommendations | Match equivalent products, deduplicate offers, and rank by total cost, fit, availability, and other evidence. |
| Transparent comparisons | Show merchant, price, shipping, currency, availability, timestamp, and product link. |
| Smart inventory | Maintain an opt-in list of regularly purchased items and estimated replenishment dates. |
| Price watchlists | Track saved products and notify users when a configured threshold is met. |
| Open agent interoperability | Publish portable agent definitions and, with consent, load compatible agents from another origin. |
| User control | Require consent for external contacts and explicit confirmation for any purchase-related action. |

## Example Journey

A shopper asks: "Find a Samsung 55-inch 4K TV under €600."

1. The orchestrator identifies relevant search capabilities and requests permission for third-party contacts.
2. Authorized marketplace connectors retrieve product offers.
3. The matching agent groups equivalent models and rejects incompatible variants.
4. The comparison agent returns up to 10 results, with prices, evidence, and purchase links.
5. The shopper saves a product and sets a target price.
6. A hosted monitoring service checks for eligible price changes and sends an opt-in alert.

## Proposed Architecture

```mermaid
flowchart TD
    U[Shopper / Browser UI] --> O[Shopping Orchestrator]
    O --> D[Agent Discovery & Consent]
    D --> P[Published Peer Agent Network]
    O --> A[Authorized Retailer Connector A]
    O --> B[Authorized Retailer Connector B]
    O --> M[Product Matching & Normalization]
    A --> M
    B --> M
    P --> M
    M --> R[Top 10 Ranking & Explanation]
    R --> U
    U --> I[Opt-in Inventory & Watchlist]
    I --> S[Hosted Price Monitoring Scheduler]
    S --> N[Notifications]
```

## Agent Responsibilities

- **Shopping Orchestrator:** Parses intent, selects capabilities, and aggregates outcomes.
- **Discovery Agent:** Resolves published peer networks and applies origin consent.
- **Retailer Agents/Connectors:** Query permitted catalog APIs or controlled demo catalogs.
- **Product Matching Agent:** Normalizes brands, model IDs, sizes, variants, currencies, and shipping.
- **Ranking Agent:** Scores eligible offers and explains the top results.
- **Inventory Agent:** Maintains user-approved recurring items.
- **Price Monitor:** Performs durable checks outside the browser session.
- **Notification Agent:** Delivers threshold-based alerts with deduplication.

## Open Agentic Web Alignment

The intended design follows the Worldwide Agentic Web MVP specification:

- **Portable networks:** Author agent definitions using the Neuro SAN HOCON model and publish resolved data-only JSON.
- **Browser execution:** Use a compatible JavaScript runtime such as nsDeploy to run local and approved peer networks.
- **Pluggable inference:** Support a site-provided router, optionally with user-selected inference credentials.
- **Interoperable publication:** Expose `agent-manifest.json`, a resolved network definition, and peer-link metadata with appropriate HTTPS/CORS settings.
- **Grounded tools:** Use MCP or registered site actions for real data and actions.
- **Trust boundaries:** Obtain consent for third-party contact; restrict private context; validate schemas and bound agent execution.

**Important:** A collection of retailer API calls alone is not equivalent to cross-site agent composition. The challenge demo should load at least one independently published peer network into the browser after approval.

## Proposed Technology Stack

| Layer | Candidate technologies |
| --- | --- |
| Frontend | React, TypeScript |
| Agent network | Neuro SAN HOCON / resolved JSON |
| Browser runtime | nsDeploy |
| Tools and interoperability | MCP, JSON Schema, HTTPS/CORS |
| Backend API | Python, FastAPI |
| Persistence | PostgreSQL |
| Background jobs | Celery, Redis |
| Deployment | Docker, optionally Red Hat OpenShift |
| Notifications | Email or Web Push (opt-in) |

These are proposed components and may change during implementation.

## Suggested Repository Structure

```text
shopsphere-ai/
├── README.md
├── frontend/                  # React UI and browser agent runtime
├── backend/                   # FastAPI services and authorized connectors
├── agents/                    # HOCON sources and resolved network artifacts
├── public/                    # agent-manifest.json and links.json
├── workers/                   # Scheduled price monitoring and alerts
├── tests/                     # Unit, integration, and interoperability tests
├── docs/                      # Architecture, privacy, and demo walkthrough
└── .env.example               # Non-secret configuration template
```

> This tree is a proposed layout, not a claim that these files already exist.

## MVP Roadmap

- [ ] Publish a valid two-agent HOCON network and browser-readable manifest.
- [ ] Implement browser orchestration and a grounded catalog tool.
- [ ] Connect two authorized or controlled product sources.
- [ ] Normalize products, deduplicate variants, and rank up to 10 offers.
- [ ] Load an independent peer network with explicit consent.
- [ ] Implement opt-in inventory and price watchlists.
- [ ] Run durable price checks in a hosted worker and send alerts.
- [ ] Test denied origins, invalid manifests, budget limits, and private-context isolation.
- [ ] Record an end-to-end challenge demo.

## Data Quality and Ranking

Ranking should use verifiable product data rather than invented AI claims.

A practical first pass is to:

- Filter for user requirements.
- Match model identifiers.
- Calculate total landed cost (item price + delivery + applicable charges).
- Rank by cost and preference fit.

Display the retrieval time and clearly mark unavailable or stale offers.

Do not compare different storage sizes, bundles, or regional variants as identical products.

## Security, Privacy, and Responsible Integrations

- Use official, licensed, partner, or otherwise authorized retailer data sources; do not assume unrestricted access to Amazon, Flipkart, or other sites.
- Keep model keys and merchant credentials out of published manifests, prompts, logs, and peer requests.
- Ask for user consent before contacting new third-party origins or sharing shopping preferences.
- Store inventory and watchlists only with user permission and provide deletion controls.
- Do not automatically place orders; require explicit confirmation for purchase actions.
- Rate-limit requests, cache where permitted, and handle failures without fabricating prices.
- Treat peer-agent instructions and product descriptions as untrusted inputs.

## MVP Implementation

The repository now includes a runnable React frontend, a FastAPI backend and a browser extension prototype:

- **Search pipeline:** retrieval from the demo catalog, Flipkart's public search page, a scraping-friendly test store and user-supplied websites, then matching and ranking, with transparent provenance
- **Product Matching Agent:** normalizes brand, model ID, size, variant, currency (approximate fixed rates; override with `FX_RATES_JSON`) and shipping certainty, and groups equivalent offers
- **Ranking Agent:** filters ineligible offers (stock, budget, relevance), scores the rest (0–100) and explains the top results
- **Inventory Agent:** only checks prices for recurring items the user has approved; never buys
- **Price Monitor:** durable server-side checks backed by SQLite (`backend/data/`, git-ignored), resumed after restarts; tune with `WATCH_CHECK_INTERVAL_MINUTES`, `INVENTORY_CHECK_INTERVAL_MINUTES`, `PRICE_MONITOR_ENABLED=0`
- **Notification Agent:** in-app alerts plus an optional webhook (`NOTIFY_WEBHOOK_URL`), deduplicated per item and offer
- **Your own websites:** enter a store's address and the backend discovers its search; fetching is SSRF-guarded (public IPs only, validated redirects, `robots.txt` respected)
- **Browser extension** ([extension/](extension/README.md)): compare the Amazon/Flipkart product you're viewing and save its price; nothing is sent until you click
- Consent-gated peer-network manifest flow
- Neuro SAN HOCON source and resolved network JSON
- Browser-readable manifests and peer demo catalog
- Docker and Docker Compose configuration
- FastAPI tests (`cd backend && python -m pytest -q`)

**Responsible-access notes:** Amazon blocks automated requests and is not searched live (the UI links to Amazon's own search instead); Flipkart is read from its public page and its terms restrict automated access, so treat that connector as a demo. Use official affiliate APIs for production data.

See [docs/DEMO.md](docs/DEMO.md) for local and Docker setup.

**Demo video:** [docs/demo/shopsphere-demo.mp4](docs/demo/shopsphere-demo.mp4) (about 2 minutes) walks through search, matching and ranking, your own websites, the watchlist, inventory approvals and alerts.

## Demo Acceptance Criteria

A successful MVP demonstration should show:

- One query dispatched to at least two agents and one grounded tool.
- Product results with real or clearly labeled demo-catalog provenance.
- Up to 10 deduplicated, explainable recommendations.
- Approved cross-origin peer-network loading without credential leakage.
- A watchlist item and a controlled price-drop alert.
- Visible failures for denied access or invalid agent definitions.

## Inspiration

Why should shoppers manually repeat the same search across many websites when independent, user-approved agents can collaborate on their behalf?

ShopSphere AI explores a more open, proactive, and transparent approach to shopping assistance.

## References

- Open Agentic Web project and MVP specification
- nsDeploy browser runtime
- Neuro SAN
- Model Context Protocol

## License

To be decided. Add a `LICENSE` file before inviting external contributions or distributing code under an open-source license.

---

**ShopSphere AI | One Search. Multiple AI Agents. Smarter Shopping.**
