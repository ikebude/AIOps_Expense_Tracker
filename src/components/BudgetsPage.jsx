import { useState } from 'react'
import { deleteBudget, getBudgets, setBudget } from '../lib/api'
import { formatNGN, parseAmount } from '../lib/format'
import { useAsync } from '../lib/useAsync'
import { ErrorState, Skeleton } from './StatusStates'

const thisMonth = () => new Date().toISOString().slice(0, 7)

export default function BudgetsPage({ categories, canWrite }) {
  const [month, setMonth] = useState(thisMonth)
  const { status, data, error, reload } = useAsync(() => getBudgets(month), month)
  const [form, setForm] = useState({ category: '', amount: '' })
  const [formError, setFormError] = useState('')

  const save = async (e) => {
    e.preventDefault()
    const amount = parseAmount(form.amount)
    if (!form.category || amount === null) {
      setFormError('Pick a category and enter a monthly amount above zero')
      return
    }
    try {
      await setBudget(form.category, amount)
      setForm({ category: '', amount: '' })
      setFormError('')
      reload()
    } catch (err) {
      setFormError(err.message)
    }
  }

  const remove = async (category) => {
    try {
      await deleteBudget(category)
      reload()
    } catch (err) {
      setFormError(err.message)
    }
  }

  return (
    <div className="col">
      <section className="card" aria-labelledby="budgets-h">
        <h2 id="budgets-h">Budgets</h2>
        <label className="field">
          <span>Month</span>
          <input type="month" value={month} onChange={(e) => e.target.value && setMonth(e.target.value)} />
        </label>
        {status === 'loading' && <Skeleton rows={2} label="Loading budgets" />}
        {status === 'error' && <ErrorState message={error} onRetry={reload} />}
        {status === 'ready' && data.budgets.length === 0 && (
          <p className="empty">No budgets yet. Set one below and you'll get a heads-up at 80% and 100%.</p>
        )}
        {status === 'ready' && data.budgets.length > 0 && (
          <ul className="budgets">
            {data.budgets.map((b) => (
              <li key={b.category} className={`budget ${b.status}`}>
                <div className="row-top">
                  <strong>{b.category}</strong>
                  <span>
                    {formatNGN(b.spent_ngn)} of {formatNGN(b.budget_ngn)}
                  </span>
                </div>
                <progress max={100} value={Math.min(b.used_pct, 100)} aria-label={`${b.category}: ${b.used_pct}% used`} />
                <div className="row-top meta">
                  <span>
                    {b.status === 'over'
                      ? `Over by ${formatNGN(-b.left_ngn)}`
                      : `${formatNGN(b.left_ngn)} left`}
                    {b.ahead_of_pace &&
                      ` · ${Math.round(b.used_pct)}% spent with ${Math.round(b.month_passed_pct)}% of the month gone`}
                  </span>
                  {canWrite && (
                    <button type="button" className="link" onClick={() => remove(b.category)}>
                      Remove
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
      {canWrite && (
        <form className="card" onSubmit={save} aria-labelledby="budget-form-h" noValidate>
          <h2 id="budget-form-h">Set a monthly budget</h2>
          <label className="field">
            <span>Category</span>
            <select value={form.category} onChange={(e) => setForm((f) => ({ ...f, category: e.target.value }))}>
              <option value="">Choose a category</option>
              {categories.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Monthly amount (₦)</span>
            <input inputMode="decimal" value={form.amount} onChange={(e) => setForm((f) => ({ ...f, amount: e.target.value }))} />
          </label>
          {formError && (
            <p className="field-err" role="alert">
              {formError}
            </p>
          )}
          <button type="submit" className="primary">
            Save budget
          </button>
        </form>
      )}
    </div>
  )
}
