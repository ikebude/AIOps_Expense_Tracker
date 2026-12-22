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

async function request(path, { method = 'GET', body, signal } = {}) {
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), 10_000)
  if (signal) signal.addEventListener('abort', () => ctrl.abort())
  const headers = { 'Content-Type': 'application/json' }
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  const ws = getWorkspaceId()
  if (token && ws) headers['X-Workspace-Id'] = ws
  let res
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: ctrl.signal,
    })
  } catch {
    throw new ApiError(0, `Cannot reach the API at ${API_BASE}`)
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
export const confirmEmail = (token) => request('/v1/auth/verify-email/confirm', { method: 'POST', body: { token } })
export const acceptInvite = (token, password) =>
  request('/v1/invites/accept', { method: 'POST', body: { token, password: password || null } })
export const createWorkspace = (name, kind = 'business') =>
  request('/v1/workspaces', { method: 'POST', body: { name, kind } })
