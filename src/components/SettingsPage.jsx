import { useEffect, useState } from 'react'
import {
  addMember,
  cancelInvite,
  changePassword,
  closeWorkspace,
  createApiKey,
  createWorkspace,
  deleteAccount,
  downloadAuditCsv,
  downloadWorkspaceData,
  endOtherSessions,
  endSession,
  listSessions,
  listApiKeys,
  listInvites,
  listMembers,
  removeMember,
  requestEmailCheck,
  revokeApiKey,
  setSummaryEmails,
} from '../lib/api'
import { deviceName } from '../lib/format'
import { useAsync } from '../lib/useAsync'
import { ErrorState, Skeleton } from './StatusStates'

function useMessage() {
  const [msg, setMsg] = useState({ error: '', ok: '' })
  const run = (fn, ok) => async (e) => {
    e?.preventDefault?.()
    try {
      await fn()
      setMsg({ error: '', ok })
    } catch (err) {
      setMsg({ error: err.message, ok: '' })
    }
  }
  const view = (
    <>
      {msg.error && (
        <p className="field-err" role="alert">
          {msg.error}
        </p>
      )}
      <p className="ok" aria-live="polite">
        {msg.ok}
      </p>
    </>
  )
  return { run, view }
}

function People({ workspace, me }) {
  const members = useAsync(() => listMembers(workspace.id), workspace.id)
  const invites = useAsync(() => listInvites(workspace.id), workspace.id)
  const [form, setForm] = useState({ email: '', role: 'member' })
  const { run, view } = useMessage()
  const refresh = () => {
    members.reload()
    invites.reload()
  }
  return (
    <section className="card" aria-labelledby="people-h">
      <h2 id="people-h">People</h2>
      {members.status === 'loading' && <Skeleton rows={1} label="Loading people" />}
      {members.status === 'error' && <ErrorState message={members.error} onRetry={members.reload} />}
      {members.status === 'ready' && (
        <ul className="cards always">
          {members.data.members.map((m) => (
            <li key={m.id} className="row-top">
              <span>
                {m.email} <span className="tag">{m.role}</span>
              </span>
              {m.id !== me.id && (
                <button type="button" className="link" onClick={run(async () => { await removeMember(workspace.id, m.id); refresh() }, 'Removed')}>
                  Remove
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {invites.status === 'ready' && invites.data.invites.length > 0 && (
        <>
          <h3>Waiting to join</h3>
          <ul className="cards always">
            {invites.data.invites.map((i) => (
              <li key={i.id} className="row-top">
                <span>
                  {i.email} <span className="tag">{i.role}</span>
                </span>
                <button type="button" className="link" onClick={run(async () => { await cancelInvite(workspace.id, i.id); refresh() }, 'Invitation cancelled')}>
                  Cancel
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      <form onSubmit={run(async () => {
        const r = await addMember(workspace.id, form.email, form.role)
        setForm({ email: '', role: 'member' })
        refresh()
        return r
      }, 'Done. People without an account get an email invitation.')} noValidate>
        <h3>Add someone</h3>
        <label className="field">
          <span>Email</span>
          <input type="email" value={form.email} onChange={(e) => setForm((f) => ({ ...f, email: e.target.value }))} />
        </label>
        <label className="field">
          <span>Role</span>
          <select value={form.role} onChange={(e) => setForm((f) => ({ ...f, role: e.target.value }))}>
            <option value="member">Member: adds and sorts expenses</option>
            <option value="viewer">Viewer: can only look</option>
            <option value="owner">Owner: also manages people and keys</option>
          </select>
        </label>
        <button type="submit">Add</button>
      </form>
      {view}
    </section>
  )
}

function ApiKeys({ workspace }) {
  const keys = useAsync(() => listApiKeys(workspace.id), workspace.id)
  const [name, setName] = useState('')
  const [fresh, setFresh] = useState(null)
  const { run, view } = useMessage()
  return (
    <section className="card" aria-labelledby="keys-h">
      <h2 id="keys-h">API keys</h2>
      <p className="hint">For scripts and other apps. A key can add and read this workspace's expenses, nothing else.</p>
      {keys.status === 'ready' && (
        <ul className="cards always">
          {keys.data.api_keys.map((k) => (
            <li key={k.id} className="row-top">
              <span>
                {k.name} <code>{k.prefix}…</code> {k.revoked_at && <span className="tag">revoked</span>}
              </span>
              {!k.revoked_at && (
                <button type="button" className="link" onClick={run(async () => { await revokeApiKey(workspace.id, k.id); keys.reload() }, 'Key revoked')}>
                  Revoke
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {fresh && (
        <div className="fresh-key" role="status">
          <p>
            Copy this key now. It won't be shown again:
          </p>
          <code>{fresh}</code>
        </div>
      )}
      <form onSubmit={run(async () => {
        const k = await createApiKey(workspace.id, name)
        setFresh(k.key)
        setName('')
        keys.reload()
      }, '')} noValidate>
        <label className="field">
          <span>Key name</span>
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} placeholder="e.g. Bookkeeping sheet" />
        </label>
        <button type="submit">Create key</button>
      </form>
      {view}
    </section>
  )
}

function CloseWorkspace({ workspace, onClosed }) {
  const [confirm, setConfirm] = useState('')
  const { run, view } = useMessage()
  return (
    <section className="card danger-zone" aria-labelledby="close-h">
      <h2 id="close-h">Close this workspace</h2>
      <p className="hint">This deletes every expense, income row, budget and rule in {workspace.name}. It can't be undone.</p>
      <form onSubmit={run(async () => { await closeWorkspace(workspace.id, confirm); onClosed() }, '')} noValidate>
        <label className="field">
          <span>Type the workspace name to confirm</span>
          <input value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        </label>
        <button type="submit" className="danger" disabled={confirm !== workspace.name}>
          Close workspace
        </button>
      </form>
      {view}
    </section>
  )
}

function YourData({ workspace }) {
  const { run, view } = useMessage()
  return (
    <section className="card" aria-labelledby="data-h">
      <h2 id="data-h">Your data</h2>
      <p className="hint">Download every expense, income line, budget, rule and correction in {workspace.name} as one file.</p>
      <button type="button" onClick={run(() => downloadWorkspaceData(workspace.id), 'Download started')}>
        Download all data
      </button>{' '}
      <button type="button" onClick={run(() => downloadAuditCsv(workspace.id), 'Download started')}>
        Download the activity log
      </button>
      {view}
    </section>
  )
}

// Where this person is signed in. A sign-in ends after an hour without use, or 7 days at most.
function Sessions() {
  const [list, setList] = useState(null)
  const [error, setError] = useState('')
  const load = () =>
    listSessions()
      .then((r) => setList(r.sessions))
      .catch(() => setList(null)) // older servers have no list; the section stays hidden
  useEffect(() => {
    load()
  }, [])
  if (!list) return null
  const act = (fn) => async () => {
    setError('')
    try {
      await fn()
      load()
    } catch (e) {
      setError(e.message)
    }
  }
  return (
    <section className="card" aria-labelledby="sessions-h">
      <h2 id="sessions-h">Where you're signed in</h2>
      <p className="hint">A sign-in ends after an hour without use, or 7 days at most.</p>
      <ul className="cards always">
        {list.map((s) => (
          <li key={s.id} className="row-top">
            <span>
              {deviceName(s.user_agent)}
              <br />
              <span className="hint">
                {s.ip || ''} · last used {new Date((s.last_seen_at || s.created_at) * 1000).toLocaleString('en-NG')}
              </span>
            </span>
            {s.current ? (
              <span className="tag">This one</span>
            ) : (
              <button type="button" className="link" onClick={act(() => endSession(s.id))}>
                End this sign-in
              </button>
            )}
          </li>
        ))}
      </ul>
      {list.length > 1 && (
        <button type="button" onClick={act(endOtherSessions)}>
          End all other sign-ins
        </button>
      )}
      {error && (
        <p className="field-err" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}

function DeleteAccount({ onDeleted }) {
  const [password, setPassword] = useState('')
  const [typed, setTyped] = useState('')
  const { run, view } = useMessage()
  return (
    <section className="card danger-zone" aria-labelledby="delete-h">
      <h2 id="delete-h">Delete your account</h2>
      <p className="hint">
        This deletes your sign-in and every workspace that only you use, with all its records. If you own a business
        workspace other people use, make someone else an owner first. It can't be undone.
      </p>
      <form onSubmit={run(async () => { await deleteAccount(password); onDeleted() }, '')} noValidate>
        <label className="field">
          <span>Your password</span>
          <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        <label className="field">
          <span>Type DELETE to confirm</span>
          <input value={typed} onChange={(e) => setTyped(e.target.value)} />
        </label>
        <button type="submit" className="danger" disabled={typed !== 'DELETE' || !password}>
          Delete my account
        </button>
      </form>
      {view}
    </section>
  )
}

function EmailCheck() {
  const [msg, setMsg] = useState('Not confirmed yet. Open the link we emailed you, so password resets and receipts reach you.')
  const send = async () => {
    try {
      setMsg((await requestEmailCheck()).detail)
    } catch (e) {
      setMsg(e.message)
    }
  }
  return (
    <p className="hint" aria-live="polite">
      {msg}{' '}
      <button type="button" className="link" onClick={send}>
        Send the link again
      </button>
    </p>
  )
}

function Account({ me, onWorkspaceCreated }) {
  const [pw, setPw] = useState({ current: '', next: '' })
  const [emails, setEmails] = useState(me.summary_emails !== false)
  const [wsName, setWsName] = useState('')
  const { run, view } = useMessage()
  return (
    <section className="card" aria-labelledby="account-h">
      <h2 id="account-h">Your account</h2>
      <p className="hint">{me.email}</p>
      {me.email_verified === false && <EmailCheck />}
      <label className="check">
        <input
          type="checkbox"
          checked={emails}
          onChange={(e) => {
            const on = e.target.checked
            setEmails(on)
            run(() => setSummaryEmails(on), on ? 'Summary emails on' : 'Summary emails off')()
          }}
        />
        <span>Email me a monthly summary and budget alerts</span>
      </label>
      <form onSubmit={run(async () => {
        const ws = await createWorkspace(wsName, 'business')
        setWsName('')
        onWorkspaceCreated(ws)
      }, 'Business workspace created')} noValidate>
        <h3>Start a business workspace</h3>
        <label className="field">
          <span>Business name</span>
          <input value={wsName} onChange={(e) => setWsName(e.target.value)} maxLength={80} />
        </label>
        <button type="submit">Create</button>
      </form>
      <form onSubmit={run(async () => {
        await changePassword(pw.current, pw.next)
        setPw({ current: '', next: '' })
      }, 'Password changed. Other devices were signed out.')} noValidate>
        <h3>Change password</h3>
        <label className="field">
          <span>Current password</span>
          <input type="password" autoComplete="current-password" value={pw.current} onChange={(e) => setPw((p) => ({ ...p, current: e.target.value }))} />
        </label>
        <label className="field">
          <span>New password</span>
          <input type="password" autoComplete="new-password" minLength={10} value={pw.next} onChange={(e) => setPw((p) => ({ ...p, next: e.target.value }))} />
        </label>
        <button type="submit">Change password</button>
      </form>
      {view}
    </section>
  )
}

export default function SettingsPage({ workspace, me, onWorkspaceCreated, onWorkspaceClosed, onAccountDeleted }) {
  const isOwner = workspace.role === 'owner'
  return (
    <div className="grid">
      <div className="col">
        <Account me={me} onWorkspaceCreated={onWorkspaceCreated} />
        <Sessions />
        <DeleteAccount onDeleted={onAccountDeleted} />
      </div>
      <div className="col">
        <section className="card">
          <h2>{workspace.name}</h2>
          <p className="hint">
            {workspace.kind === 'business' ? 'Business workspace' : 'Personal workspace'} · you are {workspace.role === 'owner' ? 'an owner' : `a ${workspace.role}`}
          </p>
        </section>
        {isOwner && workspace.kind === 'business' && <People workspace={workspace} me={me} />}
        {isOwner && <ApiKeys workspace={workspace} />}
        {isOwner && <YourData workspace={workspace} />}
        {isOwner && workspace.kind === 'business' && <CloseWorkspace workspace={workspace} onClosed={onWorkspaceClosed} />}
      </div>
    </div>
  )
}
