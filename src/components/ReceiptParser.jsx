import { useState } from 'react'
import { parseReceipt } from '../lib/api'

export default function ReceiptParser({ onParsed }) {
  const [text, setText] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const run = async () => {
    if (!text.trim()) return
    setBusy(true)
    setError('')
    try {
      onParsed(await parseReceipt(text))
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card" aria-labelledby="receipt-h">
      <h2 id="receipt-h">Got a receipt?</h2>
      <p className="hint">Paste the words from an emailed or OPay receipt and the form above fills itself in. It does not read images or photos yet.</p>
      <label className="field">
        <span>Receipt text</span>
        <textarea rows={4} value={text} onChange={(e) => setText(e.target.value)} maxLength={10000} />
      </label>
      {error && <p className="field-err" role="alert">{error}</p>}
      <button type="button" onClick={run} disabled={busy}>
        Fill in the form
      </button>
    </section>
  )
}
