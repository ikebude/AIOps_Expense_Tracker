"""SQLite persistence (stdlib only; parameterised queries only).

Every row belongs to one workspace, and every function takes the workspace id and filters by it.
There is no function that reads across workspaces.
"""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Iterator

from ml.accounts import LEGACY_WORKSPACE_ID
from ml.config import get_settings

_SCHEMA = """
CREATE TABLE IF NOT EXISTS expenses (
  id TEXT PRIMARY KEY,
  date TEXT NOT NULL,
  merchant TEXT NOT NULL DEFAULT '',
  narration TEXT NOT NULL,
  channel TEXT NOT NULL DEFAULT 'POS',
  bank TEXT NOT NULL DEFAULT '',
  amount_kobo INTEGER NOT NULL CHECK (amount_kobo > 0),
  category TEXT NOT NULL,
  category_source TEXT NOT NULL,
  category_confidence REAL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_expenses_date ON expenses(date);
CREATE TABLE IF NOT EXISTS corrections (
  id INTEGER PRIMARY KEY AUTOINCREMENT, merchant TEXT, narration TEXT NOT NULL, channel TEXT, bank TEXT,
  category TEXT NOT NULL, created_at TEXT NOT NULL, applied INTEGER NOT NULL DEFAULT 0
);
"""

# Columns added when accounts arrived. Rows saved before then belong to the legacy workspace,
# which the server owner can hand to an account with: python -m ml.admin claim-legacy EMAIL
_MIGRATIONS = (
    ("expenses", "workspace_id", f"TEXT NOT NULL DEFAULT '{LEGACY_WORKSPACE_ID}'"),
    ("corrections", "workspace_id", f"TEXT NOT NULL DEFAULT '{LEGACY_WORKSPACE_ID}'"),
    ("expenses", "fingerprint", "TEXT"),
)
_INDEXES = """
CREATE INDEX IF NOT EXISTS ix_expenses_ws_date ON expenses(workspace_id, date);
CREATE INDEX IF NOT EXISTS ix_corrections_ws ON corrections(workspace_id, applied);
CREATE TABLE IF NOT EXISTS rules (
  id INTEGER PRIMARY KEY AUTOINCREMENT, workspace_id TEXT NOT NULL, pattern TEXT NOT NULL,
  category TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE (workspace_id, pattern)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_expenses_ws_fp ON expenses(workspace_id, fingerprint)
  WHERE fingerprint IS NOT NULL;
"""


def _migrate(conn: sqlite3.Connection) -> None:
    for table, column, decl in _MIGRATIONS:
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
    conn.executescript(_INDEXES)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = get_settings().db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(_SCHEMA)
        _migrate(conn)
        with conn:
            yield conn
    finally:
        conn.close()


# ---- corrections -------------------------------------------------------------

def add_correction(ws: str, merchant: str, narration: str, channel: str, bank: str, category: str) -> int:
    """Insert a correction and return the workspace's number of pending (unapplied) ones."""
    with connect() as c:
        c.execute(
            "INSERT INTO corrections (workspace_id, merchant, narration, channel, bank, category, created_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (ws, merchant, narration, channel, bank, category, now_iso()),
        )
        return c.execute(
            "SELECT COUNT(*) FROM corrections WHERE workspace_id = ? AND applied = 0", (ws,)
        ).fetchone()[0]


def pending_count(ws: str) -> int:
    with connect() as c:
        return c.execute(
            "SELECT COUNT(*) FROM corrections WHERE workspace_id = ? AND applied = 0", (ws,)
        ).fetchone()[0]


def all_corrections(ws: str) -> list[dict[str, Any]]:
    with connect() as c:
        rows = c.execute(
            "SELECT id, merchant, narration, channel, bank, category, applied FROM corrections"
            " WHERE workspace_id = ? ORDER BY id",
            (ws,),
        ).fetchall()
    return [dict(r) for r in rows]


def mark_applied(ws: str, max_id: int) -> None:
    with connect() as c:
        c.execute("UPDATE corrections SET applied = 1 WHERE workspace_id = ? AND id <= ?", (ws, max_id))


# ---- expenses ----------------------------------------------------------------

def to_kobo(amount_ngn: float) -> int:
    return int((Decimal(str(amount_ngn)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _row_to_expense(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["amount_ngn"] = d.pop("amount_kobo") / 100
    d.pop("created_at", None)
    d.pop("workspace_id", None)
    d.pop("fingerprint", None)
    return d


def count_expenses(ws: str) -> int:
    with connect() as c:
        return c.execute("SELECT COUNT(*) FROM expenses WHERE workspace_id = ?", (ws,)).fetchone()[0]


def has_seed_rows(ws: str) -> bool:
    with connect() as c:
        return c.execute(
            "SELECT 1 FROM expenses WHERE workspace_id = ? AND category_source = 'seed' LIMIT 1", (ws,)
        ).fetchone() is not None


def insert_expense(
    ws: str, *, date: str, merchant: str, narration: str, channel: str, bank: str, amount_ngn: float,
    category: str, category_source: str, category_confidence: float | None, exp_id: str | None = None,
) -> dict[str, Any]:
    exp_id = exp_id or f"EXP-{uuid.uuid4().hex[:12]}"
    created = now_iso()
    with connect() as c:
        c.execute(
            "INSERT INTO expenses (id, workspace_id, date, merchant, narration, channel, bank, amount_kobo, category,"
            " category_source, category_confidence, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (exp_id, ws, date, merchant, narration, channel, bank, to_kobo(amount_ngn), category,
             category_source, category_confidence, created),
        )
        row = c.execute("SELECT * FROM expenses WHERE workspace_id = ? AND id = ?", (ws, exp_id)).fetchone()
    return _row_to_expense(row)


def insert_imported(ws: str, rows: list[dict[str, Any]]) -> tuple[int, int]:
    """Save imported rows that carry a ``fingerprint``; rows already saved are left alone.

    Returns (saved, duplicates)."""
    created = now_iso()
    with connect() as c:
        before = c.total_changes
        c.executemany(
            "INSERT OR IGNORE INTO expenses (id, workspace_id, date, merchant, narration, channel, bank, amount_kobo,"
            " category, category_source, category_confidence, created_at, fingerprint)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (f"EXP-{uuid.uuid4().hex[:12]}", ws, r["date"], r["merchant"], r["narration"], r["channel"],
                 r["bank"], to_kobo(r["amount_ngn"]), r["category"], r["category_source"],
                 r.get("category_confidence"), created, r["fingerprint"])
                for r in rows
            ],
        )
        saved = c.total_changes - before
    return saved, len(rows) - saved


def seed_rows(ws: str, rows: list[dict[str, Any]]) -> None:
    """Bulk insert dataset rows as category_source='seed' (only into an empty table)."""
    created = now_iso()
    with connect() as c:
        c.executemany(
            "INSERT OR IGNORE INTO expenses (id, workspace_id, date, merchant, narration, channel, bank, amount_kobo,"
            " category, category_source, category_confidence, created_at) VALUES (?,?,?,?,?,?,?,?,?,'seed',NULL,?)",
            [
                (r["tx_id"], ws, r["date"], r["merchant"], r["narration"], r["channel"], r["bank"],
                 to_kobo(r["amount_ngn"]), r["category"], created)
                for r in rows
            ],
        )


def list_expenses(ws: str, month: str | None, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
    order = "ORDER BY date DESC, created_at DESC, id DESC LIMIT ? OFFSET ?"
    with connect() as c:
        if month:
            where, args = "WHERE workspace_id = ? AND substr(date, 1, 7) = ?", (ws, month)
        else:
            where, args = "WHERE workspace_id = ?", (ws,)
        total = c.execute(f"SELECT COUNT(*) FROM expenses {where}", args).fetchone()[0]
        rows = c.execute(f"SELECT * FROM expenses {where} {order}", (*args, limit, offset)).fetchall()
    return [_row_to_expense(r) for r in rows], total


def all_expenses(ws: str) -> list[dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT * FROM expenses WHERE workspace_id = ? ORDER BY date, id", (ws,)).fetchall()
    return [_row_to_expense(r) for r in rows]


def available_months(ws: str) -> list[str]:
    with connect() as c:
        rows = c.execute(
            "SELECT DISTINCT substr(date, 1, 7) AS m FROM expenses WHERE workspace_id = ? ORDER BY m DESC", (ws,)
        ).fetchall()
    return [r["m"] for r in rows]


def month_totals(ws: str, month: str) -> tuple[int, int, list[dict[str, Any]]]:
    """Return (total_kobo, count, by_category) for a month, summed in integer kobo."""
    with connect() as c:
        rows = c.execute(
            "SELECT category, SUM(amount_kobo) AS kobo, COUNT(*) AS n FROM expenses"
            " WHERE workspace_id = ? AND substr(date, 1, 7) = ? GROUP BY category ORDER BY kobo DESC, category",
            (ws, month),
        ).fetchall()
    cats = [{"category": r["category"], "total_ngn": r["kobo"] / 100, "count": r["n"]} for r in rows]
    return sum(r["kobo"] for r in rows), sum(r["n"] for r in rows), cats


def delete_workspace_data(ws: str) -> int:
    """Remove every expense, correction and rule of one workspace. Returns expenses removed."""
    with connect() as c:
        n = c.execute("DELETE FROM expenses WHERE workspace_id = ?", (ws,)).rowcount
        c.execute("DELETE FROM corrections WHERE workspace_id = ?", (ws,))
        c.execute("DELETE FROM rules WHERE workspace_id = ?", (ws,))
    return n


# ---- rules and category changes ----------------------------------------------

MAX_RULES = 200


def list_rules(ws: str) -> list[dict[str, Any]]:
    with connect() as c:
        rows = c.execute(
            "SELECT id, pattern, category, created_at FROM rules WHERE workspace_id = ? ORDER BY id", (ws,)
        ).fetchall()
    return [dict(r) for r in rows]


def add_rule(ws: str, pattern: str, category: str) -> dict[str, Any] | None:
    """Add or replace the rule for this pattern. None when the workspace already has MAX_RULES."""
    with connect() as c:
        existing = c.execute(
            "SELECT id FROM rules WHERE workspace_id = ? AND pattern = ?", (ws, pattern)
        ).fetchone()
        if existing is None:
            n = c.execute("SELECT COUNT(*) FROM rules WHERE workspace_id = ?", (ws,)).fetchone()[0]
            if n >= MAX_RULES:
                return None
        c.execute(
            "INSERT INTO rules (workspace_id, pattern, category, created_at) VALUES (?,?,?,?) "
            "ON CONFLICT(workspace_id, pattern) DO UPDATE SET category = excluded.category",
            (ws, pattern, category, now_iso()),
        )
        row = c.execute(
            "SELECT id, pattern, category, created_at FROM rules WHERE workspace_id = ? AND pattern = ?",
            (ws, pattern),
        ).fetchone()
    return dict(row)


def delete_rule(ws: str, rule_id: int) -> bool:
    with connect() as c:
        return c.execute("DELETE FROM rules WHERE workspace_id = ? AND id = ?", (ws, rule_id)).rowcount > 0


def get_expense(ws: str, exp_id: str) -> dict[str, Any] | None:
    with connect() as c:
        row = c.execute("SELECT * FROM expenses WHERE workspace_id = ? AND id = ?", (ws, exp_id)).fetchone()
    return _row_to_expense(row) if row else None


def set_category(ws: str, exp_id: str, category: str) -> dict[str, Any] | None:
    with connect() as c:
        cur = c.execute(
            "UPDATE expenses SET category = ?, category_source = 'user', category_confidence = NULL"
            " WHERE workspace_id = ? AND id = ?",
            (category, ws, exp_id),
        )
        if cur.rowcount == 0:
            return None
        row = c.execute("SELECT * FROM expenses WHERE workspace_id = ? AND id = ?", (ws, exp_id)).fetchone()
    return _row_to_expense(row)
