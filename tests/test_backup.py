"""Stage 8: backups and a restore drill."""

from __future__ import annotations

import tarfile

import pytest

from ml import backup

PW = "correct horse battery"
EXP = {"date": "2026-03-05", "narration": "POS PURCHASE SHOPRITE IKEJA", "amount_ngn": 2500}


def test_backup_restore_drill(make_client, tmp_path, monkeypatch):
    monkeypatch.setenv("EXPENSE_BACKUP_DIR", str(tmp_path / "backups"))
    c = make_client()
    j = c.post("/v1/auth/signup", json={"email": "ada@example.com", "password": PW}).json()
    h = {"Authorization": f"Bearer {j['token']}", "X-Workspace-Id": j["workspaces"][0]["id"]}
    for _ in range(3):
        assert c.post("/v1/expenses", json=EXP, headers=h).status_code == 201

    archive = backup.make_backup()
    assert archive.exists() and oct(archive.stat().st_mode)[-3:] == "600"
    assert backup.drill(archive) == {"expenses": 3, "income": 0, "users": 1, "workspaces": 2}  # with the legacy workspace

    # Lose a record, then restore the backup and get it back.
    exp_id = c.get("/v1/expenses", headers=h).json()["items"][0]["id"]
    assert c.delete(f"/v1/expenses/{exp_id}", headers=h).status_code == 204
    assert c.get("/v1/expenses", headers=h).json()["total"] == 2
    backup.restore(archive)
    assert c.get("/v1/expenses", headers=h).json()["total"] == 3
    # The account came back too: the same session still works.
    assert c.get("/v1/me", headers={"Authorization": h["Authorization"]}).status_code == 200


def test_only_the_newest_backups_are_kept(make_client, tmp_path, monkeypatch):
    monkeypatch.setenv("EXPENSE_BACKUP_DIR", str(tmp_path / "backups"))
    make_client()
    made = []
    for i in range(4):
        monkeypatch.setattr(backup, "datetime", _Clock(i))
        made.append(backup.make_backup(keep=2))
    assert backup.list_backups() == [made[3], made[2]]


def test_restore_refuses_a_backup_that_escapes_its_folder(make_client, tmp_path):
    make_client()
    evil = tmp_path / "evil.tar.gz"
    payload = tmp_path / "x.txt"
    payload.write_text("hi")
    with tarfile.open(evil, "w:gz") as tar:
        tar.add(payload, arcname="../../escaped.txt")
    with pytest.raises(tarfile.TarError):
        backup.restore(evil)
    assert not (tmp_path.parent / "escaped.txt").exists()


class _Clock:
    def __init__(self, n):
        self.n = n

    def now(self, tz=None):
        from datetime import datetime, timezone

        return datetime(2026, 12, 1 + self.n, tzinfo=timezone.utc)
