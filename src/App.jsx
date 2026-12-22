import { useCallback, useEffect, useState } from 'react'
import './App.css'
import {
  ApiError,
  clearSession,
  getCategories,
  getForecast,
  getMe,
  getSummary,
  getToken,
  getWorkspaceId,
  listExpenses,
  logout,
  setSession,
  setWorkspaceId,
} from './lib/api'
import AuthScreen from './components/AuthScreen'
import SummaryCards from './components/SummaryCards'
import ExpenseForm from './components/ExpenseForm'
import ReceiptParser from './components/ReceiptParser'
import ExpenseList from './components/ExpenseList'
import ForecastChart from './components/ForecastChart'
import ThemeToggle from './components/ThemeToggle'
import { EmptyState, ErrorState, Skeleton } from './components/StatusStates'

const PAGE = 50

function Dashboard({ onAuthLost }) {
  const [status, setStatus] = useState('loading')
  const [error, setError] = useState('')
  const [categories, setCategories] = useState([])
  const [month, setMonth] = useState(null)
  const [summary, setSummary] = useState(null)
  const [list, setList] = useState({ items: [], total: 0 })
  const [forecast, setForecast] = useState({ data: null, error: '' })
  const [prefill, setPrefill] = useState(null)

  const loadForecast = useCallback(async () => {
    try {
      setForecast({ data: await getForecast(3), error: '' })
    } catch (e) {
      setForecast({
        data: null,
        error: e.status === 422 ? 'Need at least 3 months of history' : e.message,
      })
    }
  }, [])

  const load = useCallback(
    async (m) => {
      try {
        const [c, s, l] = await Promise.all([
          getCategories(),
          getSummary(m ?? undefined),
          listExpenses({ month: m ?? undefined, limit: PAGE }),
        ])
        setCategories(c.categories)
        setSummary(s)
        setList(l)
        setStatus('ready')
        loadForecast()
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) {
          onAuthLost()
          return
        }
        setError(e instanceof ApiError ? e.message : 'Something went wrong')
        setStatus('error')
      }
    },
    [loadForecast, onAuthLost],
  )

  useEffect(() => {
    // Deferred so the initial fetch is not a synchronous setState inside the effect body.
    const t = setTimeout(() => load(null), 0)
    return () => clearTimeout(t)
  }, [load])

  const refreshSummary = async (m) => {
    try {
      setSummary(await getSummary(m ?? undefined))
    } catch {
      /* summary refresh is best-effort; list already updated */
    }
  }

  const onCreated = (row) => {
    setList((l) => ({ items: [row, ...l.items], total: l.total + 1 }))
    refreshSummary(month)
    loadForecast()
  }

  const onMonth = async (m) => {
    setMonth(m)
    try {
      const [s, l] = await Promise.all([getSummary(m), listExpenses({ month: m, limit: PAGE })])
      setSummary(s)
      setList(l)
    } catch (e) {
      setError(e.message)
      setStatus('error')
    }
  }

  const loadMore = async () => {
    try {
      const more = await listExpenses({ month: month ?? undefined, limit: PAGE, offset: list.items.length })
      setList((l) => ({ items: [...l.items, ...more.items], total: more.total }))
    } catch (e) {
      setError(e.message)
    }
  }

  const demo = Boolean(summary?.demo_data)

  return (
    <>
      {demo && <p className="pill">Demo data (synthetic)</p>}
      {status === 'loading' && <Skeleton rows={4} label="Loading expenses" />}
      {status === 'error' && (
        <ErrorState
          message={error}
          onRetry={() => {
            setStatus('loading')
            load(month)
          }}
        />
      )}
      {status === 'ready' && (
        <main className="grid">
          <div className="col">
            <SummaryCards summary={summary} month={month} onMonth={onMonth} />
            <ExpenseForm categories={categories} prefill={prefill} onCreated={onCreated} />
            <ReceiptParser onParsed={setPrefill} />
          </div>
          <div className="col">
            {/* Forecast first: below a 50-row list it was ~6,500 px down on a phone. */}
            {forecast.data ? (
              <ForecastChart forecast={forecast.data} demo={demo} />
            ) : (
              forecast.error && (
                <section className="card">
                  <h2>Spend forecast</h2>
                  <p className="hint">{forecast.error}</p>
                </section>
              )
            )}
            {list.items.length === 0 ? (
              <section className="card">
                <EmptyState />
              </section>
            ) : (
              <ExpenseList items={list.items} total={list.total} onLoadMore={loadMore} />
            )}
          </div>
        </main>
      )}
    </>
  )
}

const pickWorkspace = (list) => {
  const saved = getWorkspaceId()
  return (list.find((w) => w.id === saved && !w.suspended) ?? list.find((w) => !w.suspended) ?? list[0])?.id ?? ''
}

export default function App() {
  // 'none': show sign-in; 'checking': a saved session is being confirmed; 'ready': signed in.
  const [auth, setAuth] = useState(() => (getToken() ? 'checking' : 'none'))
  const [authError, setAuthError] = useState('')
  const [user, setUser] = useState(null)
  const [workspaces, setWorkspaces] = useState([])
  const [wsId, setWsId] = useState('')

  const applyWorkspaces = useCallback((list) => {
    const id = pickWorkspace(list)
    setWorkspaces(list)
    setWsId(id)
    setWorkspaceId(id)
  }, [])

  const signedOut = useCallback(() => {
    clearSession()
    setUser(null)
    setWorkspaces([])
    setWsId('')
    setAuth('none')
  }, [])

  const checkSession = useCallback(async () => {
    setAuthError('')
    try {
      const me = await getMe()
      setUser(me.user)
      applyWorkspaces(me.workspaces)
      setAuth('ready')
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) signedOut()
      else setAuthError(e instanceof ApiError ? e.message : 'Something went wrong')
    }
  }, [signedOut, applyWorkspaces])

  useEffect(() => {
    if (auth !== 'checking') return undefined
    const t = setTimeout(checkSession, 0)
    return () => clearTimeout(t)
  }, [auth, checkSession])

  const onSignedIn = (token, list) => {
    setSession(token)
    applyWorkspaces(list)
    setAuth('checking')
  }

  const onSignOut = async () => {
    try {
      await logout()
    } catch {
      /* the session is dropped here either way */
    }
    signedOut()
  }

  const onWorkspace = (id) => {
    setWsId(id)
    setWorkspaceId(id)
  }

  const current = workspaces.find((w) => w.id === wsId)

  return (
    <div className="app">
      <header className="top">
        <h1>AIOps Expense Tracker</h1>
        {auth === 'ready' && (
          <div className="account">
            {workspaces.length > 1 ? (
              <label className="field inline">
                <span>Workspace</span>
                <select value={wsId} onChange={(e) => onWorkspace(e.target.value)}>
                  {workspaces.map((w) => (
                    <option key={w.id} value={w.id}>
                      {w.name}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <span className="hint">{current?.name}</span>
            )}
            <span className="hint">{user?.email}</span>
            <button type="button" onClick={onSignOut}>
              Sign out
            </button>
          </div>
        )}
        <ThemeToggle />
      </header>

      {auth === 'none' && <AuthScreen onSignedIn={onSignedIn} />}
      {auth === 'checking' &&
        (authError ? (
          <ErrorState message={authError} onRetry={checkSession} />
        ) : (
          <Skeleton rows={2} label="Signing in" />
        ))}
      {auth === 'ready' &&
        (current?.suspended ? (
          <ErrorState message="This workspace is suspended. Contact support." />
        ) : (
          <Dashboard key={wsId} onAuthLost={signedOut} />
        ))}
    </div>
  )
}
