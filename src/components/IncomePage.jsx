import { useState } from 'react'
import { addIncome, deleteIncome, listIncome } from '../lib/api'
import { formatDate, formatNGN, parseAmount } from '../lib/format'
import { useAsync } from '../lib/useAsync'
import { EmptyState, ErrorState, Skeleton } from './StatusStates'

const today = () => new Date().toISOString().slice(0, 10)

export default function IncomePage({ canWrite }) {
  const { status, data, error, reload } = useAsync(() => listIncome({ limit: 100 }), 'income')
  const [form, setForm] = useState({ date: today(), source: '', narration: '', amount: '' })
  const [formError, setFormError] = useState('')
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))

  const save = async (e) => {
    e.preventDefault()
    const amount = parseAmount(form.amount)
    if (!form.narration.trim() || amount === null || !form.date) {
      setFormError('Enter a date, what it was for, and an amount above zero')
      return
    }
    try {
      await addIncome({ date: form.date, source: form.source, narration: form.narration.trim(), amount_ngn: amount })
      setForm({ date: form.date, source: '', narration: '', amount: '' })
      setFormError('')
      reload()
    } catch (err) {
      setFormError(err.message)
    }
  }

  const remove = async (id) => {
    if (!window.confirm('Delete this income?')) return
    try {
      await deleteIncome(id)
      reload()
    } catch (err) {
      setFormError(err.message)
    }
  }

  return (
    <div className="grid">
      {canWrite && (
        <form className="card" onSubmit={save} aria-labelledby="income-form-h" noValidate>
          <h2 id="income-form-h">Add income</h2>
          <label className="field">
            <span>Date</span>
            <input type="date" value={form.date} onChange={set('date')} />
          </label>
          <label className="field">
            <span>From</span>
            <input value={form.source} onChange={set('source')} maxLength={120} placeholder="Employer, client, family" />
          </label>
          <label className="field">
            <span>What for</span>
            <input value={form.narration} onChange={set('narration')} maxLength={500} />
          </label>
          <label className="field">
            <span>Amount received (₦)</span>
            <input inputMode="decimal" value={form.amount} onChange={set('amount')} />
          </label>
          {formError && (
            <p className="field-err" role="alert">
              {formError}
            </p>
          )}
          <button type="submit" className="primary">
            Add income
          </button>
        </form>
      )}
      <section className="card" aria-labelledby="income-h">
        <h2 id="income-h">Income</h2>
        {status === 'loading' && <Skeleton rows={2} label="Loading income" />}
        {status === 'error' && <ErrorState message={error} onRetry={reload} />}
        {status === 'ready' && data.items.length === 0 && <EmptyState>No income yet. Imported statements add it too.</EmptyState>}
        {status === 'ready' && data.items.length > 0 && (
          <ul className="cards always">
            {data.items.map((i) => (
              <li key={i.id}>
                <div className="row-top">
                  <span>{formatDate(i.date)}</span>
                  <strong>+{formatNGN(i.amount_ngn)}</strong>
                </div>
                <div>{i.source || i.narration}</div>
                {i.source && i.source.toUpperCase() !== i.narration.toUpperCase() && <div className="meta">{i.narration}</div>}
                {canWrite && (
                  <button type="button" className="link" onClick={() => remove(i.id)}>
                    Delete
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
