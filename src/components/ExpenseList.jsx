import { useState } from 'react'
import { changeCategory, deleteExpense, keepCounting } from '../lib/api'
import { formatDate, formatNGN } from '../lib/format'

function Anomaly({ a }) {
  if (!a?.flag) return null
  return (
    <details className="anomaly">
      <summary>
        <span className="badge">Unusual</span>
      </summary>
      <span>{a.reason}</span>
    </details>
  )
}

const isAuto = (e) => e.category_source !== 'user' && e.category_source !== 'seed'

const LINKS = {
  moved: 'Moved between your accounts',
  reversed: 'Reversed by the bank',
}

// Moved and reversed rows stay listed but are left out of the totals; one tap counts them again.
function Linked({ e, canWrite, onChanged, onError }) {
  if (!LINKS[e.link]) return null
  return (
    <span className="linked">
      <span className="badge">{LINKS[e.link]}</span>
      {canWrite && (
        <button
          type="button"
          className="link"
          onClick={async () => {
            try {
              await keepCounting(e.id)
              onChanged({ ...e, link: 'kept' })
            } catch (err) {
              onError(err.message)
            }
          }}
        >
          Count it
        </button>
      )}
    </span>
  )
}

function Category({ e, categories, canWrite, onChanged, onError }) {
  if (!canWrite || !categories?.length) {
    return (
      <>
        {e.category}
        {isAuto(e) && <span className="tag">auto</span>}
      </>
    )
  }
  return (
    <>
      <select
        className="inline-select"
        aria-label={`Category for ${e.merchant || e.narration}`}
        value={e.category}
        onChange={async (ev) => {
          try {
            onChanged(await changeCategory(e.id, ev.target.value))
          } catch (err) {
            onError(err.message)
          }
        }}
      >
        {categories.map((c) => (
          <option key={c} value={c}>
            {c}
          </option>
        ))}
      </select>
      {isAuto(e) && <span className="tag">auto</span>}
    </>
  )
}

export default function ExpenseList({ items, total, onLoadMore, categories, canWrite, onChanged, onDeleted }) {
  const [error, setError] = useState('')
  const remove = async (e) => {
    if (!window.confirm(`Delete ${e.merchant || e.narration}, ${formatNGN(e.amount_ngn)}?`)) return
    try {
      await deleteExpense(e.id)
      onDeleted?.(e.id)
    } catch (err) {
      setError(err.message)
    }
  }
  const cat = (e) => (
    <Category e={e} categories={categories} canWrite={canWrite} onChanged={(r) => onChanged?.(r)} onError={setError} />
  )
  const linked = (e) => <Linked e={e} canWrite={canWrite} onChanged={(r) => onChanged?.(r)} onError={setError} />
  const del = (e) =>
    canWrite && (
      <button type="button" className="link" onClick={() => remove(e)} aria-label={`Delete ${e.merchant || e.narration} on ${e.date}`}>
        Delete
      </button>
    )
  return (
    <section className="card expenses" aria-labelledby="list-h">
      <h2 id="list-h">Expenses</h2>
      {canWrite && <p className="hint">The app chose every category marked “auto”. Change one that is wrong and it remembers next time.</p>}
      {error && (
        <p className="field-err" role="alert">
          {error}
        </p>
      )}
      <ul className="cards">
        {items.map((e) => (
          <li key={e.id}>
            <div className="row-top">
              <span>{formatDate(e.date)}</span>
              <strong>{formatNGN(e.amount_ngn)}</strong>
            </div>
            <div>{e.merchant || e.narration}</div>
            <div className="meta">
              {cat(e)}
              {e.tag && <span className="tag">{e.tag}</span>}
              {linked(e)}
            </div>
            <Anomaly a={e.anomaly} />
            {del(e)}
          </li>
        ))}
      </ul>
      <table className="wide">
        <caption>Expenses, newest first</caption>
        <thead>
          <tr>
            <th scope="col">Date</th>
            <th scope="col">What it was</th>
            <th scope="col">Category</th>
            <th scope="col" className="num">Amount</th>
            {canWrite && <th scope="col"><span className="sr-only">Actions</span></th>}
          </tr>
        </thead>
        <tbody>
          {items.map((e) => (
            <tr key={e.id}>
              <td>{formatDate(e.date)}</td>
              <td>
                {e.merchant || e.narration}
                <Anomaly a={e.anomaly} />
              </td>
              <td>
                {cat(e)}
                {e.tag && <span className="tag">{e.tag}</span>}
                {linked(e)}
              </td>
              <td className="num">{formatNGN(e.amount_ngn)}</td>
              {canWrite && <td>{del(e)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
      {items.length < total && (
        <button type="button" onClick={onLoadMore}>
          Load more
        </button>
      )}
    </section>
  )
}
