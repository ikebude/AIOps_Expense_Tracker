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
