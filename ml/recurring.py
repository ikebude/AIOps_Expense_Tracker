"""Charges that come back every month, and the ones whose price went up.

A merchant counts as repeating when it charged about once a month (20 to 45 days apart, one missed
month allowed) in at least three different months, with amounts within 15% of their middle value,
and is still charging. Fuel, food and rides come back too, but at no fixed time, so they are not
here. A price rise is the latest charge 10% or more above the middle of the earlier ones (DStv, a
gym, cloud hosting, a school's monthly fee).
"""

from __future__ import annotations

from datetime import date
from statistics import median
from typing import Any

from ml import store

MIN_MONTHS = 3
SPREAD = 0.15
RISE = 0.10
GAP_DAYS = (20, 45)     # a monthly charge moves a little: weekends, short months, a late debit
MISSED_DAYS = 75        # one month may be missing, for example a failed debit
PER_MONTH = 1.5         # more charges than this a month is shopping, not a subscription
ACTIVE_DAYS = 45        # no charge for longer than this: it has probably stopped


def _monthly(days: list[date]) -> bool:
    gaps = [(b - a).days for a, b in zip(days, days[1:])]
    regular = sum(1 for g in gaps if GAP_DAYS[0] <= g <= GAP_DAYS[1])
    return bool(gaps) and max(gaps) <= MISSED_DAYS and regular >= max(1, len(gaps) - 1)


def find(ws: str) -> list[dict[str, Any]]:
    by_merchant: dict[str, list[dict[str, Any]]] = {}
    newest = ""
    for e in store.all_expenses(ws):
        newest = max(newest, e["date"])
        key = " ".join(str(e.get("merchant") or "").upper().split())
        if key and key not in ("UNKNOWN MERCHANT", "BANK ALERT") and e.get("channel") != "BANK_FEE":
            by_merchant.setdefault(key, []).append(e)
    out = []
    for merchant, rows in by_merchant.items():
        rows.sort(key=lambda r: r["date"])
        months = {r["date"][:7] for r in rows}
        if len(months) < MIN_MONTHS or len(rows) > PER_MONTH * len(months):
            continue
        # One charge per month: the one nearest the usual amount (a second small top-up is noise).
        middle = median(float(r["amount_ngn"]) for r in rows)
        per_month: dict[str, dict[str, Any]] = {}
        for r in rows:
            best = per_month.get(r["date"][:7])
            if best is None or abs(float(r["amount_ngn"]) - middle) < abs(float(best["amount_ngn"]) - middle):
                per_month[r["date"][:7]] = r
        picked = [per_month[m] for m in sorted(per_month)]
        days = [date.fromisoformat(r["date"][:10]) for r in picked]
        if not _monthly(days) or (date.fromisoformat(newest[:10]) - days[-1]).days > ACTIVE_DAYS:
            continue
        amounts = [float(r["amount_ngn"]) for r in picked]
        earlier = amounts[:-1]
        mid = median(earlier)
        steady = sum(1 for a in earlier if abs(a - mid) <= SPREAD * mid) >= max(2, len(earlier) - 1)
        if not steady:
            continue
        latest = amounts[-1]
        out.append({
            "merchant": merchant,
            "category": rows[-1].get("category"),
            "months": len(months),
            "usual_ngn": round(mid, 2),
            "latest_ngn": round(latest, 2),
            "last_date": picked[-1]["date"],
            "price_rise_pct": round((latest - mid) / mid * 100, 1) if latest >= mid * (1 + RISE) else None,
            # What it costs from here on: the new price when it rose, not a one-off that was twice as much.
            "yearly_ngn": round((latest if 1 + RISE <= latest / mid <= 2 else mid) * 12, 2),
        })
    out.sort(key=lambda r: (r["price_rise_pct"] is None, -r["usual_ngn"]))
    return out
