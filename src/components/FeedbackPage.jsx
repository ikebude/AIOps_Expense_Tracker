import { useState } from 'react'
import { closeFeedback, listFeedback, sendFeedback } from '../lib/api'
import { useAsync } from '../lib/useAsync'
import { ErrorState, Skeleton } from './StatusStates'

const KINDS = [
  ['broken', 'Something is broken'],
  ['confusing', 'Something confused me'],
  ['idea', 'I wish it could do something'],
  ['other', 'Something else'],
]
const when = (s) => new Date(s * 1000).toLocaleDateString('en-NG', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

function FromTesters() {
  const { status, data, error, reload } = useAsync(listFeedback, 'feedback')
  const mark = (f) => async () => {
    await closeFeedback(f.id, !f.done_at)
    reload()
  }
  return (
    <section className="card" aria-labelledby="inbox-h">
      <h2 id="inbox-h">What people have sent</h2>
      {status === 'loading' && <Skeleton rows={2} label="Loading messages" />}
      {status === 'error' && <ErrorState message={error} onRetry={reload} />}
      {status === 'ready' && data.feedback.length === 0 && <p className="empty">Nothing yet.</p>}
      {status === 'ready' && data.feedback.length > 0 && (
        <ul className="cards always">
          {data.feedback.map((f) => (
            <li key={f.id}>
              <div className="row-top meta">
                <span>
                  {KINDS.find(([k]) => k === f.kind)?.[1]} · {f.page}
                </span>
                <span>{when(f.at)}</span>
              </div>
              <p className="said">{f.message}</p>
              <div className="row-top meta">
                <span>{f.email ?? 'Deleted account'}</span>
                <button type="button" className="link" onClick={mark(f)}>
                  {f.done_at ? 'Open again' : 'Mark done'}
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

export default function FeedbackPage({ isAdmin, from }) {
  const [kind, setKind] = useState('broken')
  const [message, setMessage] = useState('')
  const [msg, setMsg] = useState({ error: '', ok: '' })

  const send = async (e) => {
    e.preventDefault()
    try {
      const r = await sendFeedback(kind, message, from)
      setMessage('')
      setMsg({ error: '', ok: r.detail })
    } catch (err) {
      setMsg({ error: err.message, ok: '' })
    }
  }

  return (
    <div className="col">
      <form className="card" onSubmit={send} aria-labelledby="fb-h" noValidate>
        <h2 id="fb-h">Tell us what's wrong</h2>
        <p className="hint">
          This app is still being tested. Anything that broke, confused you or was sorted wrongly is worth sending, however
          small. If a statement couldn't be read, name the bank and the kind of file.
        </p>
        <label className="field">
          <span>What is it about?</span>
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            {KINDS.map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Tell us in your own words</span>
          <textarea rows={6} maxLength={4000} value={message} onChange={(e) => setMessage(e.target.value)} placeholder="What did you try to do, and what happened instead?" />
        </label>
        {msg.error && (
          <p className="field-err" role="alert">
            {msg.error}
          </p>
        )}
        <button type="submit" className="primary" disabled={!message.trim()}>
          Send
        </button>
        <p className="ok" aria-live="polite">
          {msg.ok}
        </p>
      </form>
      {isAdmin && <FromTesters />}
    </div>
  )
}
