"""Back up and restore everything the server keeps.

    python -m ml.backup                 # make a backup now (keeps the newest 14)
    python -m ml.backup list            # list backups, newest first
    python -m ml.backup restore FILE    # put a backup back (stop the API first)
    python -m ml.backup drill           # restore the newest backup into a scratch folder and check it

A backup is one .tar.gz holding a consistent copy of both databases (expenses and accounts,
taken with SQLite's online backup, so the API can keep running), the shared model and every
workspace's own model. Backups go to EXPENSE_BACKUP_DIR (default: a "backups" folder next to
the model). They are not encrypted: copy them off the server encrypted (see GOING_LIVE.md).
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
import tarfile
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from ml.config import get_settings

KEEP = 14


def backup_dir() -> Path:
    raw = os.getenv("EXPENSE_BACKUP_DIR", "").strip()
    return Path(raw) if raw else get_settings().model_path.parent / "backups"


def _copy_db(src: Path, dest: Path) -> None:
    """Copy one SQLite database page by page under SQLite's own locking (safe while it is in use)."""
    if not src.exists():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(src, timeout=30)) as source, closing(sqlite3.connect(dest, timeout=30)) as target:
        source.backup(target)


def make_backup(keep: int = KEEP) -> Path:
    s = get_settings()
    out_dir = backup_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        _copy_db(s.db_path, t / "expenses.db")
        _copy_db(s.control_db_path, t / "control.db")
        if s.model_path.exists():
            shutil.copy2(s.model_path, t / "categoriser.joblib")
        ws_models = s.model_path.parent / "workspaces"
        if ws_models.is_dir():
            shutil.copytree(ws_models, t / "workspaces")
        final = out_dir / f"expense-tracker-{stamp}.tar.gz"
        partial = final.with_suffix(".partial")
        with tarfile.open(partial, "w:gz") as tar:
            for item in sorted(t.iterdir()):
                tar.add(item, arcname=item.name)
        os.chmod(partial, 0o600)
        partial.replace(final)
    for old in list_backups()[keep:]:
        old.unlink(missing_ok=True)
    return final


def list_backups() -> list[Path]:
    d = backup_dir()
    return sorted(d.glob("expense-tracker-*.tar.gz"), reverse=True) if d.is_dir() else []


def _safe_extract(archive: Path, dest: Path) -> None:
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(dest, filter="data")  # refuses absolute paths, .. and links out of dest


def restore(archive: Path) -> None:
    """Replace the live files with the backup's. Stop the API first."""
    s = get_settings()
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        _safe_extract(archive, t)
        _check(t)
        # Databases are written back through SQLite, so its journal files stay consistent.
        _copy_db(t / "expenses.db", s.db_path)
        _copy_db(t / "control.db", s.control_db_path)
        if (t / "categoriser.joblib").exists():
            s.model_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(t / "categoriser.joblib", s.model_path)
        ws_target = s.model_path.parent / "workspaces"
        if (t / "workspaces").is_dir():
            if ws_target.exists():
                shutil.rmtree(ws_target)
            shutil.copytree(t / "workspaces", ws_target)


def _check(folder: Path) -> dict[str, int]:
    """Open the databases in a backup and count what's in them; raises if one is damaged."""
    counts: dict[str, int] = {}
    for name, tables in (("expenses.db", ("expenses", "income")), ("control.db", ("users", "workspaces"))):
        path = folder / name
        if not path.exists():
            continue
        with closing(sqlite3.connect(path)) as conn:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError(f"{name} in the backup is damaged")
            for table in tables:
                try:
                    counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                except sqlite3.OperationalError:
                    counts[table] = 0
    return counts


def drill(archive: Path | None = None) -> dict[str, int]:
    """Unpack a backup somewhere harmless and check every database in it opens and counts."""
    archive = archive or (list_backups() or [None])[0]
    if archive is None:
        raise RuntimeError("No backups to check")
    with tempfile.TemporaryDirectory() as tmp:
        _safe_extract(archive, Path(tmp))
        return _check(Path(tmp))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", nargs="?", default="make", choices=["make", "list", "restore", "drill"])
    ap.add_argument("file", nargs="?")
    args = ap.parse_args(argv)
    if args.action == "make":
        print(make_backup())
    elif args.action == "list":
        for p in list_backups():
            print(p)
    elif args.action == "restore":
        if not args.file:
            ap.error("restore needs the backup file")
        restore(Path(args.file))
        print("Restored. Start the API again.")
    else:
        counts = drill(Path(args.file) if args.file else None)
        print("Backup opens and checks out:", ", ".join(f"{k} {v}" for k, v in counts.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
