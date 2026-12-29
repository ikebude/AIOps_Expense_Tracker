export default function PrivacyPage({ onBack, signedIn }) {
  return (
    <main className="card reading">
      <h2>What we keep, and how to delete it</h2>
      <h3>What we keep</h3>
      <p>
        Your email address, a scrambled copy of your password that can't be turned back into it, and the expenses, income,
        budgets, rules and corrections you add. If you send feedback, we keep that too.
      </p>
      <h3>What we don't keep</h3>
      <p>
        Your bank statement, its password and the alerts you paste. They are read once, the rows you choose to save are kept,
        and the rest is dropped. The app never asks for your bank login, card number or PIN. Don't type them anywhere here.
      </p>
      <h3>Who can see it</h3>
      <p>
        Only you, and the people you add to a business workspace. The person who runs this server can reach its files to keep
        it working, and reads the feedback you send. Your data is never sold or used for adverts.
      </p>
      <h3>How to delete it</h3>
      <p>
        Delete any expense from the list. Delete everything from <strong>Settings</strong>, under “Delete your account”: that
        removes you and every workspace only you use, straight away. Copies in backups go when those backups are replaced. You
        can download everything first from the same page.
      </p>
      <h3>Your rights</h3>
      <p>
        Under the Nigeria Data Protection Act you can ask what we hold about you, have it corrected, or have it deleted. Use
        Feedback in the app, or write to the person who invited you.
      </p>
      <button type="button" onClick={onBack}>
        {signedIn ? 'Back to the app' : 'Back to sign in'}
      </button>
    </main>
  )
}
