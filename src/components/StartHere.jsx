export default function StartHere({ onImport, onAlerts }) {
  return (
    <section className="card start" aria-labelledby="start-h">
      <h2 id="start-h">See where your money goes</h2>
      <p>Bring in one bank statement and the app sorts every payment, adds up each month and points out anything unusual.</p>
      <div className="actions">
        <button type="button" className="primary" onClick={onImport}>
          Choose a bank statement
        </button>
        <button type="button" onClick={onAlerts}>
          Paste bank alerts
        </button>
      </div>
      <p className="hint">No statement at hand? Add an expense yourself below.</p>
    </section>
  )
}
