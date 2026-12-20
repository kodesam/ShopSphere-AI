// Service worker: the only place that talks to the ShopSphere API.
// Content scripts can't call http://localhost from an https page (CORS / mixed content),
// but the service worker can because the API origin is listed in host_permissions.

const DEFAULT_API = 'http://localhost:8000'

async function apiBase() {
  const { apiBase: saved } = await chrome.storage.sync.get('apiBase')
  return (saved || DEFAULT_API).replace(/\/+$/, '')
}

// Keeps the first few meaningful words, e.g. "Samsung Galaxy M35 5G (Moonlight Blue, 6GB)..." -> "Samsung Galaxy M35 5G".
function buildQuery(title) {
  return title
    .replace(/[([{].*?[)\]}]/g, ' ')
    .replace(/[^\p{L}\p{N}\s.-]/gu, ' ')
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 5)
    .join(' ')
}

async function request(path, options) {
  const base = await apiBase()
  let response
  try {
    response = await fetch(`${base}${path}`, options)
  } catch {
    throw new Error(`Can't reach ShopSphere at ${base}. Start the backend or change the address in the extension options.`)
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(typeof body?.detail === 'string' ? body.detail : `ShopSphere returned HTTP ${response.status}`)
  }
  return response.json()
}

async function compare(product) {
  const query = buildQuery(product.title)
  if (query.length < 2) throw new Error('Could not work out what to search for from this page.')
  const params = new URLSearchParams({ query, live: 'true', sources: 'flipkart,webscraper-test-store' })
  const data = await request(`/api/search?${params}`)
  return { query, results: data.results, deepLinks: data.deep_links, sources: data.sources }
}

async function savePrice(product) {
  await request('/api/price-observations', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      url: product.url,
      title: product.title,
      price: product.price,
      currency: product.currency,
      retailer: product.retailer,
    }),
  })
  return request(`/api/price-observations?${new URLSearchParams({ url: product.url })}`)
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  const handlers = { compare, savePrice }
  const handler = handlers[message?.type]
  if (!handler) return false
  handler(message.product)
    .then((data) => sendResponse({ ok: true, data }))
    .catch((error) => sendResponse({ ok: false, error: error.message }))
  return true // keep the channel open for the async response
})
