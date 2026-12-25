# AIOps Expense Tracker: user guide

Track what you spend in naira, from your bank statements, receipts or by hand. The app sorts each
expense into a category, learns from your corrections, warns you before a budget runs out and
emails you a short summary each month.

## 1. Get started

1. Open the app and choose **Create an account**. Use an email you check: password resets,
   invitations and receipts go there.
2. Confirm your email with the link we send you.
3. You start in your **personal workspace**. Only you can see it.

For a business, open **Settings → Start a business workspace**. A business workspace can hold
several people, each with a role:

| Role | Can |
|---|---|
| Owner | everything below, plus add or remove people, make API keys, pay, download all data, close the workspace |
| Member | add, import, correct and delete expenses, set budgets and rules |
| Viewer | look at everything, change nothing |

Switch between workspaces with the picker at the top.

## 2. Add expenses

**From a bank statement (fastest).** Go to **Import**, choose your statement's CSV file and look at
the preview. Then choose **Save**. Rows you've already saved are skipped, so importing the same
statement twice is safe. Money coming in (salary, transfers to you) goes to **Income**.

The app reads exports from GTBank, Access Bank, OPay, Kuda, Zenith Bank, UBA, First Bank, Moniepoint,
PalmPay and Wema/ALAT, and most other layouts. If it can't tell the columns apart, it asks you which
column is the date, the description and the amount. Rows without a date are listed and left out, so
nothing is saved with a made-up date. A file can hold up to 5,000 rows.

Your statement file is never stored. The app reads it, keeps the rows you save, and throws the file away.

**By hand.** On **Overview**, fill in the date, what it was and the amount. Leave the category empty
and the app picks one.

**From a receipt.** Paste the receipt's text into **Receipt text** on Overview and the app fills in the
form for you to check.

## 3. Categories, corrections and rules

Each expense lands in one of ten categories: Feeding & Groceries, Transport & Fuel, Data & Utilities,
Rent & Housing, Family & Dependents, Business SaaS & Cloud, POS & Bank Charges, Healthcare,
Equipment & Repairs, Miscellaneous.

- **Correct one:** change its category in the list. The app remembers that merchant from then on.
- **Make a rule:** on **Rules**, say "anything mentioning BOLT is Transport & Fuel". Rules always win.
- **Your own model:** after 20 corrections, the app trains a model just for your workspace. **Rules**
  shows how it compares with the shared model on your most recent corrections.

Expenses that are much larger than usual for their category are marked as unusual, so mistakes and
surprises stand out.

## 4. Income, budgets and the monthly summary

- **Income:** add money coming in, or let imports add it. Overview then shows what's left after spending.
- **Budgets:** on **Budgets**, set a monthly amount for any category. You get a warning at 80% and
  again at 100%, in the app and by email.
- **Monthly summary:** on the 1st, owners and members get an email with last month's spending, income,
  the biggest categories and any budgets that ran over. Turn it off in **Settings**.
- **Export:** download a month (or everything) as CSV or Excel from Overview.

## 5. Plans and paying

| Plan | Expenses added each month | People |
|---|---|---|
| Free | 300 | 2 |
| Personal Plus | 3,000 | 2 |
| Business | 20,000 | 15 |

Prices are shown on the **Billing** page. Only expenses you add count: income, budgets and rules
don't. Owners pay on Paystack's own page; your card details never reach us. Each payment adds 30
days, and paying early adds to the days you have left. If a paid plan ends, the Free limits apply
again after 3 days; nothing is deleted.

## 6. Your data and your account

- **Download everything:** owners can choose **Settings → Download all data** for one file with every
  expense, income line, budget, rule and correction in the workspace.
- **Close a business workspace:** **Settings → Close this workspace** deletes its records for good.
- **Delete your account:** **Settings → Delete your account**, with your password. Every workspace
  only you use is deleted with it. If you own a business workspace other people use, make someone
  else an owner first.
- **API keys:** owners can make a key for a script or spreadsheet. It can add and read that
  workspace's expenses, nothing else. Copy it when it's shown; it isn't shown again.

## 7. Help

- **Forgot your password?** Choose **Forgot password** on the sign-in screen.
- **An import looks wrong?** Pick your bank by name instead of "auto", or name the columns yourself.
- **Something else?** Email the address on the app's sign-in page.
