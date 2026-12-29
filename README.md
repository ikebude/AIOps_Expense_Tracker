# AIOps Expense Tracker: NGN-First ML Categoriser, Receipt-Text Parser & Spend Forecaster

> **Origin:** Started from the Code with Mosh Claude Code course starter; rebuilt and extended by Precious Ikebude with NGN bank CSV ingestion, TF-IDF + Logistic Regression auto-categorisation, receipt-text parsing, MAD z-score anomaly detection, and damped-trend exponential-smoothing spend forecasting.

[![CI](https://github.com/ikebude/AIOps_Expense_Tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/ikebude/AIOps_Expense_Tracker/actions/workflows/ci.yml)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.162-009688.svg?logo=fastapi)](https://fastapi.tiangolo.com)
[![Scikit-Learn](https://img.shields.io/badge/scikit--learn-1.9-F7931E.svg?logo=scikit-learn)](https://scikit-learn.org)
[![Python 3.13](https://img.shields.io/badge/python-3.13-blue.svg)](https://www.python.org)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

A personal and small-business expense tracker for Naira (NGN) bank data. Generic tools misclassify Nigerian narrations (NIP transfers, POS terminal text, USSD charges, stamp duty). This project pairs a Python ML and analytics API with a React + Vite dashboard.

> **All metrics below are on a synthetic, deterministically generated dataset (`ml/data.py`, seed 42). They show the pipeline works, not real-world accuracy.** Any "Demo data" in the dashboard is the same synthetic data and is opt-in (`DEMO_DATA=1`).

1. **NGN-tuned classifier**: word + char-wb TF-IDF with calibrated logistic regression, a keyword-rule fallback, and queued user-feedback retraining.
2. **Statements, alerts and receipts**: PDF, Excel and CSV statements, and pasted bank alerts. PDF rows are read from ruled tables or, where there are no lines, from where each word sits on the page, then checked against the statement's running balance. PDF reading was built on generated statements (`tests/make_statements.py`), not real ones. CSV imports for GTBank, Access Bank, OPay, Kuda, Zenith, UBA, First Bank, Moniepoint, PalmPay and Wema/ALAT. The importer finds the table under the account-details block, reads the bank's name from that block, and accepts a column mapping for any other layout. Importing with `save` stores the expense rows and skips rows already saved, so the same statement can be imported twice safely. The layouts are synthetic (`tests/fixtures/banks/`) and not yet checked against real statements. Receipts: a regex parser for pasted text, and optional photo reading with Tesseract OCR (`requirements-ocr.txt`, `RECEIPT_OCR=1`).
3. **MAD anomaly detection**: per-category median absolute deviation scoring, so lumpy legitimate spends such as rent do not skew the baseline.
4. **Spend forecast**: level + damped-trend exponential smoothing with a fixed December x1.14 index (no estimated seasonal component), 3-month horizon.
5. **Dashboard**: expenses only (no income tracking, because the ML pipeline has no income model), NGN formatting, light/dark theme, mobile-first.

**Skills shown:** text classification with honest evaluation (chronological split, bootstrap CIs, rules baseline, calibration), robust statistics, time-series forecasting with a naive baseline, API security basics (fail-closed keys, rate limits, input bounds), and a tested React front end. Python, scikit-learn, pandas, FastAPI, SQLite, React, Vite, Vitest, pytest, Docker, GitHub Actions.

![Dashboard at 1280 px, light theme, synthetic demo data](img/dashboard.png)

*Dashboard with the synthetic demo data (`DEMO_DATA=1`). The forecast card shows the backtest WAPE computed on that data, which is why it can differ from the benchmark figure below.*

---

## Benchmark Metrics

Reproduce with `python -m ml.run_benchmark`; results land in `reports/metrics.json` (CI fails if the committed copy is stale).

| Evaluation Metric | Measured Result | Notes |
|:---|:---|:---|
| **Macro-F1 (chronological 75/25 holdout)** | **0.9204** | 95% bootstrap CI `[0.8590, 0.9614]`; keyword-rules baseline macro-F1 `0.7801` (+0.1403 absolute macro-F1) |
| **Accuracy** | **92.67%** | 95% CI `[0.8800, 0.9667]`; rules baseline `75.33%` |
| **Weighted-F1** | **0.9277** | |
| **Calibration (ECE)** | **0.1486** | Calibration is imperfect; treat confidences as rough |
| **5-fold CV macro-F1** | **0.9301 +/- 0.0231** | CV accuracy `93.00%` |
| **Rule fallback rate (test)** | **2.00%** | |
| **Receipt-text parsing** | **97.5%** field exact match (195/200) | 40 synthetic receipts from the same generator the parser was written against, so treat this as a regression check, not generalisation; full-receipt match 92.5% (37/40); merchant 100%, date 100%, total 100%, VAT 92.5%, channel 95% |
| **Bank CSV smoke test** | **5/5 rows parsed** | 4 formats (GTBank, Access, OPay, Kuda), one tiny sample each |
| **Forecast holdout** | **WAPE 8.1%** (MAE N21,761.02) | vs naive last-value WAPE 11.22% (MAE N30,146.36); 2-month holdout; actuals exclude MAD-flagged spikes |

Anomaly detection (in-sample on synthetic data with 18 injected spikes, z threshold 2.5):

| Method | Precision | Recall | F1 | Flagged |
|:---|:---:|:---:|:---:|:---:|
| Per-category MAD | 0.9474 | 1.0000 | 0.9730 | 19 (18 true) |
| Global z-score baseline | 0.7857 | 0.6111 | 0.6875 | - |

Note: the dashboard API buckets months by calendar date while the benchmark uses the dataset's own `month` column (3 boundary rows differ), so the forecast on demo data in the UI can differ slightly from the 8.1% benchmark figure.

---

## Performance Visualisation

![AIOps Expense Tracker Hero](img/hero.png)

*Figure 1 (synthetic data): (left) per-category F1 of the classifier against the rules baseline; (right) monthly NGN spend with the 3-month damped-trend ETS forecast. The forecast has no drawn confidence band.*

---

## Category-Level Classification Breakdown

Evaluated on the strict chronological holdout split (150 test transactions):

| Category | Precision | Recall | F1-Score | Support |
|:---|:---:|:---:|:---:|:---:|
| **Equipment & Repairs** | 1.0000 | 1.0000 | **1.0000** | 10 |
| **Miscellaneous** | 1.0000 | 1.0000 | **1.0000** | 12 |
| **Transport & Fuel** | 0.9200 | 1.0000 | **0.9583** | 23 |
| **POS & Bank Charges** | 1.0000 | 0.8750 | **0.9333** | 16 |
| **Feeding & Groceries** | 0.9310 | 0.9310 | **0.9310** | 29 |
| **Business SaaS & Cloud**| 0.9167 | 0.9167 | **0.9167** | 12 |
| **Family & Dependents** | 1.0000 | 0.8182 | **0.9000** | 11 |
| **Data & Utilities** | 1.0000 | 0.8095 | **0.8947** | 21 |
| **Healthcare** | 0.7692 | 1.0000 | **0.8696** | 10 |
| **Rent & Housing** | 0.6667 | 1.0000 | **0.8000** | 6 |
| **Macro-F1** | | | **0.9204** | 150 |

---

## System Architecture

```mermaid
flowchart TD
    subgraph Ingestion["Ingestion Layer"]
        A1["Bank CSVs (GTBank, Access, OPay, Kuda)"] --> B1["Bank CSV Normalizer"]
        A2["Receipts & POS Slips"] --> B2["Regex Receipt-Text Parser"]
        A3["Manual Entry"] --> B3["API Payload"]
    end

    subgraph FeaturePipeline["Feature Pipeline & Model"]
        B1 & B2 & B3 --> C["Normalized Text: Merchant + Narration + Channel + Bank"]
        C --> D["FeatureUnion: Word TF-IDF + Char-WB TF-IDF"]
        D --> E["Calibrated Logistic Regression (Multinomial)"]
        E --> F{"Confidence >= 0.45?"}
        F -- Yes --> G["ML Predicted Category"]
        F -- No --> H["Cold-Start Keyword Fallback Engine"]
        H --> G
        G --> I["User Correction Loop: Online Sample-Weighted Retraining"]
    end

    subgraph Analytics["Analytics & Guardrails"]
        G --> J["Per-Category MAD Anomaly Detector: z_mad >= 2.5"]
        G --> K["Damped-Trend ETS 3-Month Forecast"]
    end

    subgraph Presentation["Presentation & API"]
        J & K & G --> L["FastAPI REST Endpoints (/v1/categorise, /v1/anomalies, /v1/forecast)"]
        L --> M["React + Vite UI Dashboard"]
    end
```

---

## API Specifications

Interactive docs at `/docs` once running. Request sizes are bounded (e.g. narration 500 chars, receipt text 10,000, CSV 1,000,000 characters and 5,000 parsed rows, 5,000 anomaly rows).

| Endpoint | Auth | Purpose |
|:---|:---|:---|
| `GET /health` | none | status, dataset rows, model ready, `demo_data`, `expenses_count` |
| `GET /v1/categories` | none | the 10 category names |
| `POST /v1/categorise` | none, rate-limited (signed in: uses your workspace's learning) | category, confidence, source (`ml_tfidf_logreg` or `rule_fallback`) |
| `POST /v1/receipt/parse` | none, rate-limited | parse pasted receipt text to `{merchant, date, total_ngn, vat_ngn, payment_channel}` plus a suggested category |
| `POST /v1/anomalies` | none, rate-limited | MAD scoring against per-category baselines from the (synthetic) reference dataset |
| `GET /v1/expenses?month=YYYY-MM&limit&offset` | viewer | stored expenses with anomaly flags |
| `GET /v1/summary?month=YYYY-MM` | viewer | month total, per-category totals, change vs previous month |
| `GET /v1/forecast?horizon_months=1..12` | viewer | spend forecast (history plus next months); 422 with fewer than 3 finished months; the month in progress is forecast, not learned from |
| `POST /v1/expenses` | member | add an expense (auto-categorised unless `category` is given); amounts stored as integer kobo |
| `POST /v1/csv/import` | member | parse a bank CSV and label rows; `mapping` names your columns for an unfamiliar layout; `save: true` stores the expense rows and reports `saved_count` and `duplicate_count` (income rows wait for the money features) |
| `POST /v1/statement/import` | member | read a PDF, Excel or CSV statement (`file_base64`, optional `password`); 423 when a PDF needs its password; `balance_check` compares the amounts with the statement's running balance; `skip_similar` leaves out rows matching the date and amount of saved ones; the file is never stored |
| `POST /v1/alerts/import` | member | read pasted SMS or email bank alerts; alerts without a date are skipped with a reason unless `default_date` is given |
| `POST /v1/feedback`, `GET /v1/admin/feedback`, `POST /v1/admin/feedback/{id}` | signed in; platform admin reads and closes | messages from testers |
| `PATCH /v1/expenses/{id}` | member | change an expense's category; remembered for that merchant in this workspace |
| `GET /v1/rules`, `POST /v1/rules`, `DELETE /v1/rules/{id}` | viewer reads, member writes | the workspace's own rules ("contains BOLT -> Transport & Fuel"), up to 200 |
| `GET /v1/learning` | viewer | corrections, rules, whether the workspace has its own model, and accuracy on its newest corrections with and without its learning |
| `POST /v1/learning/retrain` | owner | build the workspace's own model now (needs 20 corrections) |
| `DELETE /v1/expenses/{id}` | member | delete an expense |
| `POST /v1/income`, `GET /v1/income`, `DELETE /v1/income/{id}` | member writes, viewer reads | money in; imported statements save credit rows here too |
| `GET /v1/budgets`, `PUT /v1/budgets/{category}`, `DELETE /v1/budgets/{category}` | viewer reads, member writes | monthly budget per category with spent, left and status; adding an expense returns a `budget_alert` at 80% and 100%, and owners and members get one email per level per month |
| `GET /v1/summary/monthly?month=YYYY-MM` | viewer | spent, income, left over, top categories, budgets, tags and the summary email's text |
| `GET /v1/export?format=csv|xlsx&month=YYYY-MM` | viewer | download expenses; text is written so no cell can run as a formula |
| `POST /v1/me/summary-emails` | signed in | monthly summary and budget alert emails on or off |
| `GET /v1/workspaces/{id}/data` | owner | everything in the workspace as one JSON file |
| `POST /v1/me/delete` | signed in | delete the account and every workspace only you use (password and `DELETE` required) |
| `GET /v1/workspaces/{id}/billing` | member | plan, this month's usage and plans on offer (owners also see payments) |
| `POST /v1/workspaces/{id}/billing/checkout` | owner | start a Paystack payment for a plan |
| `POST /v1/workspaces/{id}/billing/verify` | owner | ask Paystack whether a payment went through |
| `POST /v1/billing/paystack/webhook` | Paystack (signed) | marks a payment paid and extends the plan |
| `POST /v1/receipt/photo` | member | read a JPEG or PNG receipt (base64, up to 5 MB) with OCR and parse it; 503 unless the server has OCR switched on |
| `POST /v1/categorise/feedback` | member | save a correction in this workspace (202); only the server owner's corrections retrain the shared model |
| `POST /v1/categorise/retrain` | server owner | retrain now from queued corrections; builds a new model and swaps it in only on success |

**Accounts:** people sign up with an email and password and get a personal workspace. A business workspace can hold several people with roles: **owner** (people, API keys, closing the workspace), **member** (add, import, correct) and **viewer** (read only). Every expense and correction belongs to one workspace, and every query filters by it; asking for another workspace's data gets the same 404 as a workspace that doesn't exist. A signed-in person sends `Authorization: Bearer <session token>` and names the workspace with `X-Workspace-Id`. Scripts use a workspace API key (`X-API-Key: etk_...`, made by an owner, shown once, stored only as a hash), which acts on its own workspace with member rights. Account endpoints are under `/v1/auth`, `/v1/me`, `/v1/workspaces` and `/v1/invites`; platform admins (`EXPENSE_ADMIN_EMAILS`) get `/v1/admin`. Emails (confirm address, reset password, invitations) wait in an outbox until SMTP is set (`EXPENSE_SMTP_*`); `python -m ml.mail pending` prints them on a laptop.

**Categories that learn per workspace:** a workspace's own rules come first, then merchants it has corrected before, then its own model (built from the shared training rows plus its corrections once it has 20), then the shared model. Nothing one workspace teaches reaches another. The shared model learns only from the server owner's corrections.

**Money features:** income, a budget per category, alerts at 80% and 100% of a budget, tags (projects) on expenses, CSV and Excel export, and a monthly summary email. Send last month's summaries on the 1st with `python -m ml.money monthly` (for example from cron: `0 7 1 * *`).

**Upgrading a single-user install:** expenses saved before accounts sit in a "Before accounts" workspace. `EXPENSE_API_KEY` still opens that workspace (and only that one) so old scripts keep working. Sign up, then run `python -m ml.admin claim-legacy you@example.com` to see those expenses in your account, and remove `EXPENSE_API_KEY` when nothing uses it.

Rate limits are in-process per client IP (`RATE_LIMIT_PER_MINUTE`, `FEEDBACK_RATE_LIMIT_PER_MINUTE`, `AUTH_RATE_LIMIT_PER_MINUTE`); behind a reverse proxy the client IP is the proxy, so rate-limit at the proxy as well. The Docker image starts uvicorn with `--no-proxy-headers` so a spoofed `X-Forwarded-For` cannot dodge the limit; if you run a trusted proxy in front and want real client IPs, replace that flag with `--forwarded-allow-ips <proxy-ip>`. CORS allows only `ALLOWED_ORIGINS`. All variables are listed in `.env.example`.

The per-category `ci80_*` fields in the forecast are +/-1.28 sigma of in-sample residuals, not a calibrated prediction interval.

---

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
with Caddy and HTTPS, scheduled backups, a restore drill and monthly summary emails.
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
`Dockerfile.api`, `Dockerfile.web` and `docker-compose.yml` are provided (`cp .env.example .env && docker compose up --build`; UI on :8080, API on :8000). `docker compose config` validates, but the images were not built in this environment (no Docker daemon).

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
├── tests/                         # pytest: 39 tests
├── Dockerfile.api, Dockerfile.web, docker-compose.yml, deploy/ (nginx, Caddy, production compose)
├── requirements.txt, requirements-dev.txt, .env.example
└── LICENSE
```

Tests: 39 pytest tests and 29 vitest tests pass.

---

## Author & License

Built and maintained by **Precious Ikebude** ([GitHub: @ikebude](https://github.com/ikebude)).  
Released under the [MIT License](LICENSE).
