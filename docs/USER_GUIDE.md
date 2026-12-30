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

**From a bank statement (fastest).** Download your statement from your bank's app as PDF, Excel or CSV.
Go to **Import**, choose the file and look at the rows it found. Then choose **Save**. Rows you've
already saved are skipped, so importing the same statement twice is safe. Money coming in (salary,
transfers to you) goes to **Income**. Amounts like `15k` or `1.5m` and dates like `03-DEC-26` are read
as written. When the statement has a running balance, the app checks each row against it: a row going
the wrong way is turned round, and one that doesn't add up is marked **check**.

**Moves between your own accounts and reversals.** When you import from two banks, money you moved
from one to the other (for example GTBank to OPay) shows on both, marked **Moved between your
accounts**, and is left out of spending and income. A debit the bank gave back (a failed transfer or
POS) is marked **Reversed by the bank** and left out too. If the app got one wrong, choose
**Count it** and both sides count again.

- **A locked PDF:** the app asks for the password your bank gave you.
- **The balance check:** if your statement has a running balance, the app checks its amounts against it
  and marks any row that doesn't fit. Look at those before you save.
- **Columns it can't tell apart:** choose **My bank uses different column names** and type them.
- **Rows without a date** are listed and left out, so nothing is saved with a made-up date.
- **What it can't read:** a photo or scan of a statement, and old Excel files ending in .xls (open one
  and save it as .xlsx). A file can be up to 6 MB, 120 pages and 5,000 rows.

PDF reading is new and was built on made-up statements in the layouts Nigerian banks use. If yours
isn't read properly, tell us the bank under **Feedback**; please don't send the statement itself.

Your statement file and its password are never stored. The app reads the file, keeps the rows you save,
and throws the rest away.

**From bank alerts.** On **Import**, choose **Bank alerts** and paste the debit and credit messages your
bank sends, as many as you like. An alert that shows no date is left out unless you pick a date for it.
When you import the statement later, rows that match the date and amount of an alert you saved are
marked, and left out unless you say otherwise.

**By hand.** On **Overview**, fill in the date, what it was and the amount. Leave the category empty
and the app picks one.

**From a receipt.** Paste the words of the receipt under **Got a receipt?** on Overview and the app fills in the
form for you to check.

## 3. Categories, corrections and rules

Each expense lands in one of fourteen categories: Feeding & Groceries, Transport & Fuel, Data &
Utilities, Rent & Housing, Family & Dependents, Business SaaS & Cloud, POS & Bank Charges,
Healthcare, Equipment & Repairs, Miscellaneous, Savings & Investments, Betting & Gaming,
Contributions (Ajo, Esusu) and Subscriptions. Savings apps (PiggyVest, Cowrywise), betting sites,
ajo and subscriptions (Netflix, Spotify) are known by name.

- **Correct one:** change its category in the list. The app remembers that merchant from then on.
- **Make a rule:** on **Rules**, say "anything mentioning BOLT is Transport & Fuel". Rules always win.
- **It learns your habits:** after 20 changes, the app starts sorting the way you do. **Rules** shows how
  often it is right.

Expenses that are much larger than usual for their category are marked as unusual, so mistakes and
surprises stand out.

## 4. Income, budgets and the monthly summary

- **Income:** add money coming in, or let imports add it. Overview then shows what's left after spending.
- **Budgets:** on **Budgets**, set a monthly amount for any category. You get a warning at 80% and
  again at 100%, in the app and by email. A budget also shows when spending is running ahead of the
  month, for example 70% spent by the 12th.
- **Bank charges:** Overview shows what the banks took this month: stamp duty, SMS alerts, transfer
  and account fees.
- **Charges that repeat:** **Repeats and tax** lists merchants that charge you about once a month for about
  the same amount (DStv, rent, hosting, money for family), what they cost in a year, and any whose price
  went up. Fuel and rides are left out, because they come at no fixed time. A charge that stopped drops off.
- **Tax year:** **Repeats and tax** also adds up a year's income by source, rent paid and bank
  charges for your personal income tax return, which is due by 31 March for the year before, and
  estimates the tax with the 2026 bands and rent relief. Enter what you paid into pension, NHF and
  life assurance for a closer figure. It's an estimate to plan with, not tax advice.
- **Monthly summary:** on the 1st, owners and members get an email with last month's spending, income,
  the biggest categories and any budgets that ran over. Turn it off in **Settings**.
- **Export:** download a month (or everything) as CSV or Excel from Overview.

- **What's coming:** after 3 finished months, Overview shows what the next months may cost. It is a rough
  guide, and it says how far off it has been.

## 5. Plans and paying

| Plan | Expenses added each month | People |
|---|---|---|
| Free | 300 | 2 |
| Personal Plus | 3,000 | 2 |
| Business | 20,000 | 15 |

Prices are shown on the **Billing** page. Only expenses you add count: income, budgets and rules
don't. Owners pay on Paystack's own page; your card details never reach us. Pay for 1, 3 or 12 months
(a year costs ten), and paying early adds to the days you have left. Plans don't renew by
themselves: owners get an email 7, 3 and 1 days before the end. If a paid plan ends, the Free limits apply
again after 3 days; nothing is deleted.

## 6. Your data and your account

- **Download everything:** owners can choose **Settings → Download all data** for one file with every
  expense, income line, budget, rule and correction in the workspace.
- **Close a business workspace:** **Settings → Close this workspace** deletes its records for good.
- **Delete your account:** **Settings → Delete your account**, with your password. Every workspace
  only you use is deleted with it. If you own a business workspace other people use, make someone
  else an owner first.
- **Where you're signed in:** **Settings** lists your sign-ins, with the browser and address. Sign
  out of one, or everywhere else. A sign-in ends after an hour without use.
- **Activity log:** owners can download who did what, and from where, from **Settings → Your data**.
- **API keys:** owners can make a key for a script or spreadsheet. It can add and read that
  workspace's expenses, nothing else. Copy it when it's shown; it isn't shown again.

## 7. Help

- **Forgot your password?** Choose **Forgot password** on the sign-in screen.
- **An import looks wrong?** Pick your bank by name, or name the columns yourself.
- **Something broke, or confused you?** Choose **Feedback** and say what happened in your own words.
