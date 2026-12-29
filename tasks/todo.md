# SaaS rebuild plan (2026-12-22)

Goal: turn the single-user tracker into a hosted product people sign up for, with each
person's money kept apart, a business mode with several members, billing and a live address.
Each stage is one pull request, stacked, CI green before the next. Owner checks in at the plan
(this file) before implementation starts.

## Stage 1: clean house (done 2026-12-22)
- [x] Pin GitHub Actions to commit SHAs; add Dependabot for pip, npm and actions
- [x] Rate limiter forgets idle visitors (bounded memory) - audit Low
- [x] A CSV row with no date is rejected with a clear message, not given today's date - audit Low
- [x] Expense dates bounded (2000-01-01 .. today + 1 year) - audit Info
- [x] Neutralise spreadsheet formulas in narrations before any export - audit Low
- [x] One settings module with a startup check; .env.example refreshed

Review: also found "Trans Date" (no dot) and "Value Date" headers were not read as dates, so
those rows silently got today's date. Fixed with the same change; skipped rows are now reported
by line number and reason only.

## Stage 2: accounts and data kept apart (built 2026-12-22)
- [x] Sign-up, email check, login, password reset, sessions (bearer tokens, so no CSRF) plus workspace API keys
- [x] Every expense, correction and budget belongs to a workspace; every query filters by it
- [x] Workspace types: personal (one person) and business (owner, member, viewer roles, invites)
- [x] Reads now need login - closes the audit's open-reads finding
- [x] Admin console: workspaces, users, plan, disable
- [x] Migration that moves the old single store into a first workspace

Review: control plane ported from LoanLens (scrypt, hashed tokens and keys, audit log, outbox).
The shared model now learns only from the server owner's corrections; every workspace's corrections
are stored for stage 4. Old EXPENSE_API_KEY opens only the "Before accounts" workspace.

## Stage 3: better imports (built 2026-12-22)
- [x] Parser tests on realistic exports for GTBank, Access, OPay, Kuda (shapes only, no real data
      unless the owner gives his own statements)
- [x] More banks: Zenith, UBA, First Bank, Moniepoint, PalmPay, Wema/ALAT (column-mapping fallback for
      unknown layouts)
- [x] Duplicate detection on re-import
- [x] Receipt photos through OCR (optional, behind a setting) - pasted text stays

Review: header row found under account-details blocks; bank read from that block; column mapping
for unknown layouts; DR/CR suffixes and Type columns. Saved imports carry a fingerprint (date, kobo,
narration, type, repeat number) with a unique index per workspace. Layouts are synthetic until real
statements are tested. OCR is optional (503 until installed and RECEIPT_OCR=1).

## Stage 4: categories that learn per workspace (built 2026-12-22)
- [x] Each workspace's corrections retrain its own model on top of the shared one
- [x] Rules ("narration contains X -> category Y") the user can write
- [x] Honest accuracy shown per workspace (held-out, not in-sample)

Review: order is your rule > your earlier correction for that merchant > your model (from 20
corrections, retrained in the background each FEEDBACK_BATCH_SIZE) > shared model. Accuracy holds out
the newest 20% of corrections (min 3). Changing an expense's category records a correction. Closing
a workspace removes its model file and rules. The web screens for this come in stage 6.

## Stage 5: money features (built 2026-12-22)
- [x] Income, budgets per category, alerts when a budget is nearly spent
- [x] Monthly summary by email (WhatsApp later, not built); outbox so mail can be checked before it goes
- [x] Business mode: tags/projects, export to CSV and Excel (formula-safe)

Review: income table (imports save credit rows, deduplicated like expenses); budgets per category
with alerts recorded once per level per month; summary emails respect the user's on/off setting;
Excel written with a stdlib writer using inline strings (checked opening in LibreOffice).

## Stage 6: product interface (built 2026-12-22)
- [x] Monochrome personal style, simple phone flow (390 px first), sign-up and onboarding screens
- [x] Import wizard, budgets page, workspace settings, members page
- [x] Browser test in CI (public repo, so Actions run free)

Review: tab strip that scrolls sideways on phones; pages for import (preview, save, column names),
budgets, income, rules and learning, settings (people, invites, API keys shown once, close workspace,
password, summary emails, new business workspace). Category change and delete on each expense row.
Viewers see no write controls. Browser test in CI at 390 and 1280 px checks no sideways scroll.

## Stage 7: security and speed
- [x] Hostile tests: cross-workspace reads, oversized and malformed bodies, leak-free errors, slow-parse input (CSRF n/a: bearer tokens)
- [x] Statement files are never stored (nothing to encrypt); data download and account deletion
- [x] Bulk import timed (the cap is 5,000 rows per file; 0.4 s); p95 API timings in reports/speed.json, checked in CI

**Review (stage 7):** body size limits per endpoint, security headers and no-store on the API, a generic
500, nginx CSP for the web app (checked in CI by building the image), `pip-audit` in CI, account deletion
(refused while you are the only owner of a shared workspace), full workspace JSON download, and cached
per-category statistics (list p95 94 ms -> 13 ms with 5,000 expenses). SECURITY.md written. The 10k-row
target was changed to the existing 5,000-row-per-file cap, which stays.

## Stage 8: billing, docs, going live
- [x] Free personal tier, paid personal-plus and business tiers through Paystack (placeholder prices)
- [x] User guide, privacy notice draft, GOING_LIVE.md
- [x] Dockerfiles hardened, Caddy, backups and restore drill

**Review (stage 8):** plans Free (300 expenses a month, 2 people), Personal Plus (₦1,500 placeholder,
3,000) and Business (₦7,500 placeholder, 20,000, 15 people); only new expenses count, so re-importing a
statement is never refused. Limits enforced only with EXPENSE_BILLING_ENFORCE=1. Paystack checkout (only
to *.paystack.com), signed webhook (idempotent, amount and currency checked), verify on return, admin
plan by hand, Billing page. `python -m ml.backup` (make, list, restore, drill) with a test that restores
lost records; the API image is non-root, read-only, health-checked, and CI runs a backup and a drill
inside it. Caddy + production compose; docs/USER_GUIDE.md, docs/PRIVACY.md (draft for a lawyer),
docs/GOING_LIVE.md.

## Owner decisions (not blocking stages 1-7)
- Host + domain, email provider, Paystack account, real prices
- Whether to share one of his own bank statements (with numbers he picks) to test parsers on real layouts

---

# Build plan — expense workstream (tasks/BUILD_SPEC.md)

- [x] 1 Pin Python deps, CI on 3.13
- [x] 2 Untrack model, repo-relative config, startup build
- [x] 3 Harden feedback/retrain, bounds, rate limit, CORS
- [x] 4 SQLite expense store + dashboard endpoints
- [x] 5 Honest benchmark labels, regenerate artefacts
- [x] 6 Frontend tooling (audit fix, vitest)
- [x] 7 Real NGN dashboard
- [x] 8 CI frontend + freshness check
- [x] 9 Dockerfiles, compose, .env.example
- [x] 10 LICENSE
- [x] 11 README and posts
- [x] 12 Review

## Review
Final verification (2026-10-30):
- Pins verified: fastapi 0.162.0, uvicorn 0.54.0, pydantic 2.14.2, pandas 3.1.0, numpy 2.5.4, scikit-learn 1.9.1, joblib 1.6.0, matplotlib 3.11.2, pytest 9.2.0, httpx 0.28.1.
- `python -m ml.run_benchmark` run twice: byte-identical data/ngn_expenses_labelled.csv (51d644cf...) and reports/metrics.json (c9a47b45...); `git diff --exit-code` on both -> ARTEFACTS_FRESH. Numbers equal the spec's "regenerated truth" column.
- pytest: 30 passed, 0 failed, no InconsistentVersionWarning (baseline was 9 passed).
- npm: `npm ci`, lint clean, vitest 29 passed (3 files), build OK, `npm audit` found 0 vulnerabilities.
- `docker compose config` -> COMPOSE_OK. Images NOT built (no Docker daemon in this environment).
- No .joblib/.db/.env tracked; no dangerouslySetInnerHTML or f-string SQL.
- Not verified here: a live browser run of the dashboard (component tests with mocked fetch only), CI on GitHub.
- Deviations: see tasks/BUILD_SPEC.md "Builder notes" (DEMO_DATA opt-in, wider API-key auth, calendar-date vs `month` bucketing, different attribution trailer, items 6-7 and 8-10 committed together, item 4 pushed once with 2 red tests then fixed).

## Tester review (2026-10-30)
Verdict PASS-WITH-NOTES. pytest 32 passed, vitest 29 passed, lint clean, build OK, npm audit 0, compose config OK, artefacts fresh (sha256 identical twice), stale check proven to fail on a tampered number. Full stack driven in Playwright at 320/390/1280 light+dark, axe 0 violations. Fixes: 78cb723, 45e8d48, 8309e31, 8539231, 1c7115d. Open findings in tasks/TEST_PLAN.md "Tester findings".

## Audit plan (2026-11-01, branch audit-2026-11-01)
Owner check-in not possible during the audit run; the plan follows the org audit brief and this repo's CLAUDE.md. Findings go to tasks/AUDIT_2026-11-01.md.
- [x] Baseline: pytest, vitest, lint, build, npm audit, pip-audit, benchmark freshness
- [x] Security probe: API key, rate limit, CORS, CSV/receipt parsing limits, feedback/retrain abuse
- [x] UX: dashboard at 390 and 1280, light and dark (preinstalled Chromium), look at screenshots
- [x] Docs: README (2-minute read, course-starter origin stated, synthetic labels), POST_X/POST_LINKEDIN accuracy
- [x] Fix confirmed issues with tests; re-run everything; write audit report and lessons

### Audit review (2026-11-01)
pytest 32 -> 39 passed; vitest 29 passed; lint clean; build OK; npm audit: 0 prod, 6 moderate dev-only (no fix); pip-audit clean; benchmark artefacts byte-identical after all changes.
Fixed: receipt-parser ReDoS (unauthenticated, >15 s per request), per-row CSV classification (~28 s for 5,000 rows), forecast buried below the list, README test counts and receipt caveat, dashboard screenshot.
Open and owner decisions: see tasks/AUDIT_2026-11-01.md.

---

# Ready for first testers (2026-12-29)

Why: a new tester's first step is importing a statement. Nigerian banks mostly give PDF or Excel, and the
app took only CSV, so that step failed. Other faults below were seen by using the app as a new tester.

- [x] Read PDF statements (ruled tables and plain layouts, passwords), Excel files and the web pages some banks call ".xls"
- [x] Check every row against the statement's own running balance and say how many agree
- [x] Read pasted bank alerts, asking for the date when an alert has none
- [x] Spot rows that match the date and amount of something already saved (alert, then statement)
- [x] Forecast: show real monthly totals, leave out the unfinished month, say the error in plain words
- [x] Plain words for unusual spending, months and dates
- [x] Ask before deleting; "Delete" on one line; phone header and tabs
- [x] Tester feedback, read by the admin; privacy page in the app, linked from sign-up
- [x] Say what the app is for on the sign-in page
- [x] Tests for all of it, full suite, browser test at phone and laptop size

### Review (2026-12-29)
- Baseline 139 pytest; now 180 pytest, 56 vitest (was 49), browser test at 390 and 1280 px, lint and build clean.
- The browser test found a fault the unit tests missed: choosing the same file twice did nothing.
- The balance check is the safety net for PDF reading: a misread amount shows up as a row that doesn't fit.
- Also fixed: the production web server refused the largest statements the app accepts, and nobody could ask
  for a second confirmation email.
- Not verified: any real bank's PDF. Every statement here is generated. First thing to ask testers for is
  the bank's name when a file fails, never the statement.
