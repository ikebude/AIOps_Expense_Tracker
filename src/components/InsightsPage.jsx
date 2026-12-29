import { useEffect, useState } from 'react'
import { getRecurring, getTaxYear } from '../lib/api'
import { formatDate, formatNGN } from '../lib/format'

// Charges that come back every month, price rises first.
function Repeats() {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    getRecurring().then(setData).catch((e) => setError(e.message))
  }, [])
  return (
    <section className="card" aria-labelledby="repeats-h">
      <h2 id="repeats-h">Charges that repeat</h2>
      <p className="hint">Merchants that charged you in at least three months for about the same amount.</p>
      {error && (
        <p className="field-err" role="alert">
          {error}
        </p>
      )}
      {data && data.recurring.length === 0 && <p className="hint">None yet. They show once three months are imported.</p>}
      {data && data.recurring.length > 0 && (
        <>
          <p>
            About <strong>{formatNGN(data.yearly_total_ngn)}</strong> a year.
          </p>
          <table className="mini stack">
            <caption className="sr-only">Repeating charges</caption>
            <thead>
              <tr>
                <th scope="col">Merchant</th>
                <th scope="col" className="num">Usually</th>
                <th scope="col" className="num">Last time</th>
                <th scope="col">Note</th>
              </tr>
            </thead>
            <tbody>
              {data.recurring.map((r) => (
                <tr key={r.merchant}>
                  <td>{r.merchant}</td>
                  <td className="num">{formatNGN(r.usual_ngn)}</td>
                  <td className="num">{formatNGN(r.latest_ngn)}</td>
                  <td>{r.price_rise_pct ? <span className="badge">Up {r.price_rise_pct}%</span> : `${r.months} months`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  )
}

// The year's money for the personal income tax return, and a rough estimate.
function TaxYear() {
  const [year, setYear] = useState('')
  const [deductions, setDeductions] = useState('')
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const load = async (y = year) => {
    setError('')
    try {
      setData(await getTaxYear(y || undefined, Number(String(deductions).replace(/[^0-9.]/g, '')) || 0))
    } catch (e) {
      setError(e.message)
    }
  }
  useEffect(() => {
    // Deferred so the first fetch isn't a synchronous state change inside the effect.
    const t = setTimeout(() => load(''), 0)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  return (
    <section className="card" aria-labelledby="tax-h">
      <h2 id="tax-h">Tax year</h2>
      <p className="hint">
        Everyone with income, the self-employed too, files a personal income tax return by 31 March for the year
        before. Bank records count as proof of income. This adds up what you have here.
      </p>
      <div className="actions">
        <label className="field">
          <span>Year</span>
          <input inputMode="numeric" maxLength={4} value={year} placeholder={data ? String(data.year) : ''}
            onChange={(e) => setYear(e.target.value.replace(/\D/g, ''))} />
        </label>
        <label className="field">
          <span>Pension, NHF and life assurance paid (₦)</span>
          <input inputMode="decimal" value={deductions} onChange={(e) => setDeductions(e.target.value)} />
        </label>
        <button type="button" onClick={() => load()}>
          Work it out
        </button>
      </div>
      {error && (
        <p className="field-err" role="alert">
          {error}
        </p>
      )}
      {data && (
        <>
          <div className="stats">
            <div>
              <p className="stat-label">Income in {data.year}</p>
              <p className="stat-value">{formatNGN(data.income_ngn)}</p>
            </div>
            <div>
              <p className="stat-label">Rent paid</p>
              <p className="stat-value">{formatNGN(data.rent_paid_ngn)}</p>
            </div>
            <div>
              <p className="stat-label">Bank charges</p>
              <p className="stat-value">{formatNGN(data.bank_charges_ngn)}</p>
            </div>
            <div>
              <p className="stat-label">Estimated tax</p>
              <p className="stat-value">{formatNGN(data.estimate.tax_ngn)}</p>
            </div>
          </div>
          <p>
            Rent relief {formatNGN(data.estimate.rent_relief_ngn)}; tax worked out on{' '}
            {formatNGN(data.estimate.chargeable_ngn)}. The return for {data.year} is due on {formatDate(data.return_due)}
            {data.days_to_due > 0 ? `, in ${data.days_to_due} days.` : '.'}
          </p>
          {data.income_by_source.length > 0 && (
            <table className="mini">
              <caption>Income by source</caption>
              <tbody>
                {data.income_by_source.slice(0, 10).map((s) => (
                  <tr key={s.source}>
                    <td>{s.source}</td>
                    <td className="num">{formatNGN(s.total_ngn)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p className="hint">{data.note}</p>
        </>
      )}
    </section>
  )
}

export default function InsightsPage() {
  return (
    <>
      <Repeats />
      <TaxYear />
    </>
  )
}
