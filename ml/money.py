"""Budgets, budget alerts and the monthly summary email.

A budget is a monthly naira limit for one category. When spending in that category reaches 80%
and then 100% of its budget in a month, the workspace's owners and members get one email each
time (never twice for the same level in the same month), if they keep summary emails on.
"""

from __future__ import annotations

import datetime as dt
import sys
from typing import Any

from ml import mail, store
from ml.auth import get_control_plane

LEVELS = (80, 100)


def _ngn(kobo: int) -> str:
    return f"₦{kobo / 100:,.2f}"


def month_passed_pct(month: str, today: dt.date | None = None) -> float:
    """How much of the month has gone, in percent (100 for a past month, 0 for a future one)."""
    today = today or dt.date.today()
    first = dt.date.fromisoformat(month + "-01")
    nxt = (first.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    if today < first:
        return 0.0
    if today >= nxt:
        return 100.0
    return round(today.day / (nxt - first).days * 100, 1)


def budget_status(ws: str, month: str, today: dt.date | None = None) -> list[dict[str, Any]]:
    """Each budget with what's spent, and whether spending is ahead of the month: 70% of Feeding
    gone by the 12th is ahead, even though the budget isn't used up yet."""
    limits = store.budgets(ws)
    spent = store.spent_by_category(ws, month)
    passed = month_passed_pct(month, today)
    out = []
    for category in sorted(limits):
        limit, used = limits[category], spent.get(category, 0)
        pct = round(used / limit * 100, 1)
        out.append({
            "category": category,
            "budget_ngn": limit / 100,
            "spent_ngn": used / 100,
            "left_ngn": (limit - used) / 100,
            "used_pct": pct,
            "month_passed_pct": passed,
            # Ahead of pace: 15 points or more over the share of the month gone, before the end.
            "ahead_of_pace": pct < 100 and passed < 100 and pct - passed >= 15,
            "status": "over" if pct >= 100 else "near" if pct >= LEVELS[0] else "ok",
        })
    return out


def _recipients(ws: str) -> list[str]:
    control = get_control_plane()
    return [
        m["email"] for m in control.members(ws)
        if m["role"] in ("owner", "member") and control.wants_digest(int(m["id"]))
    ]


def check_budget(ws: str, category: str, month: str) -> dict[str, Any] | None:
    """Call after an expense is saved. Returns the alert to show, and emails it the first time."""
    limit = store.budgets(ws).get(category)
    if not limit:
        return None
    used = store.spent_by_category(ws, month).get(category, 0)
    reached = [lvl for lvl in LEVELS if used * 100 >= limit * lvl]
    if not reached:
        return None
    level = reached[-1]
    alert = {"category": category, "level": level, "spent_ngn": used / 100, "budget_ngn": limit / 100}
    if store.record_alert(ws, month, category, level):
        workspace = get_control_plane().get_workspace(ws)
        name = workspace.name if workspace else "your workspace"
        what = "has gone over" if level >= 100 else "has reached 80% of"
        subject = f"{category} {what} its budget in {name}"
        body = (
            f"Spending on {category} in {name} {what} its {month} budget: {_ngn(used)} of {_ngn(limit)}.\n\n"
            f"See your budgets at {mail.public_url()}/\n\n"
            "You get this because summary emails are on. You can turn them off in your account settings.\n"
            f"{mail.APP_NAME}"
        )
        control = get_control_plane()
        for email in _recipients(ws):
            mail.enqueue(control, email, subject, body)
    return alert


def monthly_summary(ws: str, month: str) -> dict[str, Any]:
    total_k, count, cats = store.month_totals(ws, month)
    income_k = store.month_income_kobo(ws, month)
    return {
        "month": month,
        "spent_ngn": total_k / 100,
        "expenses": count,
        "income_ngn": income_k / 100,
        "net_ngn": (income_k - total_k) / 100,
        "top_categories": cats[:5],
        "budgets": budget_status(ws, month),
        "tags": store.tag_totals(ws, month),
    }


def summary_text(name: str, s: dict[str, Any]) -> str:
    lines = [
        f"Your {s['month']} summary for {name}",
        "",
        f"Spent: ₦{s['spent_ngn']:,.2f} across {s['expenses']} expenses",
        f"Income: ₦{s['income_ngn']:,.2f}",
        f"Left over: ₦{s['net_ngn']:,.2f}" if s["net_ngn"] >= 0 else f"Overspent: ₦{-s['net_ngn']:,.2f}",
    ]
    if s["top_categories"]:
        lines += ["", "Where it went:"]
        lines += [f"- {c['category']}: ₦{c['total_ngn']:,.2f}" for c in s["top_categories"]]
    if s["budgets"]:
        lines += ["", "Budgets:"]
        for b in s["budgets"]:
            state = {"over": "over budget", "near": "nearly used", "ok": "on track"}[b["status"]]
            lines.append(f"- {b['category']}: ₦{b['spent_ngn']:,.2f} of ₦{b['budget_ngn']:,.2f} ({state})")
    return "\n".join(lines)


def previous_month(today: dt.date | None = None) -> str:
    first = (today or dt.date.today()).replace(day=1)
    return (first - dt.timedelta(days=1)).strftime("%Y-%m")


def send_monthly(month: str | None = None) -> int:
    """Email every workspace's summary for ``month`` (default: last month). Returns emails queued.

    Run on the 1st of each month, e.g. cron: 0 7 1 * *  python -m ml.money monthly
    """
    month = month or previous_month()
    control = get_control_plane()
    queued = 0
    for w in control.admin_list_workspaces():
        if w["suspended"] or (store.count_expenses(w["id"]) == 0 and store.month_income_kobo(w["id"], month) == 0):
            continue
        s = monthly_summary(w["id"], month)
        if s["expenses"] == 0 and s["income_ngn"] == 0:
            continue
        body = summary_text(w["name"], s) + (
            f"\n\nOpen the app: {mail.public_url()}/\n\n"
            "You get this because summary emails are on. You can turn them off in your account settings.\n"
            f"{mail.APP_NAME}"
        )
        for email in _recipients(w["id"]):
            mail.enqueue(control, email, f"Your {month} money summary for {w['name']}", body, send_now=False)
            queued += 1
    mail.send_pending(control)
    return queued


if __name__ == "__main__":
    if sys.argv[1:2] == ["monthly"]:
        print(f"Queued {send_monthly(sys.argv[2] if len(sys.argv) > 2 else None)} summary email(s).")
    else:
        print("usage: python -m ml.money monthly [YYYY-MM]")
        sys.exit(2)
