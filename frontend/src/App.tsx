import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import './App.css'

type Product = {
  id: string
  title: string
  category: string
  retailer: string
  price: number
  shipping: number
  total: number
  currency: string
  availability: string
  url: string
  image: string
  source: string
  retrieved_at: string
}

type WatchlistItem = {
  id: string
  title: string
  target_price: number
  retailer?: string
}

type InventoryItem = {
  id: string
  title: string
  quantity: number
  replenishment_days: number
}

const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000'

function App() {
  const [query, setQuery] = useState('Samsung 55-inch 4K TV')
  const [maxPrice, setMaxPrice] = useState('600')
  const [products, setProducts] = useState<Product[]>([])
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([])
  const [inventory, setInventory] = useState<InventoryItem[]>([])
  const [activeView, setActiveView] = useState<'search' | 'watchlist' | 'inventory'>('search')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [peerApproved, setPeerApproved] = useState(false)

  useEffect(() => {
    void refreshLists()
  }, [])

  async function refreshLists() {
    try {
      const [watchResponse, inventoryResponse] = await Promise.all([
        fetch(`${API_URL}/api/watchlist`),
        fetch(`${API_URL}/api/inventory`),
      ])
      if (watchResponse.ok) setWatchlist((await watchResponse.json()).items)
      if (inventoryResponse.ok) setInventory((await inventoryResponse.json()).items)
    } catch {
      setError('Start the API server to enable live shopping actions.')
    }
  }

  async function runSearch(event?: FormEvent) {
    event?.preventDefault()
    setLoading(true)
    setError('')
    try {
      const params = new URLSearchParams({ query })
      if (maxPrice) params.set('max_price', maxPrice)
      const response = await fetch(`${API_URL}/api/search?${params}`)
      if (!response.ok) throw new Error('Search could not be completed')
      const data = await response.json()
      setProducts(data.results)
    } catch {
      setError('The API is unavailable. Start FastAPI on port 8000.')
    } finally {
      setLoading(false)
    }
  }

  async function addWatchlist(product: Product) {
    const targetPrice = Math.min(product.total, Number(maxPrice) || product.total)
    const response = await fetch(`${API_URL}/api/watchlist`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        id: product.id,
        title: product.title,
        target_price: targetPrice,
        retailer: product.retailer,
      }),
    })
    if (response.ok) await refreshLists()
  }

  async function removeWatchlist(id: string) {
    await fetch(`${API_URL}/api/watchlist/${id}`, { method: 'DELETE' })
    await refreshLists()
  }

  async function addInventory() {
    const id = `inventory-${Date.now()}`
    const response = await fetch(`${API_URL}/api/inventory`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        id,
        title: query,
        quantity: 1,
        replenishment_days: 30,
      }),
    })
    if (response.ok) await refreshLists()
  }

  async function removeInventory(id: string) {
    await fetch(`${API_URL}/api/inventory/${id}`, { method: 'DELETE' })
    await refreshLists()
  }

  async function approvePeer() {
    const response = await fetch(`${API_URL}/api/peer-consent`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ origin: `${window.location.origin}/peer-demo` }),
    })
    if (response.ok) setPeerApproved(true)
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <button className="brand" onClick={() => setActiveView('search')} aria-label="ShopSphere home">
          <span className="brand-mark">S</span>
          <span>ShopSphere <strong>AI</strong></span>
        </button>
        <nav aria-label="Main navigation">
          <button className={activeView === 'search' ? 'nav-active' : ''} onClick={() => setActiveView('search')}>Discover</button>
          <button className={activeView === 'watchlist' ? 'nav-active' : ''} onClick={() => setActiveView('watchlist')}>
            Watchlist <span className="count">{watchlist.length}</span>
          </button>
          <button className={activeView === 'inventory' ? 'nav-active' : ''} onClick={() => setActiveView('inventory')}>Inventory</button>
        </nav>
        <div className="trust-pill"><span /> Privacy first</div>
      </header>

      <main>
        {activeView === 'search' && (
          <>
            <section className="hero">
              <div className="eyebrow">ONE SEARCH · MULTIPLE AGENTS</div>
              <h1>Find it. Compare it.<br /><em>Choose confidently.</em></h1>
              <p>Independent agents find verified offers and explain every recommendation.</p>
              <form className="search-form" onSubmit={runSearch}>
                <label>
                  <span>What are you looking for?</span>
                  <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Try Samsung 55-inch 4K TV" />
                </label>
                <label className="price-field">
                  <span>Maximum total</span>
                  <div><b>€</b><input value={maxPrice} onChange={(event) => setMaxPrice(event.target.value)} inputMode="decimal" /></div>
                </label>
                <button className="search-button" type="submit" disabled={loading}>
                  {loading ? 'Searching…' : 'Search agents'}
                  <span>→</span>
                </button>
              </form>
            </section>

            {error && <div className="notice error">{error}</div>}

            <section className="agent-strip" aria-label="Active agent network">
              {['Shopping Orchestrator', 'Retailer Connectors', 'Product Matching', 'Transparent Ranking'].map((agent, index) => (
                <div key={agent}><span>{index + 1}</span><div><b>{agent}</b><small>{index === 3 ? 'Top 10 · explainable' : 'Active'}</small></div></div>
              ))}
            </section>

            {products.length > 0 && (
              <section className="results">
                <div className="section-heading">
                  <div><small>DEMO-CATALOG RESULTS</small><h2>Best matches for you</h2></div>
                  <button onClick={addInventory}>+ Save this search</button>
                </div>
                <div className="product-grid">
                  {products.slice(0, 10).map((product, index) => (
                    <article className="product-card" key={product.id}>
                      {index === 0 && <div className="best">Best match</div>}
                      <div className="product-image">{product.image ? <img src={product.image} alt="" /> : <div className="product-placeholder"><span>{product.category || 'Product'}</span></div>}<span>{product.source}</span></div>
                      <div className="product-body">
                        <small>{product.retailer}</small>
                        <h3>{product.title}</h3>
                        <div className="price-row"><div><strong>€{product.total.toFixed(2)}</strong><span>incl. €{product.shipping.toFixed(2)} delivery</span></div><span className="stock">{product.availability}</span></div>
                        <div className="card-actions">
                          <a href={product.url} target="_blank" rel="noreferrer">View offer</a>
                          <button onClick={() => addWatchlist(product)} aria-label={`Add ${product.title} to watchlist`}>♡</button>
                        </div>
                        <div className="retrieved">Retrieved {new Date(product.retrieved_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</div>
                      </div>
                    </article>
                  ))}
                </div>
              </section>
            )}

            <section className="peer-card">
              <div><small>CROSS-SITE AGENT</small><h2>{peerApproved ? 'Peer network approved' : 'Explore an independent peer network'}</h2><p>{peerApproved ? 'This demo peer may now exchange non-sensitive shopping context.' : 'Preview a compatible retailer agent before sharing any preferences.'}</p></div>
              <button onClick={approvePeer} disabled={peerApproved}>{peerApproved ? 'Approved ✓' : 'Review & approve'}</button>
            </section>
          </>
        )}

        {activeView === 'watchlist' && (
          <section className="simple-view">
            <small>PRICE WATCHLIST</small><h1>Never miss the right price.</h1>
            {watchlist.length === 0 ? <div className="empty">No watched products yet. Add one from Discover.</div> : (
              <div className="list-stack">{watchlist.map((item) => (
                <article key={item.id}><div><b>{item.title}</b><small>{item.retailer || 'Any retailer'} · Alert at €{item.target_price.toFixed(2)}</small></div><button onClick={() => removeWatchlist(item.id)}>Remove</button></article>
              ))}</div>
            )}
          </section>
        )}

        {activeView === 'inventory' && (
          <section className="simple-view">
            <small>SMART INVENTORY</small><h1>Keep recurring needs in reach.</h1>
            {inventory.length === 0 ? <div className="empty">No inventory items yet. Save a search to add one.</div> : (
              <div className="list-stack">{inventory.map((item) => (
                <article key={item.id}><div><b>{item.title}</b><small>Quantity {item.quantity} · Recheck every {item.replenishment_days} days</small></div><button onClick={() => removeInventory(item.id)}>Remove</button></article>
              ))}</div>
            )}
          </section>
        )}
      </main>
    </div>
  )
}

export default App
