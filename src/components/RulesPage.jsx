import { useState } from 'react'
import { addRule, deleteRule, getLearning, listRules, retrainLearning } from '../lib/api'
import { useAsync } from '../lib/useAsync'
import { ErrorState, Skeleton } from './StatusStates'

const pct = (x) => `${Math.round(x * 100)}%`

export default function RulesPage({ categories, canWrite, isOwner }) {
  const rules = useAsync(listRules, 'rules')
  const learning = useAsync(getLearning, 'learning')
  const [form, setForm] = useState({ pattern: '', category: '' })
  const [msg, setMsg] = useState({ error: '', ok: '' })

  const save = async (e) => {
    e.preventDefault()
    if (form.pattern.trim().length < 2 || !form.category) {
      setMsg({ error: 'Type at least 2 characters and pick a category', ok: '' })
      return
    }
    try {
      await addRule(form.pattern, form.category)
      setForm({ pattern: '', category: '' })
      setMsg({ error: '', ok: 'Rule saved' })
      rules.reload()
      learning.reload()
    } catch (err) {
      setMsg({ error: err.message, ok: '' })
    }
  }

  const remove = async (id) => {
    try {
      await deleteRule(id)
      rules.reload()
      learning.reload()
    } catch (err) {
      setMsg({ error: err.message, ok: '' })
    }
  }

  const retrain = async () => {
    try {
      const r = await retrainLearning()
      setMsg({ error: '', ok: `Learned from ${r.corrections_used} changes` })
      learning.reload()
    } catch (err) {
      setMsg({ error: err.message, ok: '' })
    }
  }

  const l = learning.data
  return (
    <div className="grid">
      <div className="col">
        {canWrite && (
          <form className="card" onSubmit={save} aria-labelledby="rule-form-h" noValidate>
            <h2 id="rule-form-h">Add a rule</h2>
            <p className="hint">Anything whose merchant or description contains this text goes into the category you pick.</p>
            <label className="field">
              <span>Contains</span>
              <input value={form.pattern} maxLength={60} placeholder="e.g. BOLT" onChange={(e) => setForm((f) => ({ ...f, pattern: e.target.value }))} />
            </label>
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
            {msg.error && (
              <p className="field-err" role="alert">
                {msg.error}
              </p>
            )}
            <button type="submit" className="primary">
              Save rule
            </button>
            <p className="ok" aria-live="polite">
              {msg.ok}
            </p>
          </form>
        )}
        <section className="card" aria-labelledby="rules-h">
          <h2 id="rules-h">Your rules</h2>
          {rules.status === 'loading' && <Skeleton rows={2} label="Loading rules" />}
          {rules.status === 'error' && <ErrorState message={rules.error} onRetry={rules.reload} />}
          {rules.status === 'ready' && rules.data.rules.length === 0 && <p className="empty">No rules yet.</p>}
          {rules.status === 'ready' && rules.data.rules.length > 0 && (
            <ul className="cards always">
              {rules.data.rules.map((r) => (
                <li key={r.id} className="row-top">
                  <span>
                    Contains <strong>{r.pattern}</strong> → {r.category}
                  </span>
                  {canWrite && (
                    <button type="button" className="link" onClick={() => remove(r.id)} aria-label={`Delete rule ${r.pattern}`}>
                      Delete
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
      <section className="card" aria-labelledby="learning-h">
        <h2 id="learning-h">What the app has learned</h2>
        {learning.status === 'loading' && <Skeleton rows={2} label="Loading learning" />}
        {learning.status === 'error' && <ErrorState message={learning.error} onRetry={learning.reload} />}
        {learning.status === 'ready' && (
          <>
            <div className="stats">
              <div>
                <p className="stat-label">Categories you changed</p>
                <p className="stat-value">{l.corrections}</p>
              </div>
              <div>
                <p className="stat-label">Your rules</p>
                <p className="stat-value">{l.rules}</p>
              </div>
              <div>
                <p className="stat-label">Learned your habits</p>
                <p className="stat-value">{l.own_model ? 'Yes' : 'Not yet'}</p>
              </div>
            </div>
            {!l.own_model && (
              <p className="hint">
                Change a category on any expense to teach the app. After {l.own_model_after} changes it learns to sort the way you do.
              </p>
            )}
            {l.accuracy.available ? (
              <p>
                On your newest {l.accuracy.held_out} corrections, which it hadn't seen, it got{' '}
                <strong>{pct(l.accuracy.with_your_learning)}</strong> right. Without your changes it would have got{' '}
                <strong>{pct(l.accuracy.shared_model_only)}</strong>.
              </p>
            ) : (
              <p className="hint">How often it is right shows here after {l.accuracy.needed} changes.</p>
            )}
            {isOwner && l.corrections >= l.own_model_after && (
              <button type="button" onClick={retrain}>
                Learn from my changes now
              </button>
            )}
          </>
        )}
      </section>
    </div>
  )
}
