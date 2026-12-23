# Security

How the AIOps Expense Tracker protects the money records people keep in it, and what the
person running the server still has to do.

## Reporting a problem

Email precious.ikebude@outlook.com with "Security" in the subject. Please don't open a public issue
for a security problem.

## What the app does

**Accounts and access**
- Passwords are stored as scrypt hashes. Session tokens and API keys are stored only as SHA-256 hashes,
  so a copy of the database does not let anyone sign in.
- Sign-in attempts are slowed down per email address, and sign-up, sign-in and password reset have their
  own rate limit.
- Every expense, income line, budget, rule and correction belongs to one workspace. Every database call
  filters by workspace, and asking for a workspace you're not a member of answers "not found".
- Roles: owners manage members, keys and the workspace; members add and edit; viewers only read.

**Requests**
- Request bodies are capped at 64 KB, with larger caps only where needed (a bank statement 2 MB, a
  receipt photo about 7 MB, an anomaly batch 4.5 MB). The cap is checked while the body arrives, so a
  request with no Content-Length can't get around it.
- Every API answer carries `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: no-referrer` and a strict Content-Security-Policy. Answers under `/v1/` are marked
  `Cache-Control: no-store`, so money figures don't sit in shared or browser caches.
- An unexpected error answers with a plain "Something went wrong" and is written to the server log;
  file paths, SQL and stack traces never reach the caller.
- Sign-in uses bearer tokens in a header, never cookies, so cross-site request forgery doesn't apply.
- CSV and Excel downloads neutralise cells that start with `=`, `+`, `-` or `@`, so a merchant name
  can't run a formula when the file is opened. The Excel writer only ever writes text and numbers.
- The web app's server (`deploy/nginx.conf.template`) sends a Content-Security-Policy that lets the page
  load only its own files and call only its own API, and hides the nginx version.

**Your data**
- Bank statements are never stored. The app reads the file, saves the parsed rows you choose to save,
  and throws the file away.
- An owner can download everything in a workspace as one JSON file: `GET /v1/workspaces/{id}/data`
  (Settings → Download all data).
- Anyone can delete their account: `POST /v1/me/delete` with their password and the word DELETE.
  Workspaces where they are the only member are deleted with all their records and the workspace's
  trained model. If they are the only owner of a workspace other people use, they're asked to make
  someone else an owner first. The audit log keeps a record that the account was deleted.

**Checks that run on every change** (GitHub Actions)
- 120+ tests, including hostile requests (oversized and malformed bodies, someone else's workspace id,
  errors that must not leak details, statement text built to make parsing slow).
- `pip-audit` on the Python packages and `npm audit` on the web packages.
- A speed check with 5,000 expenses (`python -m ml.speed --check`).
- The web app's Docker image is built and its security headers are checked.
- Actions are pinned to exact versions; the workflow can only read the repository.

## What the person running the server must do

- **Disk encryption.** The two SQLite files (`EXPENSES_DB_PATH`, `CONTROL_DB_PATH`) are not encrypted by
  the app. Put them on an encrypted disk (most cloud providers turn this on by default; check).
- **Encrypted backups.** `python -m ml.backup` makes a consistent copy of both databases and the models
  (the files are readable only by the app user). Encrypt the copies you take off the server and keep
  them somewhere else; `python -m ml.backup drill` checks the newest one opens. See docs/GOING_LIVE.md.
- **HTTPS only.** Put the API and the web app behind HTTPS (for example Caddy or a load balancer), and set
  `ALLOWED_ORIGINS` and `API_ORIGIN` to the real https addresses.
- **Secrets.** Keep `.env` out of git. Use a long random `EXPENSE_API_KEY` if you use it at all, and
  SMTP credentials from your email provider.
- **Payments.** Keep `EXPENSE_PAYSTACK_SECRET_KEY` in `deploy/.env` (mode 600). The webhook only accepts
  events signed with it, checks the amount and currency against the payment it started, and ignores repeats.
  People are only ever sent to a `*.paystack.com` checkout page.
- **One server process for sign-in limits.** Sign-in throttling is kept in memory. With several API
  processes, move it to Redis first, or a person could get several times the allowed tries.
