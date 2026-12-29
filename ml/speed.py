"""Speed check: time the busiest requests against a workspace holding 5,000 expenses.

    python -m ml.speed            # print the table and write reports/speed.json
    python -m ml.speed --check    # also fail if any request is slower than its budget

Runs in-process against throwaway databases, so it measures the app, not the network.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import tempfile
import time
from pathlib import Path

ROWS = 5000
RUNS = 30
# Generous budgets (95th percentile, milliseconds) for a small shared server.
BUDGET_MS = {
    "import 5,000-row statement": 15_000,
    "list expenses (50)": 250,
    "monthly summary": 250,
    "categorise one expense": 100,
    "add one expense": 300,
}


def _statement(n: int) -> str:
    lines = ["Date,Narration,Debit,Credit"]
    for i in range(n):
        lines.append(f"{1 + i % 28:02d}/{1 + (i // 28) % 12:02d}/2025,POS PURCHASE SHOP {i % 300} IKEJA REF{i},"
                     f"{100 + i % 9000}.00,")
    return "\n".join(lines)


def _p(values: list[float], q: float) -> float:
    values = sorted(values)
    return values[min(len(values) - 1, int(round(q * (len(values) - 1))))]


def run() -> dict[str, dict[str, float]]:
    tmp = Path(tempfile.mkdtemp(prefix="speed-"))
    os.environ.update({
        "EXPENSES_DB_PATH": str(tmp / "e.db"), "CONTROL_DB_PATH": str(tmp / "c.db"),
        "MODEL_PATH": str(tmp / "m.joblib"), "EXPENSE_API_KEY": "",
        "RATE_LIMIT_PER_MINUTE": "100000", "FEEDBACK_RATE_LIMIT_PER_MINUTE": "100000",
        "AUTH_RATE_LIMIT_PER_MINUTE": "100000",
    })
    os.environ.pop("DEMO_DATA", None)
    from fastapi.testclient import TestClient

    from ml import api

    api.reset_state()
    results: dict[str, dict[str, float]] = {}
    with TestClient(api.app) as c:
        j = c.post("/v1/auth/signup", json={"email": "speed@example.com", "password": "timing run passphrase 1"}).json()
        h = {"Authorization": f"Bearer {j['token']}", "X-Workspace-Id": j["workspaces"][0]["id"]}

        t = time.perf_counter()
        r = c.post("/v1/csv/import", json={"csv_text": _statement(ROWS), "save": True}, headers=h)
        r.raise_for_status()
        once = (time.perf_counter() - t) * 1000
        results["import 5,000-row statement"] = {"p50_ms": once, "p95_ms": once, "runs": 1}

        exp = {"date": "2025-06-05", "narration": "POS PURCHASE SHOPRITE IKEJA", "amount_ngn": 2500}
        cases = {
            "list expenses (50)": lambda: c.get("/v1/expenses?limit=50", headers=h),
            "monthly summary": lambda: c.get("/v1/summary", headers=h),
            "categorise one expense": lambda: c.post("/v1/categorise", json={"narration": "UBER TRIP LAGOS"}, headers=h),
            "add one expense": lambda: c.post("/v1/expenses", json=exp, headers=h),
        }
        for name, call in cases.items():
            call().raise_for_status()  # warm up
            times = []
            for _ in range(RUNS):
                t = time.perf_counter()
                call().raise_for_status()
                times.append((time.perf_counter() - t) * 1000)
            results[name] = {"p50_ms": statistics.median(times), "p95_ms": _p(times, 0.95), "runs": RUNS}
    api.reset_state()
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="fail when a request is over budget")
    ap.add_argument("--out", default="reports/speed.json")
    args = ap.parse_args()
    results = run()
    slow = []
    print(f"{'request':32} {'p50 ms':>9} {'p95 ms':>9} {'budget':>8}")
    for name, r in results.items():
        budget = BUDGET_MS[name]
        print(f"{name:32} {r['p50_ms']:9.1f} {r['p95_ms']:9.1f} {budget:8d}")
        if r["p95_ms"] > budget:
            slow.append(name)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({"rows": ROWS, "results": results, "budget_ms": BUDGET_MS}, indent=2) + "\n")
    if args.check and slow:
        print("Over budget:", ", ".join(slow))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
