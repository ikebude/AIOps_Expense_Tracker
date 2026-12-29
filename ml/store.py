"""SQLite persistence (stdlib only; parameterised queries only).

Every row belongs to one workspace, and every function takes the workspace id and filters by it.
There is no function that reads across workspaces.
"""

from __future__ import annotations

import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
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
    ("expenses", "tag", "TEXT NOT NULL DEFAULT ''"),
)
_INDEXES = """
CREATE INDEX IF NOT EXISTS ix_expenses_ws_date ON expenses(workspace_id, date);
CREATE INDEX IF NOT EXISTS ix_corrections_ws ON corrections(workspace_id, applied);
CREATE TABLE IF NOT EXISTS rules (
  id INTEGER PRIMARY KEY AUTOINCREMENT, workspace_id TEXT NOT NULL, pattern TEXT NOT NULL,
  category TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE (workspace_id, pattern)
);
CREATE TABLE IF NOT EXISTS income (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, date TEXT NOT NULL, source TEXT NOT NULL DEFAULT '',
  narration TEXT NOT NULL, bank TEXT NOT NULL DEFAULT '', amount_kobo INTEGER NOT NULL CHECK (amount_kobo > 0),
  tag TEXT NOT NULL DEFAULT '', fingerprint TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_income_ws_date ON income(workspace_id, date);
CREATE UNIQUE INDEX IF NOT EXISTS ux_income_ws_fp ON income(workspace_id, fingerprint) WHERE fingerprint IS NOT NULL;
CREATE TABLE IF NOT EXISTS budgets (
  workspace_id TEXT NOT NULL, category TEXT NOT NULL, monthly_kobo INTEGER NOT NULL CHECK (monthly_kobo > 0),
  updated_at TEXT NOT NULL, PRIMARY KEY (workspace_id, category)
);
CREATE TABLE IF NOT EXISTS budget_alerts (
  workspace_id TEXT NOT NULL, month TEXT NOT NULL, category TEXT NOT NULL, level INTEGER NOT NULL,
  created_at TEXT NOT NULL, PRIMARY KEY (workspace_id, month, category, level)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_expenses_ws_fp ON expenses(workspace_id, fingerprint)
  WHERE fingerprint IS NOT NULL;
"""


def _migrate(conn: sqlite3.Connection) -> None:
    # BEGIN IMMEDIATE takes the write lock first, so two connections opening a fresh database
    # at the same moment can't both see a column missing and both try to add it.
    conn.execute("BEGIN IMMEDIATE")
    try:
        for table, column, decl in _MIGRATIONS:
            cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            if column not in cols:
                try:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
                except sqlite3.OperationalError as exc:  # another process got there first
                    if "duplicate column" not in str(exc):
                        raise
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    conn.executescript(_INDEXES)


_PREPARED: set[str] = set()
_PREPARE_LOCK = threading.Lock()


def _prepare(conn: sqlite3.Connection, path: Path) -> None:
    """Create and upgrade the tables once per database file per process, not on every connection."""
    key = str(path.resolve())
    if key in _PREPARED and path.exists():
        return
    with _PREPARE_LOCK:
        if key in _PREPARED and path.exists():
            return
        # WAL is kept in the file, so it's set once here; switching to it needs the file to itself,
        # which is why it isn't done on every connection any more.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(_SCHEMA)
        _migrate(conn)
        _PREPARED.add(key)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = get_settings().db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        _prepare(conn, path)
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
    d.setdefault("tag", "")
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
    tag: str = "",
) -> dict[str, Any]:
    exp_id = exp_id or f"EXP-{uuid.uuid4().hex[:12]}"
    created = now_iso()
    with connect() as c:
        c.execute(
            "INSERT INTO expenses (id, workspace_id, date, merchant, narration, channel, bank, amount_kobo, category,"
            " category_source, category_confidence, created_at, tag) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (exp_id, ws, date, merchant, narration, channel, bank, to_kobo(amount_ngn), category,
             category_source, category_confidence, created, tag),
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


def count_new_fingerprints(ws: str, fingerprints: list[str]) -> int:
    """How many of these imported rows are not saved yet (used to check a plan's allowance)."""
    if not fingerprints:
        return 0
    seen: set[str] = set()
    with connect() as c:
        for i in range(0, len(fingerprints), 500):
            chunk = fingerprints[i:i + 500]
            marks = ",".join("?" * len(chunk))
            seen.update(r[0] for r in c.execute(
                f"SELECT fingerprint FROM expenses WHERE workspace_id = ? AND fingerprint IN ({marks})", (ws, *chunk)
            ))
    return len(set(fingerprints) - seen)


def find_similar(ws: str, rows: list[dict[str, Any]], fingerprints: list[str]) -> set[int]:
    """Positions of rows whose date and amount match something saved from another source.

    The same payment can arrive as an alert today and in a statement next month, worded differently.
    Each saved row accounts for one new row, so two real ₦500 payments on a day aren't both held back."""
    if not rows:
        return set()
    dates = sorted({r["date"] for r in rows})
    out: set[int] = set()
    with connect() as c:
        for table, kind in (("expenses", "expense"), ("income", "income")):
            saved: dict[tuple[str, int], int] = {}
            known: set[str] = set()
            for r in c.execute(
                f"SELECT date, amount_kobo, fingerprint FROM {table} WHERE workspace_id = ? AND date BETWEEN ? AND ?",
                (ws, dates[0], dates[-1]),
            ):
                key = (r["date"], r["amount_kobo"])
                saved[key] = saved.get(key, 0) + 1
                if r["fingerprint"]:
                    known.add(r["fingerprint"])
            mine = [i for i, r in enumerate(rows) if r["tx_type"] == kind]
            for i in mine:  # already saved from this same source: handled by its fingerprint
                if fingerprints[i] in known:
                    saved[(rows[i]["date"], to_kobo(rows[i]["amount_ngn"]))] -= 1
            for i in mine:
                key = (rows[i]["date"], to_kobo(rows[i]["amount_ngn"]))
                if fingerprints[i] not in known and saved.get(key, 0) > 0:
                    saved[key] -= 1
                    out.add(i)
    return out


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


def list_expenses(
    ws: str, month: str | None, limit: int, offset: int, tag: str | None = None
) -> tuple[list[dict[str, Any]], int]:
    order = "ORDER BY date DESC, created_at DESC, id DESC LIMIT ? OFFSET ?"
    with connect() as c:
        where, args = "WHERE workspace_id = ?", [ws]
        if month:
            where += " AND substr(date, 1, 7) = ?"
            args.append(month)
        if tag:
            where += " AND tag = ?"
            args.append(tag)
        total = c.execute(f"SELECT COUNT(*) FROM expenses {where}", tuple(args)).fetchone()[0]
        rows = c.execute(f"SELECT * FROM expenses {where} {order}", (*args, limit, offset)).fetchall()
    return [_row_to_expense(r) for r in rows], total


def all_expenses(ws: str) -> list[dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT * FROM expenses WHERE workspace_id = ? ORDER BY date, id", (ws,)).fetchall()
    return [_row_to_expense(r) for r in rows]


def category_fingerprint(ws: str) -> tuple:
    """A cheap summary (count and kobo per category) that changes whenever the
    per-category spending statistics could change. Used to cache those statistics."""
    with connect() as c:
        rows = c.execute(
            "SELECT category, COUNT(*), SUM(amount_kobo) FROM expenses WHERE workspace_id = ?"
            " GROUP BY category ORDER BY category",
            (ws,),
        ).fetchall()
    return tuple(tuple(r) for r in rows)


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
        for table in ("rules", "income", "budgets", "budget_alerts"):
            c.execute(f"DELETE FROM {table} WHERE workspace_id = ?", (ws,))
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



# ---- income -------------------------------------------------------------------

def _row_to_income(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["amount_ngn"] = d.pop("amount_kobo") / 100
    for k in ("created_at", "workspace_id", "fingerprint"):
        d.pop(k, None)
    return d


def insert_income(ws: str, *, date: str, source: str, narration: str, bank: str, amount_ngn: float,
                  tag: str = "") -> dict[str, Any]:
    inc_id = f"INC-{uuid.uuid4().hex[:12]}"
    with connect() as c:
        c.execute(
            "INSERT INTO income (id, workspace_id, date, source, narration, bank, amount_kobo, tag, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (inc_id, ws, date, source, narration, bank, to_kobo(amount_ngn), tag, now_iso()),
        )
        row = c.execute("SELECT * FROM income WHERE workspace_id = ? AND id = ?", (ws, inc_id)).fetchone()
    return _row_to_income(row)


def insert_imported_income(ws: str, rows: list[dict[str, Any]]) -> tuple[int, int]:
    """Save imported income rows by fingerprint. Returns (saved, duplicates)."""
    created = now_iso()
    with connect() as c:
        before = c.total_changes
        c.executemany(
            "INSERT OR IGNORE INTO income (id, workspace_id, date, source, narration, bank, amount_kobo,"
            " fingerprint, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            [
                (f"INC-{uuid.uuid4().hex[:12]}", ws, r["date"], r.get("merchant", ""), r["narration"],
                 r.get("bank", ""), to_kobo(r["amount_ngn"]), r["fingerprint"], created)
                for r in rows
            ],
        )
        saved = c.total_changes - before
    return saved, len(rows) - saved


def list_income(ws: str, month: str | None, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
    where, args = "WHERE workspace_id = ?", [ws]
    if month:
        where += " AND substr(date, 1, 7) = ?"
        args.append(month)
    with connect() as c:
        total = c.execute(f"SELECT COUNT(*) FROM income {where}", tuple(args)).fetchone()[0]
        rows = c.execute(
            f"SELECT * FROM income {where} ORDER BY date DESC, created_at DESC, id DESC LIMIT ? OFFSET ?",
            (*args, limit, offset),
        ).fetchall()
    return [_row_to_income(r) for r in rows], total


def delete_income(ws: str, inc_id: str) -> bool:
    with connect() as c:
        return c.execute("DELETE FROM income WHERE workspace_id = ? AND id = ?", (ws, inc_id)).rowcount > 0


def delete_expense(ws: str, exp_id: str) -> bool:
    with connect() as c:
        return c.execute("DELETE FROM expenses WHERE workspace_id = ? AND id = ?", (ws, exp_id)).rowcount > 0


def month_income_kobo(ws: str, month: str) -> int:
    with connect() as c:
        return c.execute(
            "SELECT COALESCE(SUM(amount_kobo), 0) FROM income WHERE workspace_id = ? AND substr(date, 1, 7) = ?",
            (ws, month),
        ).fetchone()[0]


def income_months(ws: str) -> list[str]:
    with connect() as c:
        rows = c.execute(
            "SELECT DISTINCT substr(date, 1, 7) AS m FROM income WHERE workspace_id = ? ORDER BY m DESC", (ws,)
        ).fetchall()
    return [r["m"] for r in rows]


# ---- budgets --------------------------------------------------------------------

def set_budget(ws: str, category: str, monthly_ngn: float) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO budgets (workspace_id, category, monthly_kobo, updated_at) VALUES (?,?,?,?) "
            "ON CONFLICT(workspace_id, category) DO UPDATE SET monthly_kobo = excluded.monthly_kobo,"
            " updated_at = excluded.updated_at",
            (ws, category, to_kobo(monthly_ngn), now_iso()),
        )


def delete_budget(ws: str, category: str) -> bool:
    with connect() as c:
        return c.execute("DELETE FROM budgets WHERE workspace_id = ? AND category = ?", (ws, category)).rowcount > 0


def budgets(ws: str) -> dict[str, int]:
    with connect() as c:
        rows = c.execute("SELECT category, monthly_kobo FROM budgets WHERE workspace_id = ?", (ws,)).fetchall()
    return {r["category"]: r["monthly_kobo"] for r in rows}


def spent_by_category(ws: str, month: str) -> dict[str, int]:
    with connect() as c:
        rows = c.execute(
            "SELECT category, SUM(amount_kobo) AS k FROM expenses WHERE workspace_id = ? AND substr(date, 1, 7) = ?"
            " GROUP BY category",
            (ws, month),
        ).fetchall()
    return {r["category"]: r["k"] for r in rows}


def record_alert(ws: str, month: str, category: str, level: int) -> bool:
    """True the first time this level is reached for this category this month."""
    with connect() as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO budget_alerts (workspace_id, month, category, level, created_at) VALUES (?,?,?,?,?)",
            (ws, month, category, level, now_iso()),
        )
        return cur.rowcount > 0


def tag_totals(ws: str, month: str) -> list[dict[str, Any]]:
    with connect() as c:
        rows = c.execute(
            "SELECT tag, SUM(amount_kobo) AS k, COUNT(*) AS n FROM expenses WHERE workspace_id = ?"
            " AND substr(date, 1, 7) = ? AND tag != '' GROUP BY tag ORDER BY k DESC, tag",
            (ws, month),
        ).fetchall()
    return [{"tag": r["tag"], "total_ngn": r["k"] / 100, "count": r["n"]} for r in rows]


def expenses_for_export(ws: str, month: str | None) -> list[dict[str, Any]]:
    where, args = "WHERE workspace_id = ?", [ws]
    if month:
        where += " AND substr(date, 1, 7) = ?"
        args.append(month)
    with connect() as c:
        rows = c.execute(f"SELECT * FROM expenses {where} ORDER BY date, id", tuple(args)).fetchall()
    return [_row_to_expense(r) for r in rows]
