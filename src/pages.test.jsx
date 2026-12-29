import { describe, test, expect, vi, afterEach, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import ImportPage from './components/ImportPage'
import InsightsPage from './components/InsightsPage'
import BudgetsPage from './components/BudgetsPage'
import IncomePage from './components/IncomePage'
import RulesPage from './components/RulesPage'
import SettingsPage from './components/SettingsPage'
import BillingPage from './components/BillingPage'
import FeedbackPage from './components/FeedbackPage'
import { deviceName, formatDate, formatMonth, linkedText } from './lib/format'
import Nav from './components/Nav'
import { pageFromHash } from './lib/pages'
import { clearSession, takePaymentReference } from './lib/api'

const CATS = ['Feeding & Groceries', 'Transport & Fuel']
const json = (data, status = 200) => ({ ok: status < 400, status, json: async () => data, blob: async () => new Blob([]) })

function mockApi(routes) {
  const f = vi.fn(async (url, opts = {}) => {
    const u = new URL(url)
    const key = `${opts.method ?? 'GET'} ${u.pathname}`
    const h = routes[key]
    if (!h) throw new Error(`unmocked ${key}`)
    return h(opts, u)
  })
  vi.stubGlobal('fetch', f)
  return f
}

beforeEach(() => {
  sessionStorage.clear()
  sessionStorage.setItem('et_session', 'tok')
  sessionStorage.setItem('et_workspace', 'ws_aaaaaaaaaaaaaaaa')
})
afterEach(() => {
  vi.unstubAllGlobals()
  clearSession()
})

const body = (opts) => JSON.parse(opts.body)

describe('Nav', () => {
  test('reads the page from the address and marks the current page', async () => {
    expect(pageFromHash('#/budgets')).toBe('budgets')
    expect(pageFromHash('#/nope')).toBe('overview')
    expect(pageFromHash('#reset=abc')).toBe('overview')
    const onPage = vi.fn()
    render(<Nav page="income" onPage={onPage} />)
    expect(screen.getByRole('link', { name: 'Income' })).toHaveAttribute('aria-current', 'page')
    await userEvent.click(screen.getByRole('link', { name: 'Rules' }))
    expect(onPage).toHaveBeenCalledWith('rules')
  })
})

describe('ImportPage', () => {
  test('preview then save, reporting duplicates', async () => {
    const preview = {
      imported_count: 2, skipped_count: 1, skipped: [{ line: 9, reason: 'no date' }],
      transactions: [
        { date: '2026-01-05', narration: 'POS SPAR', category: 'Feeding & Groceries', amount_ngn: 900, tx_type: 'expense', bank: 'Zenith Bank' },
        { date: '2026-01-06', narration: 'SALARY', category: 'Miscellaneous', amount_ngn: 5000, tx_type: 'income', bank: 'Zenith Bank' },
      ],
    }
    const f = mockApi({
      'POST /v1/statement/import': (o) =>
        body(o).save
          ? json({ ...preview, saved_count: 0, duplicate_count: 1, income_saved_count: 1, income_duplicate_count: 0 })
          : json(preview),
    })
    render(<ImportPage canWrite />)
    const file = new File(['Date,Description,Debit\n2026-01-05,POS SPAR,900\n'], 'zenith.csv', { type: 'text/csv' })
    await userEvent.upload(screen.getByLabelText('Statement file (PDF, Excel or CSV)'), file)
    expect(await screen.findByText(/Found 2 rows from Zenith Bank/)).toBeInTheDocument()
    expect(screen.getByText(/no date \(number 9\)/)).toBeInTheDocument()
    expect(screen.getByText('+₦5,000.00')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Save 2 rows/ }))
    expect(await screen.findByRole('status')).toHaveTextContent('Saved 0 expenses and 1 income row. 1 were already saved')
    const calls = f.mock.calls.map(([, o]) => body(o))
    expect(atob(calls[0].file_base64)).toContain('POS SPAR,900')
    expect(calls[0].save).toBe(false)
    expect(calls[1].save).toBe(true)
  })

  test('a locked PDF asks for its password and reads again with it', async () => {
    const f = mockApi({
      'POST /v1/statement/import': (o) =>
        body(o).password === '1234'
          ? json({ imported_count: 1, skipped_count: 0, skipped: [], similar_count: 0, balance_check: { checked: 1, agree: 1, off: [] },
              transactions: [{ date: '2026-01-05', narration: 'POS SPAR', category: 'Feeding & Groceries', amount_ngn: 900, tx_type: 'expense', bank: 'GTBank' }] })
          : json({ detail: 'This PDF is locked. Type the password your bank gave you for it.' }, 423),
    })
    render(<ImportPage canWrite />)
    await userEvent.upload(screen.getByLabelText('Statement file (PDF, Excel or CSV)'), new File(['%PDF-1.7'], 's.pdf', { type: 'application/pdf' }))
    await userEvent.type(await screen.findByLabelText(/Password for this PDF/), '1234')
    await userEvent.click(screen.getByRole('button', { name: 'Preview' }))
    expect(await screen.findByText(/add up to the running balance/)).toBeInTheDocument()
    expect(f).toHaveBeenCalledTimes(2)
  })

  test('alerts are pasted, and rows that look already saved are left out unless you say so', async () => {
    const f = mockApi({
      'POST /v1/alerts/import': (o) =>
        json({ imported_count: 2, skipped_count: 0, skipped: [], similar_count: 1, balance_check: null, ...(body(o).save && { saved_count: 1, duplicate_count: 0, income_saved_count: 0, income_duplicate_count: 0, moved_pairs: 1 }),
          transactions: [
            { date: '2026-01-05', narration: 'SPAR', category: 'Feeding & Groceries', amount_ngn: 900, tx_type: 'expense', bank: '', similar: true },
            { date: '2026-01-06', narration: 'BOLT', category: 'Transport & Fuel', amount_ngn: 3000, tx_type: 'expense', bank: '' },
          ] }),
    })
    const onDone = vi.fn()
    render(<ImportPage canWrite onDone={onDone} />)
    await userEvent.click(screen.getByRole('button', { name: 'Bank alerts' }))
    await userEvent.type(screen.getByLabelText('Paste your bank alerts'), 'Amt: N900 DR Date: 05-Jan-2026')
    await userEvent.click(screen.getByRole('button', { name: 'Preview' }))
    expect(await screen.findByText('already have this?')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Save 1 row' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Saved 1 expense and 0 income rows. Left out of your totals: 1 moved between your own accounts.')
    expect(body(f.mock.calls[1][1])).toMatchObject({ save: true, skip_similar: true })
    await userEvent.click(screen.getByRole('button', { name: 'See where it went' }))
    expect(onDone).toHaveBeenCalled()
  })

  test('the file box is emptied for the next file, so the same file can be chosen again', async () => {
    mockApi({
      'POST /v1/statement/import': (o) =>
        json({ imported_count: 1, skipped_count: 0, skipped: [], ...(body(o).save && { saved_count: 1, duplicate_count: 0, income_saved_count: 0, income_duplicate_count: 0 }),
          transactions: [{ date: '2026-01-05', narration: 'SPAR', category: 'Feeding & Groceries', amount_ngn: 900, tx_type: 'expense', bank: '' }] }),
    })
    render(<ImportPage canWrite />)
    const box = () => screen.getByLabelText('Statement file (PDF, Excel or CSV)')
    await userEvent.upload(box(), new File(['x'], 's.csv', { type: 'text/csv' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Save 1 row' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Bring in more' }))
    expect(box().files).toHaveLength(0)
  })

  test('rows that do not fit the balance are pointed out', async () => {
    mockApi({
      'POST /v1/statement/import': () => json({ imported_count: 2, skipped_count: 0, skipped: [], similar_count: 0, corrected_by_balance_count: 1, balance_check: { checked: 3, agree: 2, off: [1] },
        transactions: [
          { date: '2026-01-05', narration: 'SPAR', category: 'Feeding & Groceries', amount_ngn: 900, tx_type: 'expense', bank: '' },
          { date: '2026-01-06', narration: 'BOLT', category: 'Transport & Fuel', amount_ngn: 3000, tx_type: 'expense', bank: '' },
        ] }),
    })
    render(<ImportPage canWrite />)
    await userEvent.upload(screen.getByLabelText('Statement file (PDF, Excel or CSV)'), new File(['x'], 's.csv', { type: 'text/csv' }))
    expect(await screen.findByText(/1 row doesn't fit the running balance/)).toBeInTheDocument()
    expect(screen.getByText(/1 row was the wrong way round/)).toBeInTheDocument()
    expect(screen.getByText('check')).toBeInTheDocument()
  })

  test('column names are sent as a mapping', async () => {
    const f = mockApi({ 'POST /v1/statement/import': () => json({ imported_count: 0, skipped_count: 0, skipped: [], transactions: [] }) })
    render(<ImportPage canWrite />)
    await userEvent.upload(screen.getByLabelText('Statement file (PDF, Excel or CSV)'), new File(['a,b\n1,2\n'], 'x.csv', { type: 'text/csv' }))
    await userEvent.click(screen.getByRole('button', { name: 'My bank uses different column names' }))
    await userEvent.type(screen.getByLabelText('Date column'), 'Txn Dt')
    await userEvent.click(screen.getByRole('button', { name: 'Read again' }))
    await waitFor(() => expect(f).toHaveBeenCalledTimes(2))
    expect(body(f.mock.calls[1][1]).mapping).toEqual({ date: 'Txn Dt' })
  })

  test('viewers can preview but not save', async () => {
    render(<ImportPage canWrite={false} />)
    expect(screen.queryByRole('button', { name: /Save/ })).toBeNull()
  })
})

describe('BudgetsPage', () => {
  test('shows status and saves a budget', async () => {
    let saved = null
    mockApi({
      'GET /v1/budgets': () =>
        json({ month: '2026-03', budgets: saved ? [{ category: 'Transport & Fuel', budget_ngn: 50000, spent_ngn: 60000, left_ngn: -10000, used_pct: 120, status: 'over' }] : [] }),
      'PUT /v1/budgets/Transport%20%26%20Fuel': (o) => {
        saved = body(o)
        return json({ category: 'Transport & Fuel', monthly_ngn: saved.monthly_ngn })
      },
    })
    render(<BudgetsPage categories={CATS} canWrite />)
    expect(await screen.findByText(/No budgets yet/)).toBeInTheDocument()
    await userEvent.selectOptions(screen.getByLabelText('Category'), 'Transport & Fuel')
    await userEvent.type(screen.getByLabelText('Monthly amount (₦)'), '50,000')
    await userEvent.click(screen.getByRole('button', { name: 'Save budget' }))
    expect(await screen.findByText(/Over by ₦10,000.00/)).toBeInTheDocument()
    expect(saved).toEqual({ monthly_ngn: 50000 })
  })
})

describe('IncomePage', () => {
  test('adds income', async () => {
    let items = []
    mockApi({
      'GET /v1/income': () => json({ items, total: items.length }),
      'POST /v1/income': (o) => {
        items = [{ id: 'INC-1', ...body(o) }]
        return json(items[0], 201)
      },
    })
    render(<IncomePage canWrite />)
    await screen.findByText(/No income yet/)
    await userEvent.type(screen.getByLabelText('From'), 'ACME')
    await userEvent.type(screen.getByLabelText('What for'), 'March pay')
    await userEvent.type(screen.getByLabelText('Amount received (₦)'), '400000')
    await userEvent.click(screen.getByRole('button', { name: 'Add income' }))
    expect(await screen.findByText('+₦400,000.00')).toBeInTheDocument()
  })
})

describe('RulesPage', () => {
  test('adds a rule and shows honest accuracy', async () => {
    let rules = []
    mockApi({
      'GET /v1/rules': () => json({ rules, limit: 200 }),
      'POST /v1/rules': (o) => {
        rules = [{ id: 1, pattern: body(o).pattern.toUpperCase(), category: body(o).category }]
        return json(rules[0], 201)
      },
      'GET /v1/learning': () =>
        json({ corrections: 12, rules: rules.length, own_model: false, own_model_after: 20,
               accuracy: { available: true, held_out: 3, with_your_learning: 1, shared_model_only: 0.3333 } }),
    })
    render(<RulesPage categories={CATS} canWrite isOwner />)
    expect(await screen.findByText(/it got/)).toHaveTextContent('100%')
    await userEvent.type(screen.getByLabelText('Contains'), 'bolt')
    await userEvent.selectOptions(screen.getByLabelText('Category'), 'Transport & Fuel')
    await userEvent.click(screen.getByRole('button', { name: 'Save rule' }))
    expect(await screen.findByText('BOLT')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Rebuild/ })).toBeNull()  // under 20 corrections
  })
})

describe('SettingsPage', () => {
  test('someone who missed the confirmation email can ask for another', async () => {
    const f = mockApi({ 'POST /v1/auth/verify-email': () => json({ detail: 'A confirmation link is on its way to ada@example.com.' }, 202) })
    const ws = { id: 'ws_aaaaaaaaaaaaaaaa', name: 'Personal', kind: 'personal', role: 'member' }
    const { rerender } = render(<SettingsPage workspace={ws} me={{ email: 'ada@example.com', email_verified: false }} />)
    await userEvent.click(screen.getByRole('button', { name: 'Send the link again' }))
    expect(await screen.findByText(/on its way to ada@example.com/)).toBeInTheDocument()
    expect(f).toHaveBeenCalled()
    rerender(<SettingsPage workspace={ws} me={{ email: 'ada@example.com', email_verified: true }} />)
    expect(screen.queryByRole('button', { name: 'Send the link again' })).toBeNull()
  })

  const WS = { id: 'ws_bbbbbbbbbbbbbbbb', name: 'Shop', kind: 'business', role: 'owner', suspended: false }
  const ME = { id: 1, email: 'ada@example.com', summary_emails: true }

  test('creates an API key and shows it once', async () => {
    let keys = []
    mockApi({
      'GET /v1/workspaces/ws_bbbbbbbbbbbbbbbb/members': () => json({ members: [{ id: 1, email: 'ada@example.com', role: 'owner' }] }),
      'GET /v1/workspaces/ws_bbbbbbbbbbbbbbbb/invites': () => json({ invites: [] }),
      'GET /v1/workspaces/ws_bbbbbbbbbbbbbbbb/api-keys': () => json({ api_keys: keys }),
      'POST /v1/workspaces/ws_bbbbbbbbbbbbbbbb/api-keys': (o) => {
        keys = [{ id: 1, name: body(o).name, prefix: 'etk_abcdef', revoked_at: null }]
        return json({ id: 1, name: body(o).name, key: 'etk_abcdefSECRET', prefix: 'etk_abcdef' }, 201)
      },
    })
    render(<SettingsPage workspace={WS} me={ME} onWorkspaceCreated={vi.fn()} onWorkspaceClosed={vi.fn()} />)
    await userEvent.type(screen.getByLabelText('Key name'), 'Sheet')
    await userEvent.click(screen.getByRole('button', { name: 'Create key' }))
    expect(await screen.findByText('etk_abcdefSECRET')).toBeInTheDocument()
    expect(screen.getByText(/won't be shown again/)).toBeInTheDocument()
  })

  test('closing needs the exact name', async () => {
    const closed = vi.fn()
    mockApi({
      'GET /v1/workspaces/ws_bbbbbbbbbbbbbbbb/members': () => json({ members: [] }),
      'GET /v1/workspaces/ws_bbbbbbbbbbbbbbbb/invites': () => json({ invites: [] }),
      'GET /v1/workspaces/ws_bbbbbbbbbbbbbbbb/api-keys': () => json({ api_keys: [] }),
      'POST /v1/workspaces/ws_bbbbbbbbbbbbbbbb/close': () => json({ detail: 'Closed', expenses_deleted: 0 }),
    })
    render(<SettingsPage workspace={WS} me={ME} onWorkspaceCreated={vi.fn()} onWorkspaceClosed={closed} />)
    const btn = screen.getByRole('button', { name: 'Close workspace' })
    expect(btn).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Type the workspace name to confirm'), 'Shop')
    await userEvent.click(btn)
    await waitFor(() => expect(closed).toHaveBeenCalled())
  })

  test('deleting the account needs the password and the word DELETE', async () => {
    const deleted = vi.fn()
    let sent = null
    mockApi({
      'GET /v1/workspaces/ws_bbbbbbbbbbbbbbbb/members': () => json({ members: [] }),
      'GET /v1/workspaces/ws_bbbbbbbbbbbbbbbb/invites': () => json({ invites: [] }),
      'GET /v1/workspaces/ws_bbbbbbbbbbbbbbbb/api-keys': () => json({ api_keys: [] }),
      'POST /v1/me/delete': (o) => {
        sent = body(o)
        return json({ detail: 'Your account is deleted.', workspaces_deleted: 1, expenses_deleted: 3 })
      },
    })
    render(
      <SettingsPage workspace={WS} me={ME} onWorkspaceCreated={vi.fn()} onWorkspaceClosed={vi.fn()} onAccountDeleted={deleted} />,
    )
    const btn = screen.getByRole('button', { name: 'Delete my account' })
    expect(btn).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Your password'), 'correct horse battery')
    await userEvent.type(screen.getByLabelText('Type DELETE to confirm'), 'DELETE')
    await userEvent.click(btn)
    await waitFor(() => expect(deleted).toHaveBeenCalled())
    expect(sent).toEqual({ password: 'correct horse battery', confirm: 'DELETE' })
  })

  test('owners can download all their data', () => {
    mockApi({
      'GET /v1/workspaces/ws_bbbbbbbbbbbbbbbb/members': () => json({ members: [] }),
      'GET /v1/workspaces/ws_bbbbbbbbbbbbbbbb/invites': () => json({ invites: [] }),
      'GET /v1/workspaces/ws_bbbbbbbbbbbbbbbb/api-keys': () => json({ api_keys: [] }),
    })
    render(<SettingsPage workspace={WS} me={ME} onWorkspaceCreated={vi.fn()} onWorkspaceClosed={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'Download all data' })).toBeInTheDocument()
  })

  test('members of a personal workspace see no people or close sections', () => {
    render(
      <SettingsPage workspace={{ ...WS, kind: 'personal', role: 'member' }} me={ME} onWorkspaceCreated={vi.fn()} onWorkspaceClosed={vi.fn()} />,
    )
    expect(screen.queryByRole('heading', { name: 'People' })).toBeNull()
    expect(screen.queryByRole('heading', { name: 'API keys' })).toBeNull()
    expect(screen.queryByRole('heading', { name: 'Close this workspace' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Download all data' })).toBeNull()
  })
})

describe('BillingPage', () => {
  const STATUS = {
    plan: { code: 'free', name: 'Free', price_ngn: 0, expenses_per_month: 300, people: 2 },
    current_period_end: null,
    lapsed: false,
    usage: { month: '2026-12', expenses: 120, people: 1 },
    enforced: true,
    payments_enabled: true,
    plans: [
      { code: 'free', name: 'Free', price_ngn: 0, expenses_per_month: 300, people: 2 },
      { code: 'plus', name: 'Personal Plus', price_ngn: 1500, expenses_per_month: 3000, people: 2 },
    ],
    payments: [],
  }

  test('shows the plan and usage, and owners can pay', async () => {
    let asked = null
    mockApi({
      'GET /v1/workspaces/ws_aaaaaaaaaaaaaaaa/billing': () => json(STATUS),
      'POST /v1/workspaces/ws_aaaaaaaaaaaaaaaa/billing/checkout': (o) => {
        asked = body(o).plan
        return json({ authorization_url: 'https://evil.example.com/x', reference: 'et_' + 'a'.repeat(24) })
      },
    })
    render(<BillingPage isOwner />)
    expect(await screen.findByText('120 of 300')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Pay for Personal Plus' }))
    expect(asked).toBe('plus')
    // Anything but Paystack's own checkout is refused.
    expect(await screen.findByRole('alert')).toHaveTextContent('Unexpected payment address')
  })

  test('members see the plan but no pay buttons', async () => {
    mockApi({ 'GET /v1/workspaces/ws_aaaaaaaaaaaaaaaa/billing': () => json({ ...STATUS, payments: undefined }) })
    render(<BillingPage isOwner={false} />)
    expect(await screen.findByText(/Only an owner/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Pay for/ })).toBeNull()
  })

  test('back from Paystack, the payment is checked once', async () => {
    const ref = 'et_' + 'b'.repeat(24)
    expect(takePaymentReference({ search: `?trxref=${ref}&reference=${ref}`, pathname: '/' })).toBe(true)
    expect(takePaymentReference({ search: '?reference=../../x', pathname: '/' })).toBe(false)
    const f = mockApi({
      'GET /v1/workspaces/ws_aaaaaaaaaaaaaaaa/billing': () => json(STATUS),
      'POST /v1/workspaces/ws_aaaaaaaaaaaaaaaa/billing/verify': () =>
        json({ ...STATUS, plan: STATUS.plans[1], payments: [{ reference: ref, status: 'paid', amount_kobo: 150000, created_at: 1 }] }),
    })
    render(<BillingPage isOwner />)
    expect(await screen.findByText(/Payment received/)).toBeInTheDocument()
    const verifies = f.mock.calls.filter(([, o]) => o?.method === 'POST')
    expect(verifies).toHaveLength(1)
    expect(sessionStorage.getItem('et_pay_ref')).toBeNull()
  })
})

describe('FeedbackPage', () => {
  test('sends a message with the page it was about; admins see and close them', async () => {
    let done = null
    const f = mockApi({
      'POST /v1/feedback': () => json({ detail: 'Thank you.' }, 201),
      'GET /v1/admin/feedback': () => json({ feedback: [{ id: 4, at: 1767000000, kind: 'broken', message: 'PDF failed', page: 'import', done_at: done, email: 'a@b.com' }] }),
      'POST /v1/admin/feedback/4': (o) => {
        done = body(o).done ? 1 : null
        return json({ id: 4, done: true })
      },
    })
    render(<FeedbackPage isAdmin from="import" />)
    expect(await screen.findByText('PDF failed')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Tell us in your own words'), 'It broke')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    expect(await screen.findByText('Thank you.')).toBeInTheDocument()
    const sent = f.mock.calls.find(([, o]) => o.method === 'POST')
    expect(body(sent[1])).toEqual({ kind: 'broken', message: 'It broke', page: 'import' })
    await userEvent.click(screen.getByRole('button', { name: 'Mark done' }))
    expect(await screen.findByRole('button', { name: 'Open again' })).toBeInTheDocument()
  })
})

test('a browser is named in plain words', () => {
  expect(deviceName('Mozilla/5.0 (Linux; Android 14; SM-A155F) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36')).toBe('Chrome on Android')
  expect(deviceName('')).toBe('Another program')
})

test('dates and months read like a person wrote them', () => {
  expect(formatDate('2026-12-05')).toBe('5 Dec 2026')
  expect(formatMonth('2026-12')).toBe('December 2026')
  expect(formatDate('')).toBe('')
})

describe('Dec 2026 revamp', () => {
  test('the save message says what was left out of the totals', () => {
    expect(linkedText({ moved_pairs: 2, reversed_pairs: 1 })).toBe(
      ' Left out of your totals: 2 moved between your own accounts and 1 reversed by the bank.')
    expect(linkedText({})).toBe('')
  })

  test('repeating charges and the tax year', async () => {
    mockApi({
      'GET /v1/recurring': () => json({ yearly_total_ngn: 180000, recurring: [
        { merchant: 'DSTV', usual_ngn: 15000, latest_ngn: 19000, months: 4, price_rise_pct: 26.7 }] }),
      'GET /v1/tax-year': () => json({
        year: 2026, income_ngn: 5000000, rent_paid_ngn: 3000000, bank_charges_ngn: 2000,
        estimate: { tax_ngn: 600000, rent_relief_ngn: 500000, chargeable_ngn: 4500000 },
        return_due: '2027-03-31', days_to_due: 92, income_by_source: [{ source: 'Salary', total_ngn: 5000000 }],
        note: 'An estimate from the money you have here.' }),
    })
    render(<InsightsPage />)
    expect(await screen.findByText('Up 26.7%')).toBeInTheDocument()
    expect(await screen.findByText('₦600,000.00')).toBeInTheDocument()
    expect(screen.getByText(/due on 31 Mar 2027, in 92 days/)).toBeInTheDocument()
  })
})
