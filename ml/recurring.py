"""Charges that come back every month, and the ones whose price went up.

A merchant counts as repeating when it charged in at least three different months, with
amounts within 15% of their middle value. A price rise is the latest charge 10% or more above
the middle of the earlier ones (DStv, a gym, cloud hosting, a school's monthly fee).
"""

from __future__ import annotations

from statistics import median
from typing import Any

from ml import store

MIN_MONTHS = 3
SPREAD = 0.15
RISE = 0.10


def find(ws: str) -> list[dict[str, Any]]:
    by_merchant: dict[str, list[dict[str, Any]]] = {}
    for e in store.all_expenses(ws):
        key = " ".join(str(e.get("merchant") or "").upper().split())
        if key and key not in ("UNKNOWN MERCHANT", "BANK ALERT"):
            by_merchant.setdefault(key, []).append(e)
    out = []
    for merchant, rows in by_merchant.items():
        rows.sort(key=lambda r: r["date"])
        months = {r["date"][:7] for r in rows}
        if len(months) < MIN_MONTHS:
            continue
        # One charge per month: the largest that month (a second small top-up is noise).
        per_month: dict[str, float] = {}
        for r in rows:
            m = r["date"][:7]
            per_month[m] = max(per_month.get(m, 0.0), float(r["amount_ngn"]))
        amounts = [per_month[m] for m in sorted(per_month)]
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
            "last_date": rows[-1]["date"],
            "price_rise_pct": round((latest - mid) / mid * 100, 1) if latest >= mid * (1 + RISE) else None,
            "yearly_ngn": round(mid * 12, 2),
        })
    out.sort(key=lambda r: (r["price_rise_pct"] is None, -r["usual_ngn"]))
    return out
