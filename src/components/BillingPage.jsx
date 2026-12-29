import { useEffect, useState } from 'react'
import {
  clearPaymentReference,
  getBilling,
  getWorkspaceId,
  pendingPaymentReference,
  startCheckout,
  verifyPayment,
} from '../lib/api'
import { formatNGN } from '../lib/format'
import { useAsync } from '../lib/useAsync'
import { ErrorState, Skeleton } from './StatusStates'

const day = (seconds) =>
  new Date(seconds * 1000).toLocaleDateString('en-NG', { day: 'numeric', month: 'short', year: 'numeric' })

function Usage({ label, used, limit }) {
  const over = used >= limit
  return (
    <li className={`budget ${over ? 'over' : ''}`}>
      <div className="row-top">
        <strong>{label}</strong>
        <span>
          {used.toLocaleString()} of {limit.toLocaleString()}
        </span>
      </div>
      <progress max={limit} value={Math.min(used, limit)} aria-label={`${label}: ${used} of ${limit}`} />
    </li>
  )
}

export default function BillingPage({ isOwner }) {
  const ws = getWorkspaceId()
  const { status, data, error, reload } = useAsync(() => getBilling(ws), ws)
  const [months, setMonths] = useState('1')
  const [msg, setMsg] = useState({ error: '', ok: '' })
  const [busy, setBusy] = useState('')

  // Back from Paystack: check the payment once.
  useEffect(() => {
    const ref = pendingPaymentReference()
    if (!ref || !isOwner) return undefined
    let alive = true
    verifyPayment(ws, ref)
      .then((s) => {
        if (!alive) return
        clearPaymentReference()
        const paid = (s.payments || []).some((p) => p.reference === ref && p.status === 'paid')
        setMsg(paid ? { error: '', ok: `Payment received. You're on ${s.plan.name}.` } : { error: 'Paystack has not confirmed this payment yet. Check again in a minute.', ok: '' })
        reload()
      })
      .catch((e) => alive && setMsg({ error: e.message, ok: '' }))
    return () => {
      alive = false
    }
  }, [ws, isOwner, reload])

  const upgrade = async (plan) => {
    setBusy(plan)
    try {
      const { authorization_url: url } = await startCheckout(ws, plan, Number(months) || 1)
      // The server only returns Paystack's own checkout address.
      if (!/^https:\/\/[a-z0-9.-]+\.paystack\.com\//.test(url)) throw new Error('Unexpected payment address')
      window.location.assign(url)
    } catch (e) {
      setMsg({ error: e.message, ok: '' })
      setBusy('')
    }
  }

  return (
    <div className="col">
      <section className="card" aria-labelledby="billing-h">
        <h2 id="billing-h">Billing</h2>
        {status === 'loading' && <Skeleton rows={2} label="Loading your plan" />}
        {status === 'error' && <ErrorState message={error} onRetry={reload} />}
        {status === 'ready' && (
          <>
            <p>
              You're on <strong>{data.plan.name}</strong>
              {data.current_period_end && !data.lapsed && <> until {day(data.current_period_end)}</>}.
              {data.lapsed && ' Your paid plan has ended, so the free limits apply.'}
            </p>
            <ul className="budgets">
              <Usage label="Expenses added this month" used={data.usage.expenses} limit={data.plan.expenses_per_month} />
              <Usage label="People" used={data.usage.people} limit={data.plan.people} />
            </ul>
            {!data.enforced && <p className="hint">Nobody is charged or stopped while the app is being tested.</p>}
          </>
        )}
        {msg.error && (
          <p className="field-err" role="alert">
            {msg.error}
          </p>
        )}
        <p className="ok" aria-live="polite">
          {msg.ok}
        </p>
      </section>
      {status === 'ready' && (
        <section className="card" aria-labelledby="plans-h">
          <h2 id="plans-h">Plans</h2>
          <ul className="cards always">
            {data.plans.map((p) => (
              <li key={p.code} className="row-top">
                <span>
                  <strong>{p.name}</strong>
                  <br />
                  {p.price_ngn ? `₦${p.price_ngn.toLocaleString()} a month` : 'Free'} · {p.expenses_per_month.toLocaleString()} expenses a
                  month · {p.people} {p.people === 1 ? 'person' : 'people'}
                </span>
                {p.code === data.plan.code ? (
                  <span className="tag">Current</span>
                ) : (
                  isOwner &&
                  data.payments_enabled &&
                  p.price_ngn > 0 && (
                    <button type="button" onClick={() => upgrade(p.code)} disabled={busy !== ''}>
                      {busy === p.code ? 'Opening Paystack…' : `Pay for ${p.name}`}
                    </button>
                  )
                )}
              </li>
            ))}
          </ul>
          {isOwner && data.payments_enabled && (
            <label className="field">
              <span>Pay for</span>
              <select value={months} onChange={(e) => setMonths(e.target.value)}>
                {(data.terms || [{ months: 1, pay_for_months: 1 }]).map((t) => (
                  <option key={t.months} value={t.months}>
                    {t.months === 1 ? '1 month' : t.pay_for_months < t.months ? `${t.months} months (pay for ${t.pay_for_months})` : `${t.months} months`}
                  </option>
                ))}
              </select>
            </label>
          )}
          <p className="hint">
            {data.payments_enabled
              ? "You pay on Paystack. Each payment adds the months you choose; paying early adds to the days you have left. Plans don't renew by themselves: owners get an email 7, 3 and 1 days before the end."
              : "You can't pay yet: everything is free while the app is being tested."}
            {!isOwner && ' Only an owner of this workspace can pay.'}
          </p>
          {isOwner && data.payments?.length > 0 && (
            <>
              <h3>Payments</h3>
              <ul className="cards always">
                {data.payments.map((p) => (
                  <li key={p.reference} className="row-top">
                    <span>
                      {day(p.created_at)} · {formatNGN(p.amount_kobo / 100)}
                    </span>
                    <span className="tag">{p.status}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      )}
    </div>
  )
}
