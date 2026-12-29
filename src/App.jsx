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
  downloadExport,
  setSession,
  setWorkspaceId,
  takePaymentReference,
} from './lib/api'
import AuthScreen from './components/AuthScreen'
import Nav from './components/Nav'
import { pageFromHash } from './lib/pages'
import ImportPage from './components/ImportPage'
import BudgetsPage from './components/BudgetsPage'
import IncomePage from './components/IncomePage'
import RulesPage from './components/RulesPage'
import SettingsPage from './components/SettingsPage'
import BillingPage from './components/BillingPage'
import FeedbackPage from './components/FeedbackPage'
import PrivacyPage from './components/PrivacyPage'
import StartHere from './components/StartHere'
import SummaryCards from './components/SummaryCards'
import ExpenseForm from './components/ExpenseForm'
import ReceiptParser from './components/ReceiptParser'
import ExpenseList from './components/ExpenseList'
import ForecastChart from './components/ForecastChart'
import ThemeToggle from './components/ThemeToggle'
import { ErrorState, Skeleton } from './components/StatusStates'

const PAGE = 50

function Overview({ onAuthLost, canWrite, onCategories, onImport }) {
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
        error: e.status === 422 ? 'This shows what next month may cost once you have 3 finished months of spending.' : e.message,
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
        onCategories?.(c.categories)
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
    [loadForecast, onAuthLost, onCategories],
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

  // Read the list again rather than put the new row on top: it may belong to another month or an earlier day.
  const onCreated = async () => {
    try {
      const [s, l] = await Promise.all([
        getSummary(month ?? undefined),
        listExpenses({ month: month ?? undefined, limit: PAGE }),
      ])
      setSummary(s)
      setList(l)
    } catch (e) {
      setError(e.message)
    }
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

  const onChanged = (row) => {
    setList((l) => ({ ...l, items: l.items.map((x) => (x.id === row.id ? { ...x, ...row } : x)) }))
    refreshSummary(month)
  }

  const onDeleted = (id) => {
    setList((l) => ({ items: l.items.filter((x) => x.id !== id), total: l.total - 1 }))
    refreshSummary(month)
    loadForecast()
  }

  const download = (format) => async () => {
    try {
      await downloadExport(format, month ?? summary?.month ?? undefined)
    } catch (e) {
      setError(e.message)
    }
  }

  const demo = Boolean(summary?.demo_data)
  const empty = status === 'ready' && list.total === 0 && summary.available_months.length === 0

  return (
    <>
      {demo && <p className="pill">Demo data (synthetic)</p>}
      {empty && canWrite && <StartHere onImport={() => onImport('file')} onAlerts={() => onImport('alerts')} />}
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
            {!empty && <SummaryCards summary={summary} month={month} onMonth={onMonth} />}
            {canWrite && <ExpenseForm categories={categories} prefill={prefill} onCreated={onCreated} />}
            {canWrite && <ReceiptParser onParsed={setPrefill} />}
          </div>
          <div className="col">
            {/* Forecast first: below a 50-row list it was ~6,500 px down on a phone. */}
            {forecast.data ? (
              <ForecastChart forecast={forecast.data} demo={demo} />
            ) : (
              forecast.error && (
                <section className="card">
                  <h2>What's coming</h2>
                  <p className="hint">{forecast.error}</p>
                </section>
              )
            )}
            {list.items.length === 0 ? (
              <section className="card">
                <h2>Expenses</h2>
                <p className="empty">{empty ? 'No expenses yet. They show here, sorted into categories.' : 'Nothing in this month.'}</p>
              </section>
            ) : (
              <>
                <ExpenseList
                  items={list.items}
                  total={list.total}
                  onLoadMore={loadMore}
                  categories={categories}
                  canWrite={canWrite}
                  onChanged={onChanged}
                  onDeleted={onDeleted}
                />
                <div className="actions">
                  <button type="button" onClick={download('csv')}>
                    Download CSV
                  </button>
                  <button type="button" onClick={download('xlsx')}>
                    Download Excel
                  </button>
                </div>
              </>
            )}
          </div>
        </main>
      )}
    </>
  )
}

function CategoryLoader({ onCategories }) {
  useEffect(() => {
    let alive = true
    getCategories()
      .then((c) => alive && onCategories(c.categories))
      .catch(() => {})
    return () => {
      alive = false
    }
  }, [onCategories])
  return null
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
  const [page, setPage] = useState(() => (takePaymentReference() ? 'billing' : pageFromHash(window.location.hash)))
  const [categories, setCategories] = useState([])
  const [importStart, setImportStart] = useState('file')
  const [lastPage, setLastPage] = useState('overview')

  useEffect(() => {
    const onHash = () => setPage(pageFromHash(window.location.hash))
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  const goto = (id) => {
    if (page !== 'feedback' && page !== 'privacy') setLastPage(page)
    setPage(id)
    try {
      window.history.replaceState(null, '', `#/${id}`)
    } catch {
      /* ignore */
    }
  }

  const applyWorkspaces = useCallback((list, prefer) => {
    if (prefer) setWorkspaceId(prefer)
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
  const canWrite = current?.role === 'owner' || current?.role === 'member'

  const refreshWorkspaces = async (prefer) => {
    try {
      const me = await getMe()
      setUser(me.user)
      applyWorkspaces(me.workspaces, prefer)
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) signedOut()
    }
  }

  const onCategories = useCallback((c) => setCategories(c), [])

  const body = () => {
    switch (page) {
      case 'import':
        return <ImportPage canWrite={canWrite} start={importStart} onDone={() => goto('overview')} />
      case 'feedback':
        return <FeedbackPage isAdmin={Boolean(user?.is_admin)} from={lastPage} />
      case 'budgets':
        return <BudgetsPage categories={categories} canWrite={canWrite} />
      case 'income':
        return <IncomePage canWrite={canWrite} />
      case 'rules':
        return <RulesPage categories={categories} canWrite={canWrite} isOwner={current?.role === 'owner'} />
      case 'billing':
        return <BillingPage key={wsId} isOwner={current?.role === 'owner'} />
      case 'settings':
        return (
          <SettingsPage
            workspace={current}
            me={user}
            onWorkspaceCreated={(ws) => refreshWorkspaces(ws.id)}
            onWorkspaceClosed={() => {
              setWorkspaceId('')
              refreshWorkspaces()
              goto('overview')
            }}
            onAccountDeleted={signedOut}
          />
        )
      default:
        return (
          <Overview
            onAuthLost={signedOut}
            canWrite={canWrite}
            onCategories={onCategories}
            onImport={(way) => {
              setImportStart(way)
              goto('import')
            }}
          />
        )
    }
  }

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
              <span className="hint who">{current?.name}</span>
            )}
            <span className="hint who">{user?.email}</span>
            <button type="button" onClick={onSignOut}>
              Sign out
            </button>
          </div>
        )}
        <ThemeToggle />
      </header>

      {page === 'privacy' && <PrivacyPage signedIn={auth === 'ready'} onBack={() => goto(auth === 'ready' ? lastPage : 'overview')} />}
      {auth === 'none' && page !== 'privacy' && <AuthScreen onSignedIn={onSignedIn} onPrivacy={() => goto('privacy')} />}
      {auth === 'checking' &&
        (authError ? (
          <ErrorState message={authError} onRetry={checkSession} />
        ) : (
          <Skeleton rows={2} label="Signing in" />
        ))}
      {auth === 'ready' && page !== 'privacy' && <Nav page={page} onPage={goto} />}
      {auth === 'ready' &&
        page !== 'privacy' &&
        (current?.suspended ? (
          <ErrorState message="This workspace is suspended. Contact support." />
        ) : current ? (
          <div key={`${wsId}-${page}`} className="page">
            {page !== 'overview' && categories.length === 0 && (
              <CategoryLoader onCategories={onCategories} />
            )}
            {body()}
          </div>
        ) : (
          <ErrorState message="You're not in any workspace yet." />
        ))}
      {auth === 'ready' && page !== 'privacy' && (
        <footer className="foot">
          <button type="button" className="link" onClick={() => goto('privacy')}>
            What we keep and how to delete it
          </button>
        </footer>
      )}
    </div>
  )
}
