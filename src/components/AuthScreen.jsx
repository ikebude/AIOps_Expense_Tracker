import { useEffect, useState } from 'react'
import {
  API_BASE,
  acceptInvite,
  confirmEmail,
  confirmPasswordReset,
  login,
  requestPasswordReset,
  signup,
} from '../lib/api'

// Links in our emails put the one-time token after '#', so it never reaches a server log.
function readLink() {
  const m = /^#(reset|verify|invite)=([A-Za-z0-9_-]{10,200})$/.exec(window.location.hash || '')
  return m ? { kind: m[1], token: m[2] } : null
}

const clearLink = () => {
  try {
    window.history.replaceState(null, '', window.location.pathname + window.location.search)
  } catch {
    window.location.hash = ''
  }
}

export default function AuthScreen({ onSignedIn }) {
  const [link] = useState(readLink)
  const [mode, setMode] = useState(link?.kind === 'reset' ? 'reset' : link?.kind === 'invite' ? 'invite' : 'signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (link?.kind !== 'verify') return
    confirmEmail(link.token)
      .then((r) => setNote(r.detail))
      .catch((e) => setError(e.message))
      .finally(clearLink)
  }, [link])

  const run = (fn) => async (e) => {
    e.preventDefault()
    setError('')
    setNote('')
    setBusy(true)
    try {
      await fn()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const doSignIn = run(async () => {
    const r = await login(email, password)
    onSignedIn(r.token, r.workspaces)
  })
  const doSignUp = run(async () => {
    const r = await signup(email, password)
    onSignedIn(r.token, r.workspaces)
  })
  const doForgot = run(async () => {
    const r = await requestPasswordReset(email)
    setNote(r.detail)
  })
  const doReset = run(async () => {
    const r = await confirmPasswordReset(link.token, password)
    clearLink()
    setPassword('')
    setMode('signin')
    setNote(r.detail)
  })
  const doInvite = run(async () => {
    const r = await acceptInvite(link.token, password)
    clearLink()
    if (r.token) {
      onSignedIn(r.token, [{ ...r.workspace, role: 'member', kind: 'business', suspended: false }])
    } else {
      setMode('signin')
      setNote(r.detail)
    }
  })

  const titles = {
    signin: 'Sign in',
    signup: 'Create your account',
    forgot: 'Reset your password',
    reset: 'Choose a new password',
    invite: 'Join the workspace',
  }
  const submit = { signin: doSignIn, signup: doSignUp, forgot: doForgot, reset: doReset, invite: doInvite }[mode]
  const needsEmail = ['signin', 'signup', 'forgot'].includes(mode)
  const needsPassword = mode !== 'forgot'

  return (
    <main className="auth">
      {(mode === 'signin' || mode === 'signup') && (
        <div className="intro">
          <h2>See where your naira goes</h2>
          <p>
            Choose a bank statement or paste your bank alerts. The app sorts every payment, adds up your months, warns you
            before a budget runs out and shows what next month may look like.
          </p>
        </div>
      )}
      <form className="card" onSubmit={submit} aria-labelledby="auth-h" noValidate>
        <h2 id="auth-h">{titles[mode]}</h2>
        {mode === 'invite' && (
          <p className="hint">New here? Choose a password. Already have an account? Leave it empty and sign in after.</p>
        )}
        {needsEmail && (
          <label className="field">
            <span>Email</span>
            <input type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </label>
        )}
        {needsPassword && (
          <label className="field">
            <span>Password</span>
            <input
              type="password"
              autoComplete={mode === 'signin' ? 'current-password' : 'new-password'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              minLength={10}
              required={mode !== 'invite'}
            />
            {mode !== 'signin' && <small className="hint">At least 10 characters.</small>}
          </label>
        )}
        {mode === 'signup' && (
          <p className="hint">
            The app never asks for your bank login, card or PIN.{' '}
            By creating an account you accept the <a href={`${API_BASE}/legal/terms`} target="_blank" rel="noreferrer">terms</a>. See{' '}
            <a href={`${API_BASE}/legal/privacy`} target="_blank" rel="noreferrer">what we keep and how to delete it</a>.
          </p>
        )}
        {error && (
          <p className="field-err" role="alert">
            {error}
          </p>
        )}
        {note && <p className="ok">{note}</p>}
        <button type="submit" className="primary" disabled={busy}>
          {busy ? 'Please wait…' : titles[mode]}
        </button>
        <p className="auth-links">
          {mode !== 'signin' && (
            <button type="button" className="link" onClick={() => setMode('signin')}>
              I have an account
            </button>
          )}
          {mode !== 'signup' && mode !== 'invite' && mode !== 'reset' && (
            <button type="button" className="link" onClick={() => setMode('signup')}>
              Create an account
            </button>
          )}
          {mode === 'signin' && (
            <button type="button" className="link" onClick={() => setMode('forgot')}>
              Forgot password
            </button>
          )}
        </p>
      </form>
    </main>
  )
}
