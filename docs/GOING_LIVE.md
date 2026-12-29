# Going live

This guide puts the AIOps Expense Tracker on one server with HTTPS, email, payments and backups.
The host, the domain, the email provider, the Paystack account and the prices are the owner's
choices; nothing here signs up for anything.

## 1. What you need

- A Linux server (Ubuntu 24.04 is fine) with 2 GB of memory and Docker installed.
- Two addresses with A records pointing at the server: one for the app (`expenses.yourdomain.com`)
  and one for the API (`api.expenses.yourdomain.com`).
- Ports 80 and 443 open. Close everything else except SSH.
- An encrypted disk. Most cloud providers encrypt volumes by default; check yours.
- People's spending is personal data under the Nigeria Data Protection Act. A host with a Nigerian
  data centre keeps it simple.
- Before real users: an SMTP account (for resets, invitations and monthly summaries) and a Paystack account.

## 2. Start it

```bash
git clone https://github.com/ikebude/AIOps_Expense_Tracker.git
cd AIOps_Expense_Tracker
cp deploy/.env.example deploy/.env
chmod 600 deploy/.env
nano deploy/.env            # addresses, admin email, SMTP, Paystack, prices
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env up -d --build
```

Caddy gets the HTTPS certificates by itself within a minute. Open `https://<app address>/`, create an
account with the admin email, and check that `https://<api address>/v1/admin/workspaces` answers
when signed in.

What the setup already does:
- The API runs as a non-root user on a read-only file system, with no extra Linux privileges and a
  health check. Everything it keeps (both databases, the models, backups) is in the `expense-data` volume.
- Only Caddy is reachable from outside. The API trusts Caddy's forwarded address, so rate limits apply
  per person; nothing else can reach the API to fake one.
- The web app sends a Content-Security-Policy that only allows calls to your API address.
- HTTPS only, with HSTS.

## 3. Settings to check before real users

| Setting | Why |
|---|---|
| `EXPENSE_ADMIN_EMAILS` | Only these people reach `/v1/admin`. |
| `ALLOW_SIGNUP` | `0` while you only want invited people. |
| `EXPENSE_SMTP_*` | Without them, password resets, invitations and summaries never arrive. |
| `EXPENSE_PAYSTACK_SECRET_KEY` | Test key first; live key only after a full test payment. In Paystack's dashboard, set the webhook URL to `https://<api address>/v1/billing/paystack/webhook`. |
| `EXPENSE_BILLING_ENFORCE` | `1` when you start charging. Until then limits are shown but not applied. |
| `EXPENSE_PAYSTACK_WEBHOOK_SECRET` | The webhook signing secret (`whsec_...`) from Paystack's webhook settings. The server then checks the newer `Paystack-Signature` header and refuses calls over five minutes old; the older header still works as a fallback. |
| `EXPENSE_PRICE_PLUS_NGN`, `EXPENSE_PRICE_BUSINESS_NGN` | The real monthly prices (placeholders now: ₦1,500 and ₦7,500). A year paid at once costs ten months. |
| `EXPENSE_ENV` | `production` hides the developer API pages (`/docs`). |
| `EXPENSE_LEGAL_*`, `EXPENSE_SUPPORT_EMAIL`, `EXPENSE_DATA_LOCATION` | Fill in the Terms, Privacy and Refunds pages (`/legal/terms` and so on, on the API address) and `/.well-known/security.txt`. Paystack's go-live review looks for these pages. They say "Draft" until `EXPENSE_LEGAL_REVIEWED=1`, which you set after a lawyer has read them. The refund window (`EXPENSE_REFUND_DAYS`, 7 by default) is your decision. |
| `EXPENSE_API_KEY` | Leave empty. It only exists to upgrade an install from before accounts. |

The API logs a plain-language warning at start-up for risky settings (http links, billing on
without Paystack, a short API key). Check `docker compose ... logs api` after each change.

To give someone a plan by hand (a pilot, a bank transfer, a refund):
`POST /v1/admin/workspaces/{id}/plan` with `{"plan": "business", "days": 30}`. It's recorded in the audit log.

## 4. Scheduled jobs

The `jobs` container does the regular work by itself, with no crontab:

- every 5 minutes it sends waiting emails, and reminds owners 7, 3 and 1 days before a paid plan
  ends (plans are paid ahead and don't renew by themselves), and once when it has stopped;
- every night at 02:00 Lagos time it backs up both databases and the models (keeps the newest 14),
  then opens the new archive and checks each database in it;
- on the 1st of each month at 07:00 it sends last month's summary emails.

Check it is running with `docker compose -f deploy/docker-compose.prod.yml logs jobs`. If you set
up the crontab lines from an earlier version of this guide, remove them.

## 5. Backups and restoring

Backups are `.tar.gz` files in the volume's `backups` folder. They are not encrypted, so copy them
off the server encrypted, for example:

```bash
docker compose -f deploy/docker-compose.prod.yml cp api:/data/backups ./backups
gpg --symmetric --cipher-algo AES256 backups/expense-tracker-<stamp>.tar.gz   # then upload the .gpg file
```

A backup on the same disk is lost with the disk, so keep copies somewhere else as well.

To restore:

```bash
docker compose -f deploy/docker-compose.prod.yml stop api
docker compose -f deploy/docker-compose.prod.yml run --rm api python -m ml.backup restore /data/backups/expense-tracker-<stamp>.tar.gz
docker compose -f deploy/docker-compose.prod.yml start api
```

Practise this once before you need it. GitHub runs a backup and a drill inside the real image on every
change, and the test suite restores a backup and checks the records come back.

## 6. Updates

```bash
python -m ml.backup        # inside the api container, as above: take a backup first
git pull
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env up -d --build
```

New tables and columns are added automatically on start.

## 7. Keep an eye on it

- `https://<api address>/health` answers `{"status": "ok", ...}`. Point a free uptime checker at it.
- `docker compose -f deploy/docker-compose.prod.yml logs -f api` shows the server log.
- `/v1/admin/workspaces` lists workspaces with their plan and expenses added this month.

## 8. Before charging money

- Finish `docs/PRIVACY.md` with your details and have a lawyer check it; add terms of service and a
  refund policy. Link all three from the sign-in page.
- Register with the NDPC if your numbers require it.
- Real prices in `deploy/.env`.
- One full payment with Paystack's test key (check the webhook upgrades the plan), then switch to the
  live key and turn on `EXPENSE_BILLING_ENFORCE`.
- A security test by an outside firm (see `SECURITY.md`).
