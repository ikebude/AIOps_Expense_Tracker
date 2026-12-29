import { formatMonth, formatNGN } from '../lib/format'

export default function SummaryCards({ summary, month, onMonth }) {
  const top = summary.by_category.slice(0, 3)
  const change = summary.change_pct
  const left = summary.left_out
  const charges = summary.bank_charges
  return (
    <section aria-labelledby="summary-h" className="card">
      <h2 id="summary-h">Monthly summary</h2>
      {summary.available_months.length > 0 && (
        <label className="field">
          <span>Month</span>
          <select value={month ?? summary.month ?? ''} onChange={(e) => onMonth(e.target.value)}>
            {summary.available_months.map((m) => (
              <option key={m} value={m}>
                {formatMonth(m)}
              </option>
            ))}
          </select>
        </label>
      )}
      <div className="stats">
        <div>
          <p className="stat-label">Total spent</p>
          <p className="stat-value">{formatNGN(summary.total_ngn)}</p>
        </div>
        <div>
          <p className="stat-label">Expenses</p>
          <p className="stat-value">{summary.count}</p>
        </div>
        {summary.income_ngn > 0 && (
          <>
            <div>
              <p className="stat-label">Income</p>
              <p className="stat-value">{formatNGN(summary.income_ngn)}</p>
            </div>
            <div>
              <p className="stat-label">{summary.net_ngn >= 0 ? 'Left over' : 'Overspent'}</p>
              <p className="stat-value">{formatNGN(Math.abs(summary.net_ngn))}</p>
            </div>
          </>
        )}
        <div>
          <p className="stat-label">Against the month before</p>
          <p className="stat-value">
            {change === null || change === undefined
              ? 'Nothing yet'
              : `${change > 0 ? '▲' : change < 0 ? '▼' : '='} ${Math.abs(change).toFixed(1)}%`}
          </p>
        </div>
      </div>
      {left && (left.moved_count > 0 || left.reversed_count > 0) && (
        <p className="hint">
          Left out of these totals:
          {left.moved_count > 0 && ` ${formatNGN(left.moved_ngn)} moved between your own accounts`}
          {left.moved_count > 0 && left.reversed_count > 0 && ' and'}
          {left.reversed_count > 0 && ` ${formatNGN(left.reversed_ngn)} the bank reversed`}.
        </p>
      )}
      {charges && charges.count > 0 && (
        <p className="hint">
          Bank charges this month: <strong>{formatNGN(charges.total_ngn)}</strong> in {charges.count} charges
          {charges.by_kind?.stamp_duty ? `, ${charges.by_kind.stamp_duty.count} of them stamp duty` : ''}.
        </p>
      )}
      {top.length > 0 && (
        <>
          <h3>Top categories</h3>
          <ol className="top-cats">
            {top.map((c) => (
              <li key={c.category}>
                <span>{c.category}</span> <strong>{formatNGN(c.total_ngn)}</strong>
              </li>
            ))}
          </ol>
        </>
      )}
    </section>
  )
}
