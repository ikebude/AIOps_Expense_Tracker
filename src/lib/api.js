export const API_BASE = (import.meta.env.VITE_API_BASE ?? 'http://localhost:8000').replace(/\/$/, '')

export class ApiError extends Error {
  constructor(status, message) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

// The sign-in session lives in sessionStorage: it ends when the tab closes and is never bundled.
const TOKEN_KEY = 'et_session'
const WS_KEY = 'et_workspace'

const store = {
  get: (k) => {
    try {
      return sessionStorage.getItem(k) || ''
    } catch {
      return ''
    }
  },
  set: (k, v) => {
    try {
      if (v) sessionStorage.setItem(k, v)
      else sessionStorage.removeItem(k)
    } catch {
      /* private mode: the session lasts until reload */
    }
  },
}

export const getToken = () => store.get(TOKEN_KEY)
export const getWorkspaceId = () => store.get(WS_KEY)
export const setSession = (token) => store.set(TOKEN_KEY, token)
export const setWorkspaceId = (id) => store.set(WS_KEY, id)
export const clearSession = () => {
  store.set(TOKEN_KEY, '')
  store.set(WS_KEY, '')
}

function detailMessage(detail, fallback) {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail) && detail[0]?.msg) return detail[0].msg
  return fallback
}

function authHeaders() {
  const headers = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  const ws = getWorkspaceId()
  if (token && ws) headers['X-Workspace-Id'] = ws
  return headers
}

async function request(path, { method = 'GET', body, signal, wait = 10_000 } = {}) {
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), wait)
  if (signal) signal.addEventListener('abort', () => ctrl.abort())
  const headers = { 'Content-Type': 'application/json', ...authHeaders() }
  let res
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: ctrl.signal,
    })
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection and try again.")
  } finally {
    clearTimeout(timer)
  }
  let data = null
  try {
    data = await res.json()
  } catch {
    data = null
  }
  if (!res.ok) {
    throw new ApiError(res.status, detailMessage(data?.detail, `Request failed (${res.status})`))
  }
  return data
}

const enc = encodeURIComponent

const qs = (params) => {
  const u = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') u.set(k, v)
  const s = u.toString()
  return s ? `?${s}` : ''
}

export const getHealth = () => request('/health')
export const getCategories = () => request('/v1/categories')
export const listExpenses = ({ month, limit = 50, offset = 0 } = {}) =>
  request(`/v1/expenses${qs({ month, limit, offset })}`)
export const createExpense = (payload) => request('/v1/expenses', { method: 'POST', body: payload })
export const categorise = (payload) => request('/v1/categorise', { method: 'POST', body: payload })
export const parseReceipt = (rawText) => request('/v1/receipt/parse', { method: 'POST', body: { raw_text: rawText } })
export const getSummary = (month) => request(`/v1/summary${qs({ month })}`)
export const getForecast = (horizon = 3) => request(`/v1/forecast${qs({ horizon_months: horizon })}`)

// Accounts
export const signup = (email, password) => request('/v1/auth/signup', { method: 'POST', body: { email, password } })
export const login = (email, password) => request('/v1/auth/login', { method: 'POST', body: { email, password } })
export const logout = () => request('/v1/auth/logout', { method: 'POST' })
export const getMe = () => request('/v1/me')
export const requestPasswordReset = (email) => request('/v1/auth/password-reset', { method: 'POST', body: { email } })
export const confirmPasswordReset = (token, password) =>
  request('/v1/auth/password-reset/confirm', { method: 'POST', body: { token, password } })
export const requestEmailCheck = () => request('/v1/auth/verify-email', { method: 'POST' })
export const confirmEmail = (token) => request('/v1/auth/verify-email/confirm', { method: 'POST', body: { token } })
export const acceptInvite = (token, password) =>
  request('/v1/invites/accept', { method: 'POST', body: { token, password: password || null } })
export const createWorkspace = (name, kind = 'business') =>
  request('/v1/workspaces', { method: 'POST', body: { name, kind } })

// Expenses and imports
export const changeCategory = (id, category) =>
  request(`/v1/expenses/${enc(id)}`, { method: 'PATCH', body: { category } })
export const deleteExpense = (id) => request(`/v1/expenses/${enc(id)}`, { method: 'DELETE' })
// Reading a long PDF takes longer than anything else the app does.
const READ_WAIT = 60_000
export const importStatement = (fileBase64, { save = false, password = '', bankHint = 'auto', mapping = null, skipSimilar = false } = {}) =>
  request('/v1/statement/import', {
    method: 'POST',
    wait: READ_WAIT,
    body: { file_base64: fileBase64, password, bank_hint: bankHint, mapping, save, skip_similar: skipSimilar },
  })
export const importAlerts = (text, { save = false, defaultDate = '', skipSimilar = true } = {}) =>
  request('/v1/alerts/import', { method: 'POST', body: { text, default_date: defaultDate, save, skip_similar: skipSimilar } })
export const sendFeedback = (kind, message, page = '') =>
  request('/v1/feedback', { method: 'POST', body: { kind, message, page } })
export const listFeedback = () => request('/v1/admin/feedback')
export const closeFeedback = (id, done) => request(`/v1/admin/feedback/${enc(id)}`, { method: 'POST', body: { done } })
// A row paired as moved between your own accounts, or as a reversal: count it again.
export const keepCounting = (id) => request(`/v1/links/${enc(id)}/keep`, { method: 'POST' })
export const getRecurring = () => request('/v1/recurring')
export const getTaxYear = (year, deductionsNgn = 0) => request(`/v1/tax-year${qs({ year, deductions_ngn: deductionsNgn || undefined })}`)

// Learning
export const listRules = () => request('/v1/rules')
export const addRule = (pattern, category) => request('/v1/rules', { method: 'POST', body: { pattern, category } })
export const deleteRule = (id) => request(`/v1/rules/${enc(id)}`, { method: 'DELETE' })
export const getLearning = () => request('/v1/learning')
export const retrainLearning = () => request('/v1/learning/retrain', { method: 'POST' })

// Money
export const listIncome = ({ month, limit = 50, offset = 0 } = {}) => request(`/v1/income${qs({ month, limit, offset })}`)
export const addIncome = (payload) => request('/v1/income', { method: 'POST', body: payload })
export const deleteIncome = (id) => request(`/v1/income/${enc(id)}`, { method: 'DELETE' })
export const getBudgets = (month) => request(`/v1/budgets${qs({ month })}`)
export const setBudget = (category, monthlyNgn) =>
  request(`/v1/budgets/${enc(category)}`, { method: 'PUT', body: { monthly_ngn: monthlyNgn } })
export const deleteBudget = (category) => request(`/v1/budgets/${enc(category)}`, { method: 'DELETE' })
export const getMonthly = (month) => request(`/v1/summary/monthly${qs({ month })}`)

// Download a CSV or Excel export. It needs the session header, so it is fetched, not linked.
export async function downloadExport(format = 'csv', month) {
  const res = await fetch(`${API_BASE}/v1/export${qs({ format, month })}`, { headers: authHeaders() })
  if (!res.ok) throw new ApiError(res.status, `Download failed (${res.status})`)
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `expenses-${month || 'all'}.${format}`
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// Everything in a workspace as one JSON file (owners only).
export async function downloadWorkspaceData(ws) {
  const res = await fetch(`${API_BASE}/v1/workspaces/${enc(ws)}/data`, { headers: authHeaders() })
  if (!res.ok) throw new ApiError(res.status, `Download failed (${res.status})`)
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = `workspace-${ws}.json`
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// Workspace settings
export const listMembers = (ws) => request(`/v1/workspaces/${enc(ws)}/members`)
export const addMember = (ws, email, role) => request(`/v1/workspaces/${enc(ws)}/members`, { method: 'POST', body: { email, role } })
export const removeMember = (ws, userId) => request(`/v1/workspaces/${enc(ws)}/members/${enc(userId)}`, { method: 'DELETE' })
export const listInvites = (ws) => request(`/v1/workspaces/${enc(ws)}/invites`)
export const cancelInvite = (ws, id) => request(`/v1/workspaces/${enc(ws)}/invites/${enc(id)}`, { method: 'DELETE' })
export const listApiKeys = (ws) => request(`/v1/workspaces/${enc(ws)}/api-keys`)
export const createApiKey = (ws, name) => request(`/v1/workspaces/${enc(ws)}/api-keys`, { method: 'POST', body: { name } })
export const revokeApiKey = (ws, id) => request(`/v1/workspaces/${enc(ws)}/api-keys/${enc(id)}`, { method: 'DELETE' })
export const renameWorkspace = (ws, name) => request(`/v1/workspaces/${enc(ws)}`, { method: 'PATCH', body: { name } })
export const closeWorkspace = (ws, confirmName) =>
  request(`/v1/workspaces/${enc(ws)}/close`, { method: 'POST', body: { confirm_name: confirmName } })
export const changePassword = (current, next) =>
  request('/v1/me/password', { method: 'POST', body: { current_password: current, new_password: next } })
export const setSummaryEmails = (on) => request('/v1/me/summary-emails', { method: 'POST', body: { on } })
export const deleteAccount = (password) =>
  request('/v1/me/delete', { method: 'POST', body: { password, confirm: 'DELETE' } })

// Billing
export const getBilling = (ws) => request(`/v1/workspaces/${enc(ws)}/billing`)
export const startCheckout = (ws, plan, months = 1) =>
  request(`/v1/workspaces/${enc(ws)}/billing/checkout`, { method: 'POST', body: { plan, months } })

// Where you're signed in
export const listSessions = () => request('/v1/me/sessions')
export const endSession = (id) => request(`/v1/me/sessions/${enc(id)}`, { method: 'DELETE' })
export const endOtherSessions = () => request('/v1/me/sessions/end-others', { method: 'POST' })

// The activity log as CSV (owners only).
export async function downloadAuditCsv(ws) {
  const res = await fetch(`${API_BASE}/v1/workspaces/${enc(ws)}/audit.csv`, { headers: authHeaders() })
  if (!res.ok) throw new ApiError(res.status, `Download failed (${res.status})`)
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = `activity-${ws}.csv`
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
export const verifyPayment = (ws, reference) =>
  request(`/v1/workspaces/${enc(ws)}/billing/verify`, { method: 'POST', body: { reference } })

// Paystack sends people back to the app with ?reference=et_... in the address. Keep the reference
// for the Billing page to check, and tidy the address so a reload doesn't check it twice.
const PAY_KEY = 'et_pay_ref'
export function takePaymentReference(loc = window.location) {
  const ref = new URLSearchParams(loc.search).get('reference') || ''
  if (!/^et_[0-9a-f]{24}$/.test(ref)) return false
  store.set(PAY_KEY, ref)
  try {
    window.history.replaceState(null, '', `${loc.pathname}#/billing`)
  } catch {
    /* ignore */
  }
  return true
}
export const pendingPaymentReference = () => store.get(PAY_KEY)
export const clearPaymentReference = () => store.set(PAY_KEY, '')
