import { useState } from 'react'
import { importAlerts, importCsv } from '../lib/api'
import { formatNGN } from '../lib/format'

const BANKS = ['auto', 'GTBank', 'Access Bank', 'OPay', 'Kuda', 'Zenith Bank', 'UBA', 'First Bank', 'Moniepoint', 'PalmPay', 'Wema/ALAT']
const MAP_FIELDS = [
  ['date', 'Date column'],
  ['narration', 'Description column'],
  ['debit', 'Money out column'],
  ['credit', 'Money in column'],
  ['amount', 'Single amount column'],
]
const MAX_BYTES = 1_000_000

// An Excel file is sent as base64 text, which the server reads with the same rules as a CSV.
async function toBase64(file) {
  const bytes = new Uint8Array(await file.arrayBuffer())
  let bin = ''
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(bin)
}

const isExcel = (f) => /\.xlsx$/i.test(f.name) || f.type === 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

// What the save left out of the totals, in words.
export function linkedText(r) {
  const parts = []
  if (r?.moved_pairs) parts.push(`${r.moved_pairs} moved between your own accounts`)
  if (r?.reversed_pairs) parts.push(`${r.reversed_pairs} reversed by the bank`)
  return parts.length ? ` Left out of your totals: ${parts.join(' and ')}.` : ''
}

export default function ImportPage({ canWrite, onSaved }) {
  const [text, setText] = useState('')
  const [xlsx, setXlsx] = useState('')
  const [fileName, setFileName] = useState('')
  const [bank, setBank] = useState('auto')
  const [mapping, setMapping] = useState({})
  const [showMap, setShowMap] = useState(false)
  const [preview, setPreview] = useState(null)
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const onFile = async (e) => {
    const f = e.target.files?.[0]
    setError('')
    setPreview(null)
    setResult(null)
    if (!f) return
    if (f.size > MAX_BYTES) {
      setError('That file is over 1 MB. Export a shorter date range and try again.')
      return
    }
    setFileName(f.name)
    if (isExcel(f)) {
      setXlsx(await toBase64(f))
      setText('')
    } else {
      setXlsx('')
      setText(await f.text())
    }
  }

  const cleanMapping = () => {
    const m = Object.fromEntries(Object.entries(mapping).filter(([, v]) => v.trim()))
    return Object.keys(m).length ? m : null
  }

  const run = (save) => async () => {
    setBusy(true)
    setError('')
    try {
      const r = await importCsv(text, { save, bankHint: bank, mapping: cleanMapping(), xlsxBase64: xlsx })
      if (save) {
        setResult(r)
        onSaved?.()
      } else {
        setPreview(r)
        setResult(null)
      }
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card" aria-labelledby="import-h">
      <h2 id="import-h">Import a bank statement</h2>
      <ol className="steps">
        <li>Download your statement as CSV or Excel from your bank's app or internet banking.</li>
        <li>Choose the file, check the preview, then save.</li>
      </ol>
      <label className="field">
        <span>Statement file (CSV or Excel)</span>
        <input type="file" accept=".csv,text/csv,.xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" onChange={onFile} />
      </label>
      {fileName && <p className="hint">Loaded {fileName}</p>}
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
      {error && (
        <p className="field-err" role="alert">
          {error}
        </p>
      )}
      <div className="actions">
        <button type="button" onClick={run(false)} disabled={busy || (!text && !xlsx)}>
          Preview
        </button>
        {canWrite && (
          <button type="button" className="primary" onClick={run(true)} disabled={busy || !preview || preview.imported_count === 0}>
            Save {preview ? preview.imported_count : ''} rows
          </button>
        )}
      </div>
      {preview && !result && (
        <div className="preview" aria-live="polite">
          <p>
            Found {preview.imported_count} rows{preview.transactions[0] ? ` from ${preview.transactions[0].bank}` : ''}.
            {preview.skipped_count > 0 && ` Skipped ${preview.skipped_count} (lines ${preview.skipped.map((s) => s.line).join(', ')}).`}
            {preview.corrected_by_balance_count > 0 &&
              ` ${preview.corrected_by_balance_count} rows were turned round to match the running balance.`}
          </p>
          {preview.imported_count === 0 && (
            <p className="hint">Nothing recognisable. Pick your bank above, or name its columns.</p>
          )}
          <table className="mini">
            <caption className="sr-only">First rows of the statement</caption>
            <thead>
              <tr>
                <th scope="col">Date</th>
                <th scope="col">Description</th>
                <th scope="col">Category</th>
                <th scope="col" className="num">Amount</th>
              </tr>
            </thead>
            <tbody>
              {preview.transactions.slice(0, 8).map((t, i) => (
                <tr key={i}>
                  <td>{t.date}</td>
                  <td>{t.narration}</td>
                  <td>{t.tx_type === 'income' ? 'Income' : t.category}</td>
                  <td className="num">
                    {t.tx_type === 'income' ? '+' : ''}
                    {formatNGN(t.amount_ngn)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {result && (
        <p className="ok" role="status">
          Saved {result.saved_count} expenses and {result.income_saved_count} income rows.
          {result.duplicate_count + result.income_duplicate_count > 0 &&
            ` ${result.duplicate_count + result.income_duplicate_count} were already saved, so they were left alone.`}
          {linkedText(result)}
        </p>
      )}
    </section>
  )
}

// Paste the debit and credit alerts your bank texts or emails you.
export function AlertsImport({ canWrite, onSaved }) {
  const [text, setText] = useState('')
  const [preview, setPreview] = useState(null)
  const [done, setDone] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const run = (save) => async () => {
    setBusy(true)
    setError('')
    try {
      const r = await importAlerts(text, { save })
      if (save) {
        setDone(`Saved ${r.saved_count} expenses and ${r.income_saved_count} income rows.` +
          (r.duplicate_count + r.income_duplicate_count > 0
            ? ` ${r.duplicate_count + r.income_duplicate_count} were already saved.` : '') + linkedText(r))
        setPreview(null)
        setText('')
        onSaved?.()
      } else {
        setPreview(r)
        setDone('')
      }
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card" aria-labelledby="alerts-h">
      <h2 id="alerts-h">Paste bank alerts</h2>
      <p className="hint">
        Copy the debit and credit alerts your bank sends by text or email (GTBank, Access, Zenith, UBA and most others)
        and paste them here, as many as you like. Pasting the same alert twice saves it once. Other texts, like codes,
        are ignored.
      </p>
      <label className="field">
        <span>Alerts</span>
        <textarea rows={8} maxLength={500000} value={text} onChange={(e) => setText(e.target.value)} />
      </label>
      {error && (
        <p className="field-err" role="alert">
          {error}
        </p>
      )}
      <div className="actions">
        <button type="button" onClick={run(false)} disabled={busy || !text.trim()}>
          Read alerts
        </button>
        {canWrite && (
          <button type="button" className="primary" onClick={run(true)} disabled={busy || !preview || preview.imported_count === 0}>
            Save {preview ? preview.imported_count : ''} alerts
          </button>
        )}
      </div>
      {preview && (
        <div className="preview" aria-live="polite">
          <p>
            Read {preview.imported_count} alerts.
            {preview.unread_count > 0 && ` ${preview.unread_count} pieces of text weren't alerts and were left out.`}
          </p>
          <table className="mini">
            <caption className="sr-only">Alerts read</caption>
            <thead>
              <tr>
                <th scope="col">Date</th>
                <th scope="col">Description</th>
                <th scope="col">Category</th>
                <th scope="col" className="num">Amount</th>
              </tr>
            </thead>
            <tbody>
              {preview.transactions.slice(0, 10).map((t, i) => (
                <tr key={i}>
                  <td>{t.date}</td>
                  <td>{t.narration}</td>
                  <td>{t.tx_type === 'income' ? 'Income' : t.category}</td>
                  <td className="num">
                    {t.tx_type === 'income' ? '+' : ''}
                    {formatNGN(t.amount_ngn)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {done && (
        <p className="ok" aria-live="polite">
          {done}
        </p>
      )}
    </section>
  )
}
