import { useState } from 'react'
import { importAlerts, importStatement } from '../lib/api'
import { formatDate, formatNGN, linkedText } from '../lib/format'

const BANKS = ['auto', 'GTBank', 'Access Bank', 'OPay', 'Kuda', 'Zenith Bank', 'UBA', 'First Bank', 'Moniepoint', 'PalmPay', 'Wema/ALAT']
const MAP_FIELDS = [
  ['date', 'Date column'],
  ['narration', 'Description column'],
  ['debit', 'Money out column'],
  ['credit', 'Money in column'],
  ['amount', 'Single amount column'],
]
const MAX_BYTES = 6_000_000

const readBase64 = (file) =>
  new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(String(r.result).split(',')[1] ?? '')
    r.onerror = () => reject(new Error("That file couldn't be opened. Choose it again."))
    r.readAsDataURL(file)
  })

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

function BalanceCheck({ check }) {
  if (!check) return null
  if (check.agree === check.checked) {
    return <p className="good">The amounts add up to the running balance on your statement.</p>
  }
  if (check.agree === 0) {
    return (
      <p className="warn">
        The amounts don't fit the balance on your statement. Money in and money out may be the wrong way round, so check
        before you save.
      </p>
    )
  }
  return (
    <p className="warn">
      {plural(check.off.length, 'row')} {check.off.length === 1 ? "doesn't" : "don't"} fit the running balance on your
      statement. {check.off.length === 1 ? 'It is' : 'They are'} marked “check” below.
    </p>
  )
}

function Preview({ data }) {
  const [all, setAll] = useState(false)
  const off = new Set(data.balance_check?.off ?? [])
  const rows = data.transactions.map((t, i) => ({ ...t, check: off.has(i) }))
  const first = all ? rows : rows.filter((r, i) => i < 8 || r.check).slice(0, 30)
  const bank = data.transactions[0]?.bank
  return (
    <div className="preview" aria-live="polite">
      <p>
        Found {data.imported_count} rows{bank && bank !== 'Unknown' ? ` from ${bank}` : ''}.
      </p>
      {data.imported_count === 0 && (
        <p className="hint">Nothing recognisable. Pick your bank above, or name its columns.</p>
      )}
      {data.corrected_by_balance_count > 0 && (
        <p className="hint">
          {plural(data.corrected_by_balance_count, 'row')} {data.corrected_by_balance_count === 1 ? 'was' : 'were'} the wrong way
          round. The running balance on your statement shows which way the money went, so we turned{' '}
          {data.corrected_by_balance_count === 1 ? 'it' : 'them'} round.
        </p>
      )}
      {data.imported_count > 0 && <BalanceCheck check={data.balance_check} />}
      {data.skipped_count > 0 && (
        <p className="hint">
          Left out {data.skipped_count}:{' '}
          {[...new Set(data.skipped.map((s) => s.reason))].join('; ')} (
          {data.skipped.length > 8 ? `the first is number ${data.skipped[0].line}` : `number ${data.skipped.map((s) => s.line).join(', ')}`}).
        </p>
      )}
      {rows.length > 0 && (
        <table className="mini stack" role="table">
          <caption className="sr-only">Rows found</caption>
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col">Description</th>
              <th scope="col">Category</th>
              <th scope="col" className="num">Amount</th>
            </tr>
          </thead>
          <tbody>
            {first.map((t, i) => (
              <tr key={i} role="row">
                <td role="cell" className="nowrap">{formatDate(t.date)}</td>
                <td role="cell">
                  {t.narration}
                  {t.check && <span className="tag">check</span>}
                  {t.similar && <span className="tag">already have this?</span>}
                </td>
                <td role="cell">{t.tx_type === 'income' ? 'Income' : t.category}</td>
                <td role="cell" className="num">
                  {t.tx_type === 'income' ? '+' : ''}
                  {formatNGN(t.amount_ngn)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {rows.length > first.length && (
        <button type="button" className="link" onClick={() => setAll(true)}>
          Show all {rows.length}
        </button>
      )}
    </div>
  )
}

export default function ImportPage({ canWrite, onSaved, onDone, start = 'file' }) {
  const [way, setWay] = useState(start)
  const [file, setFile] = useState(null)
  const [fileBox, setFileBox] = useState(0) // a new key empties the file box, so the same file can be chosen again
  const [password, setPassword] = useState('')
  const [locked, setLocked] = useState(false)
  const [alerts, setAlerts] = useState('')
  const [alertDate, setAlertDate] = useState('')
  const [bank, setBank] = useState('auto')
  const [mapping, setMapping] = useState({})
  const [showMap, setShowMap] = useState(false)
  const [preview, setPreview] = useState(null)
  const [skipSimilar, setSkipSimilar] = useState(true)
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')

  const clear = () => {
    setError('')
    setPreview(null)
    setResult(null)
  }

  const cleanMapping = () => {
    const m = Object.fromEntries(Object.entries(mapping).filter(([, v]) => v.trim()))
    return Object.keys(m).length ? m : null
  }

  const send = async (save, now = {}) => {
    const f = now.file ?? file
    setBusy(save ? 'save' : 'read')
    setError('')
    try {
      const r =
        way === 'file'
          ? await importStatement(f.data, { save, password, bankHint: bank, mapping: cleanMapping(), skipSimilar })
          : await importAlerts(alerts, { save, defaultDate: alertDate, skipSimilar })
      setLocked(false)
      if (save) {
        setResult(r)
        onSaved?.()
      } else {
        setPreview(r)
        setResult(null)
      }
    } catch (e) {
      if (e.status === 423) setLocked(true)
      setError(e.message)
    } finally {
      setBusy('')
    }
  }

  const onFile = async (e) => {
    const f = e.target.files?.[0]
    clear()
    setLocked(false)
    setPassword('')
    if (!f) return
    if (f.size > MAX_BYTES) {
      setError('That file is over 6 MB. Download a shorter date range and try again.')
      return
    }
    try {
      const chosen = { name: f.name, data: await readBase64(f) }
      setFile(chosen)
      await send(false, { file: chosen })
    } catch (err) {
      setError(err.message)
    }
  }

  const choose = (w) => () => {
    clear()
    setWay(w)
  }

  const similar = preview?.similar_count ?? 0
  const saving = preview ? preview.imported_count - (skipSimilar ? similar : 0) : 0
  const ready = way === 'file' ? file : alerts.trim().length > 10

  return (
    <section className="card" aria-labelledby="import-h">
      <h2 id="import-h">Bring in your spending</h2>
      <div className="ways" role="group" aria-label="Where from">
        <button type="button" aria-pressed={way === 'file'} onClick={choose('file')}>
          Bank statement
        </button>
        <button type="button" aria-pressed={way === 'alerts'} onClick={choose('alerts')}>
          Bank alerts
        </button>
      </div>
      {way === 'file' ? (
        <>
          <p className="hint">
            Download your statement from your bank's app as PDF, Excel or CSV, then choose it here. The file is read once and
            never kept.
          </p>
          <label className="field">
            <span>Statement file (PDF, Excel or CSV)</span>
            <input key={fileBox} type="file" accept=".pdf,.xlsx,.xls,.csv,application/pdf,text/csv" onChange={onFile} />
          </label>
          {locked && (
            <label className="field">
              <span>Password for this PDF</span>
              <input type="password" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} />
              <small className="hint">Your bank sends it with the statement. It is used once and never kept.</small>
            </label>
          )}
          {file && (
            <>
              <label className="field">
                <span>Bank</span>
                <select value={bank} onChange={(e) => setBank(e.target.value)}>
                  {BANKS.map((b) => (
                    <option key={b} value={b}>
                      {b === 'auto' ? 'Work it out from the file' : b}
                    </option>
                  ))}
                </select>
              </label>
              <button type="button" className="link" onClick={() => setShowMap((v) => !v)} aria-expanded={showMap}>
                {showMap ? 'Hide column names' : 'My bank uses different column names'}
              </button>
              {showMap && (
                <fieldset className="mapping">
                  <legend>Type the column names exactly as they appear in your file</legend>
                  {MAP_FIELDS.map(([k, label]) => (
                    <label key={k} className="field">
                      <span>{label}</span>
                      <input value={mapping[k] ?? ''} maxLength={60} onChange={(e) => setMapping((m) => ({ ...m, [k]: e.target.value }))} />
                    </label>
                  ))}
                </fieldset>
              )}
            </>
          )}
        </>
      ) : (
        <>
          <p className="hint">
            Copy the debit and credit messages your bank sends and paste them here, as many as you like. The app picks out the
            amount, the date and who you paid.
          </p>
          <label className="field">
            <span>Paste your bank alerts</span>
            <textarea
              rows={7}
              maxLength={100000}
              value={alerts}
              onChange={(e) => {
                setAlerts(e.target.value)
                clear()
              }}
              placeholder={'Acct: ***4321\nAmt: NGN5,000.00 DR\nDesc: POS PURCHASE SHOPRITE LEKKI\nDate: 14-NOV-2026\nAvail Bal: NGN87,450.20'}
            />
          </label>
          <label className="field">
            <span>Date for alerts that don't show one (optional)</span>
            <input type="date" value={alertDate} onChange={(e) => setAlertDate(e.target.value)} />
          </label>
        </>
      )}
      {error && (
        <p className="field-err" role="alert">
          {error}
        </p>
      )}
      {preview && !result && <Preview key={preview.imported_count} data={preview} />}
      {preview && !result && similar > 0 && canWrite && (
        <label className="check">
          <input type="checkbox" checked={skipSimilar} onChange={(e) => setSkipSimilar(e.target.checked)} />
          <span>
            Leave out {similar} that {similar === 1 ? 'matches' : 'match'} the date and amount of something you already have
          </span>
        </label>
      )}
      {!result && (
        <div className="actions">
          <button type="button" className={preview ? '' : 'primary'} onClick={() => send(false)} disabled={Boolean(busy) || !ready}>
            {busy === 'read' ? 'Reading…' : preview ? 'Read again' : 'Preview'}
          </button>
          {canWrite && preview && preview.imported_count > 0 && (
            <button type="button" className="primary" onClick={() => send(true)} disabled={Boolean(busy) || saving === 0}>
              {busy === 'save' ? 'Saving…' : `Save ${plural(saving, 'row')}`}
            </button>
          )}
        </div>
      )}
      {result && (
        <>
          <p className="ok" role="status">
            Saved {plural(result.saved_count, 'expense')} and {plural(result.income_saved_count, 'income row')}.
            {result.duplicate_count + result.income_duplicate_count > 0 &&
              ` ${result.duplicate_count + result.income_duplicate_count} were already saved, so they were left alone.`}
            {linkedText(result)}
          </p>
          <div className="actions">
            {onDone && (
              <button type="button" className="primary" onClick={onDone}>
                See where it went
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                clear()
                setFile(null)
                setFileBox((n) => n + 1)
                setAlerts('')
              }}
            >
              Bring in more
            </button>
          </div>
        </>
      )}
    </section>
  )
}
