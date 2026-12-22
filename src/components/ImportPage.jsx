import { useState } from 'react'
import { importCsv } from '../lib/api'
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

export default function ImportPage({ canWrite, onSaved }) {
  const [text, setText] = useState('')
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
    setText(await f.text())
  }

  const cleanMapping = () => {
    const m = Object.fromEntries(Object.entries(mapping).filter(([, v]) => v.trim()))
    return Object.keys(m).length ? m : null
  }

  const run = (save) => async () => {
    setBusy(true)
    setError('')
    try {
      const r = await importCsv(text, { save, bankHint: bank, mapping: cleanMapping() })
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
        <li>Download your statement as CSV from your bank's app or internet banking.</li>
        <li>Choose the file, check the preview, then save.</li>
      </ol>
      <label className="field">
        <span>Statement file (CSV)</span>
        <input type="file" accept=".csv,text/csv" onChange={onFile} />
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
        <button type="button" onClick={run(false)} disabled={busy || !text}>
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
        </p>
      )}
    </section>
  )
}
