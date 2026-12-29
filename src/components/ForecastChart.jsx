import { formatMonth, formatNGN } from '../lib/format'

// Small viewBox so 12-unit text stays legible when scaled to a 320px phone; CSS caps the desktop size.
const W = 400
const H = 190
const PAD_T = 14
const PAD_B = 40 // month + year labels
const PAD_R = 20
const FONT = 12
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const LEFT = 56 // room for y-axis labels
const compactNGN = (n) =>
  new Intl.NumberFormat('en-NG', { style: 'currency', currency: 'NGN', notation: 'compact', maximumFractionDigits: 1 }).format(n)
// Three figures, so "₦3.02M" and "₦2.97M" don't both read "₦3M".
const roughNGN = (n) =>
  new Intl.NumberFormat('en-NG', { style: 'currency', currency: 'NGN', notation: 'compact', maximumSignificantDigits: 3 }).format(n)
const roundUp = (v) => {
  const p = 10 ** Math.floor(Math.log10(v))
  return [1, 1.2, 1.6, 2, 3, 4, 5, 6, 8, 10].find((s) => v / p <= s) * p
}

export default function ForecastChart({ forecast, demo }) {
  const hist = Object.entries(forecast.actual_monthly_total_ngn ?? forecast.historical_monthly_total_ngn).slice(-9)
  const fc = Object.entries(forecast.forecast_monthly_total_ngn)
  const all = [...hist, ...fc]
  const max = roundUp(Math.max(...all.map(([, v]) => v), 1))
  const x = (i) => LEFT + 14 + (i * (W - LEFT - 14 - PAD_R)) / Math.max(all.length - 1, 1)
  const y = (v) => H - PAD_B - (v / max) * (H - PAD_B - PAD_T)
  const pts = (arr, off) => arr.map(([, v], i) => `${x(i + off)},${y(v)}`).join(' ')
  const joinFc = hist.length ? [hist[hist.length - 1], ...fc] : fc
  const next = fc[0]
  const now = next && next[0] === forecast.this_month
  const off = Math.round(forecast.holdout_wape * 100)

  return (
    <section className="card" aria-labelledby="fc-h">
      <h2 id="fc-h">What's coming</h2>
      {next && (
        <p className="lead">
          {now && forecast.this_month_so_far_ngn >= next[1] ? (
            <>
              You have spent <strong>{roughNGN(forecast.this_month_so_far_ngn)}</strong> so far in {formatMonth(next[0])}. The
              app expected about {roughNGN(next[1])} for the whole month.
            </>
          ) : (
            <>
              {now ? 'By the end of ' : ''}
              {formatMonth(next[0])}
              {now ? ' you may have spent about ' : ' may cost you about '}
              <strong>{roughNGN(next[1])}</strong>.{now && ` So far: ${roughNGN(forecast.this_month_so_far_ngn)}.`}
            </>
          )}
        </p>
      )}
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-labelledby="fc-t fc-d" className="chart">
        <title id="fc-t">Monthly spend and forecast</title>
        <desc id="fc-d">Solid line is what you spent each month, dashed line is what may come.</desc>
        {[0, max / 2, max].map((v) => (
          <g key={v}>
            <line x1={LEFT} x2={W - PAD_R} y1={y(v)} y2={y(v)} stroke="var(--border)" />
            <text x={LEFT - 6} y={y(v) + 4} fontSize={FONT} textAnchor="end" fill="var(--muted)">
              {compactNGN(v)}
            </text>
          </g>
        ))}
        <polyline fill="none" stroke="var(--accent)" strokeWidth="2.5" points={pts(hist, 0)} />
        <polyline
          fill="none"
          stroke="var(--accent-2)"
          strokeWidth="2.5"
          strokeDasharray="6 5"
          points={joinFc.map(([, v], i) => `${x(i + hist.length - (hist.length ? 1 : 0))},${y(v)}`).join(' ')}
        />
        {all.map(([m, v], i) => (
          <g key={m}>
            <circle cx={x(i)} cy={y(v)} r="3.5" fill={i < hist.length ? 'var(--accent)' : 'var(--surface)'} stroke="var(--accent)" strokeWidth="1.5">
              <title>{`${formatMonth(m)}: ${formatNGN(v)}${i < hist.length ? '' : ' (may come)'}`}</title>
            </circle>
            <text x={x(i)} y={H - PAD_B + 18} fontSize={FONT} textAnchor="middle" fill="var(--muted)">
              {MONTHS[Number(m.slice(5, 7)) - 1]}
              {(i === 0 || m.endsWith('-01')) && (
                <tspan x={x(i)} dy={FONT + 3}>
                  {m.slice(0, 4)}
                </tspan>
              )}
            </text>
          </g>
        ))}
      </svg>
      <table className="sr-only">
        <caption>Monthly totals</caption>
        <thead>
          <tr><th scope="col">Month</th><th scope="col">Total</th><th scope="col">Type</th></tr>
        </thead>
        <tbody>
          {hist.map(([m, v]) => (<tr key={m}><td>{formatMonth(m)}</td><td>{formatNGN(v)}</td><td>Spent</td></tr>))}
          {fc.map(([m, v]) => (<tr key={m}><td>{formatMonth(m)}</td><td>{formatNGN(v)}</td><td>May come</td></tr>))}
        </tbody>
      </table>
      <p className="hint">
        Solid line: what you spent. Dashed line: what may come, leaving out unusual one-off payments. Tested on your last
        months, its category guesses were off by about {off}%{demo ? ' (on made-up data)' : ''}, so treat it as a rough guide.
      </p>
    </section>
  )
}
