export const formatNGN = (n) =>
  new Intl.NumberFormat('en-NG', { style: 'currency', currency: 'NGN' }).format(n)

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']

// "2026-12" -> "December 2026", "2026-12-05" -> "5 Dec 2026". Split by hand: Date would shift the day by time zone.
export const formatMonth = (ym) => {
  const [y, m] = String(ym ?? '').split('-')
  return MONTHS[Number(m) - 1] ? `${MONTHS[Number(m) - 1]} ${y}` : String(ym ?? '')
}
export const formatDate = (iso) => {
  const [y, m, d] = String(iso ?? '').split('-')
  return d && MONTHS[Number(m) - 1] ? `${Number(d)} ${MONTHS[Number(m) - 1].slice(0, 3)} ${y}` : String(iso ?? '')
}

// Parse a user-typed amount ("₦1,200.50") to a Number rounded to 2dp, or null if invalid.
export function parseAmount(input) {
  if (input === null || input === undefined) return null
  const cleaned = String(input).replace(/₦|NGN/gi, '').replace(/[,\s]/g, '')
  if (cleaned === '' || !/^\d*\.?\d*$/.test(cleaned)) return null
  const n = Number(cleaned)
  if (!Number.isFinite(n) || n <= 0 || n > 1e10) return null
  return Math.round(n * 100) / 100
}

// Sum in integer kobo to avoid float drift (and string concatenation).
export const sumAmounts = (items) =>
  items.reduce((s, x) => s + Math.round(x.amount_ngn * 100), 0) / 100

// What the save left out of the totals, in words.
export function linkedText(r) {
  const parts = []
  if (r?.moved_pairs) parts.push(`${r.moved_pairs} moved between your own accounts`)
  if (r?.reversed_pairs) parts.push(`${r.reversed_pairs} reversed by the bank`)
  return parts.length ? ` Left out of your totals: ${parts.join(' and ')}.` : ''
}

// "Chrome on Windows" from the long text a browser sends about itself.
export function deviceName(ua) {
  const first = (list) => list.find(([re]) => re.test(ua || ''))?.[1]
  const browser = first([[/Edg(e|A|iOS)?\//, 'Edge'], [/OPR\/|Opera/, 'Opera'], [/SamsungBrowser/, 'Samsung Internet'], [/Firefox\/|FxiOS/, 'Firefox'], [/Chrome\/|CriOS/, 'Chrome'], [/Safari\//, 'Safari']])
  const system = first([[/Android/, 'Android'], [/iPhone/, 'iPhone'], [/iPad/, 'iPad'], [/Windows/, 'Windows'], [/Mac OS X/, 'Mac'], [/CrOS/, 'Chromebook'], [/Linux/, 'Linux']])
  if (browser && system) return `${browser} on ${system}`
  return browser || system || 'Another program'
}

/** Seconds since 1970 as "30 Dec 2026, 01:01", in the reader's own time. */
export const when = (seconds) =>
  new Date(seconds * 1000).toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })
