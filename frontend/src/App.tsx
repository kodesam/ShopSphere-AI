import { useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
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
  rank?: number
  score?: number
  score_breakdown?: Record<string, number>
  explanation?: string[]
  normalized?: {
    brand: string
    model: string | null
    size_inch: number | null
    variant: string | null
    total_eur: number | null
    shipping_known: boolean
    currency_converted: boolean
  }
  match?: { group_id: string; confidence: number }
}

type DeepLink = {
  id: string
  retailer: string
  country: string
  url: string
  label: string
}

type SourceStatus = {
  source: string
  ok: boolean
  count: number
  error: string | null
}

type PricePoint = { price: number; currency: string; checked_at: string }

type WatchlistItem = {
  id: string
  title: string
  target_price: number
  retailer?: string
  currency?: string
  last_status?: string | null
  last_price?: number | null
  last_currency?: string | null
  last_retailer?: string | null
  last_url?: string | null
  last_checked_at?: string | null
  next_check_at?: string
  history?: PricePoint[]
}

type Suggestion = {
  title: string
  retailer: string
  price: number
  currency: string
  url: string
  why: string[]
}

type InventoryItem = {
  id: string
  title: string
  quantity: number
  replenishment_days: number
  approved?: boolean
  days_until_due?: number
  needs_replenishment?: boolean
  last_checked_at?: string | null
  suggestion?: Suggestion | null
}

type AppNotification = {
  id: number
  kind: string
  title: string
  message: string
  url: string | null
  created_at: string
  read: boolean
  channels: Record<string, string>
}

type AgentInfo = { id: string; name: string; state: string; detail: string }

// Empty by default: requests go to /api on the same origin and Vite proxies them to FastAPI.
const API_URL = import.meta.env.VITE_API_URL || ''

const SOURCE_LABELS: Record<string, string> = {
  'demo-catalog': 'Demo catalog',
  flipkart: 'Flipkart',
  'amazon-in': 'Amazon.in',
  'webscraper-test-store': 'Test store',
}

const SITES_KEY = 'shopsphere.sites'
const MAX_SITES = 5

function loadSites(): string[] {
  try {
    const saved = JSON.parse(localStorage.getItem(SITES_KEY) ?? '[]')
    return Array.isArray(saved) ? saved.filter((item) => typeof item === 'string').slice(0, MAX_SITES) : []
  } catch {
    return []
  }
}

function normalizeSite(raw: string): string | null {
  const value = raw.trim()
  if (!value) return null
  const withScheme = /^[a-z][a-z0-9+.-]*:\/\//i.test(value) ? value : `https://${value}`
  try {
    const url = new URL(withScheme.replace('{query}', 'x'))
    return url.protocol === 'http:' || url.protocol === 'https:' ? withScheme : null
  } catch {
    return null
  }
}

function siteLabel(site: string) {
  try {
    return new URL(site.replace('{query}', 'x')).hostname.replace(/^www\./, '')
  } catch {
    return site
  }
}

function timeAgo(iso?: string | null) {
  if (!iso) return 'never'
  const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (seconds < 60) return 'just now'
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`
  return `${Math.floor(seconds / 86400)} d ago`
}

function timeUntil(iso?: string | null) {
  if (!iso) return '—'
  const seconds = (new Date(iso).getTime() - Date.now()) / 1000
  if (seconds <= 60) return 'any moment'
  if (seconds < 3600) return `in ${Math.round(seconds / 60)} min`
  if (seconds < 86400) return `in ${Math.round(seconds / 3600)} h`
  return `in ${Math.round(seconds / 86400)} d`
}

const WATCH_STATUS: Record<string, { label: string; tone: string }> = {
  below_target: { label: 'Below your target', tone: 'good' },
  checked: { label: 'Watching', tone: 'neutral' },
  no_match: { label: 'Not listed right now', tone: 'warn' },
  source_error: { label: 'Stores unreachable', tone: 'warn' },
  error: { label: 'Check failed', tone: 'warn' },
}

function Sparkline({ points }: { points: number[] }) {
  if (points.length < 2) return <span className="spark-empty">Collecting price history…</span>
  const min = Math.min(...points)
  const max = Math.max(...points)
  const span = max - min || 1
  const path = points
    .map((value, index) => `${(index / (points.length - 1)) * 100},${28 - ((value - min) / span) * 24}`)
    .join(' ')
  return (
    <svg className="sparkline" viewBox="0 0 100 32" preserveAspectRatio="none" role="img" aria-label="Price history">
      <polyline points={path} fill="none" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function Reveal({
  as: Tag = 'div',
  className = '',
  delay = 0,
  label,
  children,
}: {
  as?: 'div' | 'section'
  className?: string
  delay?: number
  label?: string
  children: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [shown, setShown] = useState(false)

  useEffect(() => {
    const node = ref.current
    if (!node) return
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setShown(true)
          observer.disconnect()
        }
      },
      { threshold: 0.1 },
    )
    observer.observe(node)
    return () => observer.disconnect()
  }, [])

  return (
    <Tag
      ref={ref}
      aria-label={label}
      className={`reveal${shown ? ' in' : ''} ${className}`.trim()}
      style={{ transitionDelay: `${delay}ms` }}
    >
      {children}
    </Tag>
  )
}

function formatMoney(amount: number, currency: string) {
  return new Intl.NumberFormat(currency === 'INR' ? 'en-IN' : 'en-IE', {
    style: 'currency',
    currency,
    maximumFractionDigits: currency === 'INR' ? 0 : 2,
  }).format(amount)
}

function App() {
  const [query, setQuery] = useState('Samsung 55-inch 4K TV')
  const [maxPrice, setMaxPrice] = useState('600')
  const [products, setProducts] = useState<Product[]>([])
  const [deepLinks, setDeepLinks] = useState<DeepLink[]>([])
  const [sourceIssues, setSourceIssues] = useState<SourceStatus[]>([])
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([])
  const [inventory, setInventory] = useState<InventoryItem[]>([])
  const [agents, setAgents] = useState<AgentInfo[]>([])
  const [notifications, setNotifications] = useState<AppNotification[]>([])
  const [unread, setUnread] = useState(0)
  const [summary, setSummary] = useState<string | null>(null)
  const [monitorBusy, setMonitorBusy] = useState('')
  const [activeView, setActiveView] = useState<'search' | 'watchlist' | 'inventory' | 'alerts'>('search')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [peerApproved, setPeerApproved] = useState(false)
  const [peerError, setPeerError] = useState('')
  const [sites, setSites] = useState<string[]>(loadSites)
  const [sitesOpen, setSitesOpen] = useState(false)
  const [siteInput, setSiteInput] = useState('')
  const [siteError, setSiteError] = useState('')

  useEffect(() => {
    void refreshLists()
    // The Price Monitor works on the server; poll so alerts and checks show up while this page is open.
    const timer = window.setInterval(() => void refreshLists(), 30000)
    return () => window.clearInterval(timer)
  }, [])

  async function refreshLists() {
    try {
      const [watchResponse, inventoryResponse, agentResponse, noteResponse] = await Promise.all([
        fetch(`${API_URL}/api/watchlist`),
        fetch(`${API_URL}/api/inventory`),
        fetch(`${API_URL}/api/agents`),
        fetch(`${API_URL}/api/notifications`),
      ])
      if (watchResponse.ok) setWatchlist((await watchResponse.json()).items)
      if (inventoryResponse.ok) setInventory((await inventoryResponse.json()).items)
      if (agentResponse.ok) setAgents((await agentResponse.json()).agents)
      if (noteResponse.ok) {
        const body = await noteResponse.json()
        setNotifications(body.items)
        setUnread(body.unread)
      }
    } catch {
      setError('Start the API server to enable live shopping actions.')
    }
  }

  useEffect(() => {
    localStorage.setItem(SITES_KEY, JSON.stringify(sites))
  }, [sites])

  function addSite(event: FormEvent) {
    event.preventDefault()
    const site = normalizeSite(siteInput)
    if (!site) {
      setSiteError('Enter a valid website address, e.g. shop.example.com')
    } else if (sites.includes(site)) {
      setSiteError('That website is already in your list.')
    } else if (sites.length >= MAX_SITES) {
      setSiteError(`You can add up to ${MAX_SITES} websites.`)
    } else {
      setSites([...sites, site])
      setSiteInput('')
      setSiteError('')
    }
  }

  async function runSearch(event?: FormEvent) {
    event?.preventDefault()
    setLoading(true)
    setError('')
    try {
      const params = new URLSearchParams({ query, live: 'true', sources: 'flipkart,webscraper-test-store' })
      if (maxPrice) params.set('max_price', maxPrice)
      sites.forEach((site) => params.append('site', site))
      const response = await fetch(`${API_URL}/api/search?${params}`)
      if (!response.ok) {
        const body = await response.json().catch(() => null)
        throw new Error(typeof body?.detail === 'string' ? body.detail : 'Search could not be completed')
      }
      const data = await response.json()
      setProducts(data.results)
      setSummary(data.summary ?? null)
      setDeepLinks(data.deep_links ?? [])
      setSourceIssues((data.sources ?? []).filter((source: SourceStatus) => !source.ok))
    } catch (err) {
      setError(err instanceof TypeError ? 'The API is unavailable. Start FastAPI on port 8000.' : (err as Error).message)
    } finally {
      setLoading(false)
    }
  }

  async function addWatchlist(product: Product) {
    // The max-price field is in euros, so it only caps euro-priced offers.
    const targetPrice = product.currency === 'EUR' ? Math.min(product.total, Number(maxPrice) || product.total) : product.total
    const response = await fetch(`${API_URL}/api/watchlist`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        id: product.id,
        title: product.title,
        target_price: targetPrice,
        retailer: product.retailer,
        currency: product.currency,
        query: product.title,
        brand: product.normalized?.brand,
        model: product.normalized?.model,
      }),
    })
    if (response.ok) await refreshLists()
    else setError('This product could not be added to your watchlist.')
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

  async function post(path: string, body?: unknown) {
    return fetch(`${API_URL}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  }

  async function runAction(key: string, action: () => Promise<Response>) {
    setMonitorBusy(key)
    setError('')
    try {
      const response = await action()
      if (!response.ok) {
        const body = await response.json().catch(() => null)
        setError(typeof body?.detail === 'string' ? body.detail : 'That action could not be completed.')
      }
      await refreshLists()
    } catch {
      setError('The API is unavailable. Start FastAPI on port 8000.')
    } finally {
      setMonitorBusy('')
    }
  }

  async function markAllRead() {
    await post('/api/notifications/read-all')
    await refreshLists()
  }

  async function markRead(id: number) {
    await post(`/api/notifications/${id}/read`)
    await refreshLists()
  }

  async function approvePeer() {
    setPeerError('')
    try {
      const response = await fetch(`${API_URL}/api/peer-consent`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ origin: `${window.location.origin}/peer-demo` }),
      })
      if (response.ok) setPeerApproved(true)
      else setPeerError('The peer network could not be approved. Peers must use localhost or HTTPS.')
    } catch {
      setPeerError('The API is unavailable. Start FastAPI on port 8000.')
    }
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
          <button className={activeView === 'alerts' ? 'nav-active' : ''} onClick={() => setActiveView('alerts')}>
            Alerts {unread > 0 && <span className="count">{unread}</span>}
          </button>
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

              <div className="site-adder">
                <button type="button" className="site-toggle" aria-expanded={sitesOpen} onClick={() => setSitesOpen((open) => !open)}>
                  <span aria-hidden="true">{sitesOpen ? '−' : '+'}</span> Search your own websites
                  {sites.length > 0 && <span className="count">{sites.length}</span>}
                </button>
                {sitesOpen && (
                  <div className="site-panel">
                    <form className="site-form" onSubmit={addSite}>
                      <input
                        value={siteInput}
                        onChange={(event) => setSiteInput(event.target.value)}
                        placeholder="shop.example.com"
                        aria-label="Website address"
                        inputMode="url"
                        autoCapitalize="none"
                        spellCheck={false}
                      />
                      <button type="submit">Add</button>
                    </form>
                    <p className="site-hint">
                      Enter a store's website address. We'll find its search and look for your product there.
                      Works with stores that publish product data (schema.org / JSON-LD). Up to {MAX_SITES} sites; public websites only.
                    </p>
                    {siteError && <p className="site-error" role="alert">{siteError}</p>}
                    {sites.length > 0 && (
                      <ul className="site-chips">
                        {sites.map((site) => (
                          <li key={site} title={site}>
                            <span>{siteLabel(site)}</span>
                            <button type="button" aria-label={`Remove ${siteLabel(site)}`} onClick={() => setSites(sites.filter((item) => item !== site))}>×</button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </div>
            </section>

            {error && <div className="notice error">{error}</div>}
            {sourceIssues.map((issue) => (
              <div className="notice error" key={issue.source}>
                {SOURCE_LABELS[issue.source] ?? issue.source} could not be searched live: {issue.error}.{issue.source in SOURCE_LABELS ? ' Use the “Also search on” link below instead.' : ''}
              </div>
            ))}

            <Reveal as="section" className="agent-strip" label="Active agent network">
              {(agents.length > 0
                ? agents
                : ['Shopping Orchestrator', 'Retailer Connectors', 'Product Matching', 'Transparent Ranking'].map((name, index) => ({
                    id: name,
                    name,
                    state: 'active',
                    detail: index === 3 ? 'Scored · explained' : 'Active',
                  }))
              ).map((agent, index) => (
                <div key={agent.id} className={`agent agent-${agent.state}`}>
                  <span>{index + 1}</span>
                  <div><b>{agent.name}</b><small>{agent.detail}</small></div>
                </div>
              ))}
            </Reveal>

            {loading && products.length === 0 && (
              <section className="results" aria-busy="true" aria-label="Searching">
                <div className="product-grid">
                  {[0, 1, 2, 3, 4, 5].map((slot) => <div className="skeleton-card" key={slot} />)}
                </div>
              </section>
            )}

            {products.length > 0 && (
              <Reveal as="section" className={`results${loading ? ' is-loading' : ''}`}>
                <div className="section-heading">
                  <div><small>CATALOG + LIVE STORE RESULTS</small><h2>Best matches for you</h2></div>
                  <button onClick={addInventory}>+ Save this search</button>
                </div>
                {summary && (
                  <div className="summary-card">
                    <span className="summary-badge">Ranking Agent</span>
                    <p>{summary}</p>
                  </div>
                )}
                <div className="product-grid">
                  {products.map((product, index) => (
                    <Reveal key={product.id} delay={(index % 3) * 90}>
                    <article className="product-card">
                      {index === 0 && <div className="best">Best match</div>}
                      {product.score !== undefined && <div className="score" title="Transparent ranking score (0–100)">{Math.round(product.score)}</div>}
                      <div className="product-image">{product.image ? <img src={product.image} alt="" /> : <div className="product-placeholder"><span>{product.category || 'Product'}</span></div>}<span>{SOURCE_LABELS[product.source] ?? product.source}</span></div>
                      <div className="product-body">
                        <small>{product.retailer}</small>
                        <h3>{product.title}</h3>
                        {product.normalized && (
                          <div className="chips">
                            {product.normalized.model && <span>{product.normalized.model}</span>}
                            {product.normalized.size_inch && <span>{product.normalized.size_inch}″</span>}
                            {product.normalized.variant && <span>{product.normalized.variant}</span>}
                            {!product.normalized.shipping_known && <span className="chip-warn">Delivery not shown</span>}
                          </div>
                        )}
                        <div className="price-row"><div><strong>{formatMoney(product.total, product.currency)}</strong><span>
                          {product.normalized?.currency_converted && product.normalized.total_eur !== null
                            ? `≈ ${formatMoney(product.normalized.total_eur, 'EUR')} · `
                            : ''}
                          {product.source === 'demo-catalog' ? `incl. ${formatMoney(product.shipping, product.currency)} delivery` : 'Price shown by retailer'}
                        </span></div><span className="stock">{product.availability}</span></div>
                        <div className="card-actions">
                          <a href={product.url} target="_blank" rel="noreferrer">View offer</a>
                          <button onClick={() => addWatchlist(product)} aria-label={`Add ${product.title} to watchlist`}>♡</button>
                        </div>
                        {product.explanation && product.explanation.length > 0 && (
                          <details className="why">
                            <summary>Why #{product.rank}?</summary>
                            <ul>{product.explanation.map((line) => <li key={line}>{line}</li>)}</ul>
                            {product.score_breakdown && (
                              <div className="breakdown">
                                {Object.entries(product.score_breakdown).map(([name, value]) => (
                                  <div key={name}><span>{name}</span><i style={{ width: `${Math.min(100, value * 2.2)}%` }} /><b>{value}</b></div>
                                ))}
                              </div>
                            )}
                          </details>
                        )}
                        <div className="retrieved">Retrieved {new Date(product.retrieved_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</div>
                      </div>
                    </article>
                    </Reveal>
                  ))}
                </div>
              </Reveal>
            )}

            {deepLinks.length > 0 && (
              <Reveal as="section" className="deep-links" label="Search other stores">
                <div className="section-heading">
                  <div><small>WEB SEARCH AGENTS</small><h2>Also search on</h2></div>
                </div>
                <div className="deep-link-grid">
                  {deepLinks.map((link) => (
                    <a className="deep-link-card" key={link.id} href={link.url} target="_blank" rel="noreferrer">
                      <span className="deep-link-retailer">{link.retailer}</span>
                      <span>{link.label}</span>
                      <small>Opens the retailer's own results · prices in INR · nothing is scraped</small>
                    </a>
                  ))}
                </div>
              </Reveal>
            )}

            <Reveal as="section" className="peer-card">
              <div><small>CROSS-SITE AGENT</small><h2>{peerApproved ? 'Peer network approved' : 'Explore an independent peer network'}</h2><p>{peerApproved ? 'This demo peer may now exchange non-sensitive shopping context.' : 'Preview a compatible retailer agent before sharing any preferences.'}</p>{peerError && <p className="peer-error" role="alert">{peerError}</p>}</div>
              <button onClick={approvePeer} disabled={peerApproved}>{peerApproved ? 'Approved ✓' : 'Review & approve'}</button>
            </Reveal>
          </>
        )}

        {activeView === 'watchlist' && (
          <section className="simple-view">
            <small>PRICE WATCHLIST</small><h1>Never miss the right price.</h1>
            <div className="agent-banner">
              <div>
                <b>Price Monitor</b>
                <p>Checks run on the server, so they continue when this page is closed. You'll get one alert per price drop — repeats are suppressed.</p>
              </div>
              <button disabled={monitorBusy === 'all' || watchlist.length === 0} onClick={() => runAction('all', () => post('/api/monitor/run'))}>
                {monitorBusy === 'all' ? 'Checking…' : 'Check all now'}
              </button>
            </div>
            {error && <div className="notice error">{error}</div>}
            {watchlist.length === 0 ? <div className="empty">No watched products yet. Tap ♡ on a result in Discover.</div> : (
              <div className="list-stack">{watchlist.map((item) => {
                const currency = item.currency ?? 'EUR'
                const status = WATCH_STATUS[item.last_status ?? ''] ?? { label: 'Waiting for first check', tone: 'neutral' }
                return (
                  <article key={item.id} className="watch-row">
                    <div className="row-main">
                      <b>{item.title}</b>
                      <small>
                        Alert at {formatMoney(item.target_price, currency)}
                        {item.last_price != null && <> · now <strong>{formatMoney(item.last_price, item.last_currency ?? currency)}</strong>{item.last_retailer && <> at {item.last_retailer}</>}</>}
                      </small>
                      <small>Checked {timeAgo(item.last_checked_at)} · next {timeUntil(item.next_check_at)}</small>
                    </div>
                    <Sparkline points={(item.history ?? []).map((point) => point.price)} />
                    <span className={`status-pill ${status.tone}`}>{status.label}</span>
                    <div className="row-actions">
                      {item.last_url && <a href={item.last_url} target="_blank" rel="noreferrer">View offer</a>}
                      <button disabled={monitorBusy === item.id} onClick={() => runAction(item.id, () => post(`/api/watchlist/${item.id}/check`))}>
                        {monitorBusy === item.id ? 'Checking…' : 'Check now'}
                      </button>
                      <button className="danger" onClick={() => removeWatchlist(item.id)}>Remove</button>
                    </div>
                  </article>
                )
              })}</div>
            )}
          </section>
        )}

        {activeView === 'inventory' && (
          <section className="simple-view">
            <small>SMART INVENTORY</small><h1>Keep recurring needs in reach.</h1>
            <div className="agent-banner">
              <div>
                <b>Inventory Agent</b>
                <p>Only items you approve are checked. It tracks when you'll run out, finds the best offer, and alerts you — it never buys anything.</p>
              </div>
            </div>
            {error && <div className="notice error">{error}</div>}
            {inventory.length === 0 ? <div className="empty">No inventory items yet. Save a search from Discover to add one.</div> : (
              <div className="list-stack">{inventory.map((item) => (
                <article key={item.id} className="inventory-row">
                  <div className="row-main">
                    <b>{item.title}</b>
                    <small>
                      Quantity {item.quantity} · every {item.replenishment_days} days ·{' '}
                      {item.needs_replenishment ? <strong className="due">Restock due</strong> : `due in ${Math.max(0, Math.ceil(item.days_until_due ?? 0))} d`}
                    </small>
                    {item.approved && <small>Last checked {timeAgo(item.last_checked_at)}</small>}
                    {item.suggestion && (
                      <small className="suggestion">
                        Best offer: <a href={item.suggestion.url} target="_blank" rel="noreferrer">{item.suggestion.title.slice(0, 60)}</a> — <strong>{formatMoney(item.suggestion.price, item.suggestion.currency)}</strong> at {item.suggestion.retailer}
                      </small>
                    )}
                  </div>
                  <label className="switch" title="Allow the Inventory Agent to check prices for this item">
                    <input
                      type="checkbox"
                      checked={!!item.approved}
                      onChange={(event) => runAction(item.id, () => post(`/api/inventory/${item.id}/approval`, { approved: event.target.checked }))}
                    />
                    <span aria-hidden="true" />
                    <em>{item.approved ? 'Approved' : 'Approve'}</em>
                  </label>
                  <div className="row-actions">
                    {item.approved && (
                      <button disabled={monitorBusy === item.id} onClick={() => runAction(item.id, () => post(`/api/inventory/${item.id}/check`))}>
                        {monitorBusy === item.id ? 'Checking…' : 'Check now'}
                      </button>
                    )}
                    <button onClick={() => runAction(item.id, () => post(`/api/inventory/${item.id}/replenished`))}>Mark restocked</button>
                    <button className="danger" onClick={() => removeInventory(item.id)}>Remove</button>
                  </div>
                </article>
              ))}</div>
            )}
          </section>
        )}

        {activeView === 'alerts' && (
          <section className="simple-view">
            <small>NOTIFICATION AGENT</small><h1>Alerts, without the noise.</h1>
            <div className="agent-banner">
              <div>
                <b>Threshold alerts with deduplication</b>
                <p>You're alerted when a price reaches your target, then again only if it drops further (or as a daily reminder).</p>
              </div>
              <button disabled={unread === 0} onClick={markAllRead}>Mark all read</button>
            </div>
            {notifications.length === 0 ? <div className="empty">No alerts yet. Watch a product and the Price Monitor will tell you when it hits your price.</div> : (
              <div className="list-stack">{notifications.map((note) => (
                <article key={note.id} className={`alert-row${note.read ? '' : ' unread'}`}>
                  <span className="dot" aria-hidden="true" />
                  <div className="row-main">
                    <b>{note.title}</b>
                    <small>{note.message}</small>
                    <small>{timeAgo(note.created_at)} · {Object.entries(note.channels).map(([name, state]) => `${name.replace('_', '-')}: ${state}`).join(' · ')}</small>
                  </div>
                  <div className="row-actions">
                    {note.url && <a href={note.url} target="_blank" rel="noreferrer">View offer</a>}
                    {!note.read && <button onClick={() => markRead(note.id)}>Mark read</button>}
                  </div>
                </article>
              ))}</div>
            )}
          </section>
        )}
      </main>
    </div>
  )
}

export default App
