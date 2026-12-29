# Expense Tracker

Where your money went, across every Nigerian bank and wallet you use, in one place. Import a
statement (PDF, Excel or CSV), or paste the debit and credit alerts your bank texts you, and Expense
Tracker sorts each line into a category, leaves out money you only moved between your own
accounts, and shows budgets, charges that repeat, bank charges and a yearly summary for your tax
return. For people and for small businesses, with Naira first.

[![CI](https://github.com/ikebude/AIOps_Expense_Tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/ikebude/AIOps_Expense_Tracker/actions/workflows/ci.yml)

![Dashboard at 1280 px, light theme, synthetic demo data](img/dashboard.png)

## What it does

- **Every account in one view.** Statements from GTBank, Access, OPay, Kuda, Zenith, UBA, First
  Bank, Moniepoint, PalmPay and Wema/ALAT, any other layout by naming its columns, or pasted alerts.
  Locked PDFs open with the password your bank gave you. The same statement or alert imported twice is
  saved once, and a payment you already have from an alert is pointed out when the statement brings it
  again. PDF reading was built on made-up statements in the layouts Nigerian banks use, so real ones
  may still need work: that is what testing is for.
- **Reads money the way Nigerian statements write it.** `₦15,000`, `15k`, `1.5m`, `2,500.00 DR`,
  dates like `03-DEC-26`, `3rd Dec 2026` and Excel day numbers. A statement with one signed amount
  column has its money in counted as money in, and the running balance corrects a row whose
  direction disagrees with it. Rows that still don't add up are marked for you to check.
- **Doesn't count your own transfers.** Moving ₦50,000 from GTBank to OPay is neither spending nor
  income, and a debit the bank reversed (a failed transfer or POS) isn't either. Both sides stay
  listed and marked; one tap counts them again.
- **Sorts spending.** A model trained for Nigerian narrations, keyword rules, your own rules and
  corrections, and merchants known by name: savings apps (PiggyVest, Cowrywise), betting, ajo and
  esusu, subscriptions (Netflix, Spotify, DStv) and food delivery.
- **Shows what matters.** Budgets with a warning when spending runs ahead of the month, charges that
  repeat and the ones whose price went up, bank charges and stamp duty, unusual spends, and a
  three-month forecast.
- **Tax year.** Income by source, spending, rent paid and bank charges for 1 January to 31
  December, with an estimate under the 2026 bands and rent relief. Returns are due by 31 March; the
  estimate is to plan with, not tax advice.
- **The account basics.** Personal and business workspaces, people with roles, API keys,
  sign-ins listed and ended (signed out after an hour unused), an activity log with where each action
  came from (downloadable), export and delete, Paystack plans paid 1, 3 or 12 months ahead with
  reminders, Terms, Privacy and Refunds pages, nightly checked backups.

How to use it: [docs/USER_GUIDE.md](docs/USER_GUIDE.md). Running it on a server:
[docs/GOING_LIVE.md](docs/GOING_LIVE.md).

## How well the sorting works

On a synthetic set of 600 Nigerian transactions (`ml/data.py`, seed 42), the categoriser reaches
macro-F1 0.92 on a chronological holdout, against 0.78 for keyword rules alone. These numbers show
the pipeline works, not real-world accuracy. The full benchmark, the anomaly and forecast results
and how the project started are in
[docs/history/model-and-portfolio.md](docs/history/model-and-portfolio.md); `python -m ml.run_benchmark`
reproduces them and CI fails if the committed copy is stale.

## Security and speed

[SECURITY.md](SECURITY.md) lists what the app protects and what the person running the server must do
(disk encryption, encrypted backups, HTTPS). In short: request bodies are size-capped, every answer carries
security headers, errors never show internals, bank statements are never stored, and anyone can download
or delete their data from Settings.

`python -m ml.speed` times the busiest requests against a workspace holding 5,000 expenses and writes
`reports/speed.json`; CI runs it with `--check` so a slow change fails. On a laptop (Dec 2026): a
5,000-row statement imports in about 0.4 s, and listing expenses takes about 12 ms (it was about 35 ms
before the per-category statistics were cached).

## Plans, billing and going live

Free, Personal Plus and Business plans with Paystack payments (placeholder prices; limits only apply
with `EXPENSE_BILLING_ENFORCE=1`). [docs/GOING_LIVE.md](docs/GOING_LIVE.md) puts it on one server
with Caddy and HTTPS; a jobs container sends emails and renewal reminders, makes and checks the nightly
backup and sends the monthly summaries.
[docs/USER_GUIDE.md](docs/USER_GUIDE.md) is for the people using the app;
[docs/PRIVACY.md](docs/PRIVACY.md) is a draft privacy notice to finish with a lawyer.

## Quickstart & Execution

### 1. API
```bash
cd AIOps_Expense_Tracker
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # then set EXPENSE_API_KEY=some-long-random-string
set -a; . ./.env; set +a
python -m ml.run_benchmark      # regenerate data, reports/metrics.json, img/hero.png
pytest -q
DEMO_DATA=1 uvicorn ml.api:app --reload --port 8000   # DEMO_DATA=1 loads the synthetic rows
```
The model (`models/categoriser.joblib`) is not committed: it is built on first start and saved. Joblib files are pickles, so only load them from a path you trust.

### 2. Frontend
```bash
npm ci
npm run dev        # http://localhost:5173
npm test           # vitest + Testing Library
npm run lint && npm run build
```
Set `VITE_API_BASE` (default `http://localhost:8000`) at build time. The dashboard has an "API key" field for adding expenses; the key is held in memory only and is never bundled.

### 3. Docker
`Dockerfile.api`, `Dockerfile.web` and `docker-compose.yml` are provided (`cp .env.example .env && docker compose up --build`; UI on :8080, API on :8000). The web image runs nginx without root; CI builds both images and checks them.

---

## Repository Structure

```
AIOps_Expense_Tracker/
├── .github/workflows/ci.yml       # Python (benchmark freshness + pytest) and frontend (lint, test, build, audit) jobs
├── data/ngn_expenses_labelled.csv # 600-row synthetic NGN dataset
├── img/hero.png, img/dashboard.png # evaluation chart, dashboard screenshot
├── ml/                            # api, config, security, store, categoriser, analytics, ingestion, data, run_benchmark
├── models/.gitkeep                # model built at startup, not committed
├── reports/metrics.json           # benchmark results
├── src/                           # React + Vite dashboard (components, lib, tests)
├── tests/                         # pytest
├── Dockerfile.api, Dockerfile.web, docker-compose.yml, deploy/ (nginx, Caddy, production compose)
├── requirements.txt, requirements-dev.txt, .env.example
└── LICENSE
```

---

## Author & License

Built and maintained by **Precious Ikebude** ([GitHub: @ikebude](https://github.com/ikebude)).  
Released under the [MIT License](LICENSE).
