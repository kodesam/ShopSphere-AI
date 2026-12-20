// Runs on Amazon / Flipkart pages. It reads the product on screen locally and only contacts
// ShopSphere (via the background worker) when the user clicks a button.

const CURRENCY_BY_SYMBOL = { '₹': 'INR', $: 'USD', '£': 'GBP', '€': 'EUR' }

function parsePrice(text) {
  const match = String(text).match(/\d[\d.,\s]*/)
  if (!match) return null
  let value = match[0].replace(/\s/g, '')
  const lastComma = value.lastIndexOf(',')
  const lastDot = value.lastIndexOf('.')
  if (lastComma > lastDot && value.length - lastComma - 1 <= 2) {
    value = value.replace(/\./g, '').replace(',', '.') // European decimal comma
  } else {
    value = value.replace(/,/g, '')
  }
  const number = parseFloat(value)
  return Number.isFinite(number) && number > 0 ? number : null
}

function currencyFrom(text, fallback) {
  const symbol = Object.keys(CURRENCY_BY_SYMBOL).find((s) => String(text).includes(s))
  if (symbol) return CURRENCY_BY_SYMBOL[symbol]
  const code = String(text).match(/\b(INR|USD|EUR|GBP)\b/)
  return code ? code[1] : fallback
}

const host = location.hostname
const SITE = host.includes('amazon')
  ? { retailer: host.endsWith('.in') ? 'Amazon.in' : 'Amazon', fallbackCurrency: host.endsWith('.in') ? 'INR' : 'USD' }
  : { retailer: 'Flipkart', fallbackCurrency: 'INR' }

function isProductPage() {
  return host.includes('amazon')
    ? /\/(dp|gp\/product)\/[A-Z0-9]{10}/i.test(location.pathname)
    : /\/p\/itm/i.test(location.pathname)
}

function fromJsonLd() {
  for (const script of document.querySelectorAll('script[type="application/ld+json"]')) {
    let data
    try {
      data = JSON.parse(script.textContent || '')
    } catch {
      continue
    }
    const stack = [data]
    while (stack.length) {
      const node = stack.pop()
      if (Array.isArray(node)) stack.push(...node)
      else if (node && typeof node === 'object') {
        const types = [].concat(node['@type'] || [])
        if (types.includes('Product') && node.name) {
          const offer = [].concat(node.offers || [])[0] || {}
          const price = parsePrice(offer.price ?? offer.lowPrice ?? '')
          if (price) {
            return {
              title: String(node.name),
              price,
              currency: String(offer.priceCurrency || SITE.fallbackCurrency).toUpperCase(),
              image: [].concat(node.image || [])[0] || '',
            }
          }
        }
        stack.push(...Object.values(node).filter((v) => v && typeof v === 'object'))
      }
    }
  }
  return null
}

function fromAmazonPage() {
  const title = document.querySelector('#productTitle')?.textContent?.trim()
  const priceEl = document.querySelector(
    '#corePrice_feature_div .a-price:not(.a-text-price) .a-offscreen, #corePriceDisplay_desktop_feature_div .a-price .a-offscreen, .a-price .a-offscreen',
  )
  const text = priceEl?.textContent || ''
  const price = parsePrice(text)
  if (!title || !price) return null
  return { title, price, currency: currencyFrom(text, SITE.fallbackCurrency), image: document.querySelector('#landingImage')?.src || '' }
}

function fromFlipkartPage() {
  const title = document.querySelector('h1')?.textContent?.trim()
  if (!title) return null
  for (const el of document.querySelectorAll('div, span')) {
    if (el.children.length === 0 && /^₹\s?[\d,]+$/.test(el.textContent.trim())) {
      return { title, price: parsePrice(el.textContent), currency: 'INR', image: '' }
    }
  }
  return null
}

function fromMetaTags() {
  const meta = (name) =>
    document.querySelector(`meta[property="${name}"], meta[name="${name}"]`)?.getAttribute('content') || ''
  const price = parsePrice(meta('product:price:amount') || meta('og:price:amount'))
  const title = meta('og:title') || document.title
  if (!price || !title) return null
  return { title, price, currency: (meta('product:price:currency') || meta('og:price:currency') || SITE.fallbackCurrency).toUpperCase(), image: meta('og:image') }
}

function extractProduct() {
  if (!isProductPage()) return null
  const found = fromJsonLd() || (host.includes('amazon') ? fromAmazonPage() : fromFlipkartPage()) || fromMetaTags()
  if (!found) return null
  return {
    ...found,
    title: found.title.replace(/\s+/g, ' ').trim().slice(0, 300),
    url: location.origin + location.pathname,
    retailer: SITE.retailer,
  }
}

function formatMoney(amount, currency) {
  try {
    return new Intl.NumberFormat(currency === 'INR' ? 'en-IN' : undefined, {
      style: 'currency',
      currency,
      maximumFractionDigits: currency === 'INR' ? 0 : 2,
    }).format(amount)
  } catch {
    return `${currency} ${amount}`
  }
}

function safeHref(value) {
  try {
    const url = new URL(value)
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : null
  } catch {
    return null
  }
}

const STYLE = `
  :host { all: initial; }
  * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", Inter, Arial, sans-serif; }
  .root { position: fixed; right: 20px; bottom: 20px; z-index: 2147483647; color: #1d1d1f; }
  .pill { display: inline-flex; align-items: center; gap: 8px; padding: 11px 18px; border: 0; border-radius: 980px; background: #0071e3; color: #fff; font-size: 14px; font-weight: 600; cursor: pointer; box-shadow: 0 10px 30px -8px rgba(0,113,227,.7); transition: transform .25s, background .25s; }
  .pill:hover { background: #0077ed; transform: translateY(-2px); }
  .panel { width: 340px; max-height: 70vh; overflow: auto; padding: 18px; border-radius: 22px; background: rgba(255,255,255,.92); backdrop-filter: saturate(180%) blur(24px); box-shadow: 0 30px 80px -20px rgba(0,0,0,.45), 0 0 0 1px rgba(0,0,0,.08); }
  .head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
  .brand { font-size: 13px; font-weight: 700; letter-spacing: -.01em; }
  .brand b { color: #0071e3; }
  .close { border: 0; background: rgba(0,0,0,.07); width: 24px; height: 24px; border-radius: 50%; cursor: pointer; font-size: 14px; line-height: 1; }
  .title { margin: 0; font-size: 14px; font-weight: 600; line-height: 1.3; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .price { margin: 6px 0 14px; font-size: 26px; font-weight: 700; letter-spacing: -.03em; }
  .row { display: flex; gap: 8px; }
  .btn { flex: 1; padding: 10px 14px; border: 0; border-radius: 980px; font-size: 14px; font-weight: 600; cursor: pointer; }
  .btn.primary { background: #0071e3; color: #fff; }
  .btn.secondary { background: rgba(0,0,0,.07); color: #1d1d1f; }
  .btn:disabled { opacity: .6; cursor: progress; }
  .note { margin: 12px 0 0; font-size: 11.5px; color: #6e6e73; line-height: 1.4; }
  .error { margin: 12px 0 0; padding: 10px 12px; border-radius: 12px; background: #fff2f0; color: #a8210f; font-size: 12.5px; }
  .ok { margin: 12px 0 0; padding: 10px 12px; border-radius: 12px; background: rgba(52,199,89,.14); color: #1e7a37; font-size: 12.5px; }
  h4 { margin: 16px 0 8px; font-size: 12px; letter-spacing: .06em; text-transform: uppercase; color: #6e6e73; }
  .offer { display: block; padding: 10px 12px; margin-bottom: 8px; border-radius: 14px; background: #f5f5f7; color: inherit; text-decoration: none; transition: background .2s; }
  .offer:hover { background: #ebebef; }
  .offer small { display: block; color: #6e6e73; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: .04em; }
  .offer span { display: block; font-size: 13px; line-height: 1.3; margin: 2px 0; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .offer strong { font-size: 16px; letter-spacing: -.02em; }
  .links a { display: inline-block; margin: 0 10px 6px 0; font-size: 13px; color: #0071e3; text-decoration: none; }
  @media (prefers-color-scheme: dark) {
    .root { color: #f5f5f7; }
    .panel { background: rgba(28,28,30,.92); box-shadow: 0 30px 80px -20px rgba(0,0,0,.8), 0 0 0 1px rgba(255,255,255,.12); }
    .close, .btn.secondary { background: rgba(255,255,255,.14); color: #f5f5f7; }
    .offer { background: #2c2c2e; } .offer:hover { background: #3a3a3c; }
    .error { background: #3a1512; color: #ffb4aa; }
  }
`

function el(tag, className, text) {
  const node = document.createElement(tag)
  if (className) node.className = className
  if (text !== undefined) node.textContent = text
  return node
}

function mountWidget(product) {
  const hostNode = document.createElement('div')
  hostNode.id = 'shopsphere-companion'
  const shadow = hostNode.attachShadow({ mode: 'closed' })
  shadow.appendChild(Object.assign(document.createElement('style'), { textContent: STYLE }))
  const root = el('div', 'root')
  shadow.appendChild(root)
  document.documentElement.appendChild(hostNode)

  let open = false
  let output = el('div')

  function render() {
    root.replaceChildren()
    if (!open) {
      const pill = el('button', 'pill', `ShopSphere · ${formatMoney(product.price, product.currency)}`)
      pill.title = 'Compare this product'
      pill.addEventListener('click', () => {
        open = true
        render()
      })
      root.appendChild(pill)
      return
    }

    const panel = el('div', 'panel')
    const head = el('div', 'head')
    const brand = el('div', 'brand')
    brand.append('ShopSphere ', Object.assign(el('b'), { textContent: 'AI' }))
    const close = el('button', 'close', '×')
    close.setAttribute('aria-label', 'Close')
    close.addEventListener('click', () => {
      open = false
      render()
    })
    head.append(brand, close)

    const compareBtn = el('button', 'btn primary', 'Compare prices')
    const saveBtn = el('button', 'btn secondary', 'Save this price')
    const actions = el('div', 'row')
    actions.append(compareBtn, saveBtn)

    async function run(type, button, busyLabel, onData) {
      const label = button.textContent
      compareBtn.disabled = saveBtn.disabled = true
      button.textContent = busyLabel
      const response = await chrome.runtime.sendMessage({ type, product }).catch((error) => ({ ok: false, error: error.message }))
      compareBtn.disabled = saveBtn.disabled = false
      button.textContent = label
      output.replaceChildren()
      if (!response?.ok) output.appendChild(el('div', 'error', response?.error || 'Something went wrong.'))
      else onData(response.data)
    }

    compareBtn.addEventListener('click', () =>
      run('compare', compareBtn, 'Comparing…', (data) => {
        const offers = data.results.slice(0, 6)
        if (offers.length === 0) output.appendChild(el('div', 'note', `No matches found for “${data.query}”.`))
        else output.appendChild(el('h4', '', 'Other offers'))
        for (const offer of offers) {
          const href = safeHref(offer.url)
          const card = el(href ? 'a' : 'div', 'offer')
          if (href) Object.assign(card, { href, target: '_blank', rel: 'noopener noreferrer' })
          card.append(el('small', '', offer.retailer), el('span', '', offer.title), el('strong', '', formatMoney(offer.total, offer.currency)))
          output.appendChild(card)
        }
        const links = (data.deepLinks || []).filter((l) => !l.retailer.toLowerCase().startsWith(SITE.retailer.toLowerCase().slice(0, 6)))
        if (links.length) {
          output.appendChild(el('h4', '', 'Also search on'))
          const wrap = el('div', 'links')
          for (const link of links) {
            const href = safeHref(link.url)
            if (href) wrap.appendChild(Object.assign(el('a', '', link.retailer), { href, target: '_blank', rel: 'noopener noreferrer' }))
          }
          output.appendChild(wrap)
        }
      }),
    )

    saveBtn.addEventListener('click', () =>
      run('savePrice', saveBtn, 'Saving…', (history) => {
        const parts = [`Saved. Seen ${history.count} time${history.count === 1 ? '' : 's'}`]
        if (history.count > 1) parts.push(`lowest ${formatMoney(history.min, product.currency)}`, `highest ${formatMoney(history.max, product.currency)}`)
        output.appendChild(el('div', 'ok', parts.join(' · ')))
      }),
    )

    panel.append(
      head,
      el('p', 'title', product.title),
      el('div', 'price', formatMoney(product.price, product.currency)),
      actions,
      output,
      el('p', 'note', 'Nothing is sent to ShopSphere until you click a button.'),
    )
    root.appendChild(panel)
  }

  render()
}

// Prices on these sites can render late, so retry for a few seconds.
let attempts = 0
const timer = setInterval(() => {
  attempts += 1
  const product = extractProduct()
  if (product) {
    clearInterval(timer)
    mountWidget(product)
  } else if (attempts >= 10 || !isProductPage()) {
    clearInterval(timer)
  }
}, 1000)
