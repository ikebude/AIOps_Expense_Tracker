"""A year's money in one place for the personal income tax return, and a rough estimate.

From 1 January 2026 (Nigeria Tax Act 2025) everyone with income, the self-employed included,
files a return by 31 March for the year before; bank records count as proof of income. This
gathers what the person has here (income by source, spending by category, bank charges, rent
paid) and estimates the tax with the 2026 bands. It is an estimate to plan with, not tax advice:
it doesn't know about other income, allowances or how a tax office will treat each item.

Bands on chargeable income: the first ₦800,000 at 0%, the next ₦2.2m at 15%, the next ₦9m at
18%, the next ₦13m at 21%, the next ₦25m at 23%, and the rest at 25%. Rent relief: 20% of rent
paid, at most ₦500,000. Pension, NHF and life assurance contributions come off first.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from ml import store

BANDS: tuple[tuple[float, float], ...] = (
    (800_000, 0.0), (2_200_000, 0.15), (9_000_000, 0.18), (13_000_000, 0.21), (25_000_000, 0.23),
    (float("inf"), 0.25),
)
RENT_RELIEF_SHARE = 0.20
RENT_RELIEF_CAP = 500_000
RENT_CATEGORY = "Rent & Housing"
DISCLAIMER = ("An estimate from the money you have here, to plan with. It isn't tax advice and leaves "
              "out income, allowances and reliefs it can't see. Check it with a tax adviser or your state "
              "tax office before you file.")


def tax_on(chargeable: float) -> float:
    """Tax on chargeable income with the 2026 bands."""
    left, tax = max(0.0, chargeable), 0.0
    for width, rate in BANDS:
        part = min(left, width)
        tax += part * rate
        left -= part
        if left <= 0:
            break
    return round(tax, 2)


def estimate(income: float, rent_paid: float = 0.0, deductions: float = 0.0) -> dict[str, Any]:
    relief = min(RENT_RELIEF_CAP, RENT_RELIEF_SHARE * max(0.0, rent_paid))
    chargeable = max(0.0, income - max(0.0, deductions) - relief)
    tax = tax_on(chargeable)
    return {
        "income_ngn": round(income, 2),
        "deductions_ngn": round(max(0.0, deductions), 2),
        "rent_relief_ngn": round(relief, 2),
        "chargeable_ngn": round(chargeable, 2),
        "tax_ngn": tax,
        "effective_rate": round(tax / income, 4) if income > 0 else 0.0,
    }


def year_summary(ws: str, year: int, deductions: float = 0.0, today: dt.date | None = None) -> dict[str, Any]:
    """Income, spending, bank charges and rent for one calendar year, and the estimate."""
    today = today or dt.date.today()
    months = [f"{year}-{m:02d}" for m in range(1, 13)]
    by_month, by_category, charges = [], {}, 0.0
    income_total = spent_total = 0.0
    for m in months:
        total_k, count, cats = store.month_totals(ws, m)
        inc_k = store.month_income_kobo(ws, m)
        income_total += inc_k / 100
        spent_total += total_k / 100
        charges += store.bank_charges(ws, m)["total_ngn"]
        for c in cats:
            by_category[c["category"]] = round(by_category.get(c["category"], 0.0) + c["total_ngn"], 2)
        by_month.append({"month": m, "income_ngn": inc_k / 100, "spent_ngn": total_k / 100})
    rent = by_category.get(RENT_CATEGORY, 0.0)
    due = dt.date(year + 1, 3, 31)
    return {
        "year": year,
        "income_ngn": round(income_total, 2),
        "income_by_source": store.income_by_source(ws, year),
        "spent_ngn": round(spent_total, 2),
        "spent_by_category": dict(sorted(by_category.items(), key=lambda kv: -kv[1])),
        "bank_charges_ngn": round(charges, 2),
        "rent_paid_ngn": rent,
        "by_month": by_month,
        "estimate": estimate(income_total, rent, deductions),
        "return_due": due.isoformat(),
        "days_to_due": (due - today).days,
        "note": DISCLAIMER,
    }
