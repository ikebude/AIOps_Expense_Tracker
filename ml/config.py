"""Runtime settings read from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _path(name: str, default: str) -> Path:
    p = Path(os.environ.get(name, "") or default)
    return p if p.is_absolute() else REPO_ROOT / p


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    api_key: str
    allowed_origins: list[str]
    db_path: Path
    control_db_path: Path
    model_path: Path
    dataset_path: Path
    demo_data: bool
    rate_limit_per_minute: int
    feedback_rate_limit_per_minute: int
    feedback_batch_size: int
    allow_signup: bool
    auth_rate_limit_per_minute: int


def get_settings() -> Settings:
    """Read settings from os.environ on every call (no caching) so tests can monkeypatch."""
    origins = os.environ.get("ALLOWED_ORIGINS", "") or "http://localhost:5173"
    return Settings(
        api_key=os.environ.get("EXPENSE_API_KEY", ""),
        allowed_origins=[o.strip() for o in origins.split(",") if o.strip()],
        db_path=_path("EXPENSES_DB_PATH", "data/expenses.db"),
        control_db_path=_path("CONTROL_DB_PATH", "data/control.db"),
        model_path=_path("MODEL_PATH", "models/categoriser.joblib"),
        dataset_path=_path("DATASET_PATH", "data/ngn_expenses_labelled.csv"),
        # Owner decision: synthetic demo rows load only when DEMO_DATA=1 (off by default).
        demo_data=os.environ.get("DEMO_DATA", "").strip().lower() in ("1", "true", "yes"),
        rate_limit_per_minute=_int("RATE_LIMIT_PER_MINUTE", 60),
        feedback_rate_limit_per_minute=_int("FEEDBACK_RATE_LIMIT_PER_MINUTE", 10),
        feedback_batch_size=_int("FEEDBACK_BATCH_SIZE", 20),
        allow_signup=os.environ.get("ALLOW_SIGNUP", "1").strip().lower() not in ("0", "false", "no"),
        auth_rate_limit_per_minute=_int("AUTH_RATE_LIMIT_PER_MINUTE", 10),
    )


MIN_API_KEY_LENGTH = 24


def check_settings(settings: Settings) -> list[str]:
    """Plain-language warnings about risky settings, logged once at startup."""
    warnings: list[str] = []
    if settings.api_key and len(settings.api_key) < MIN_API_KEY_LENGTH:
        warnings.append(f"EXPENSE_API_KEY is shorter than {MIN_API_KEY_LENGTH} characters; use a long random key.")
    if settings.api_key:
        warnings.append(
            "EXPENSE_API_KEY is set: it opens the pre-accounts workspace. Move to accounts and remove it when you can."
        )
    if "*" in settings.allowed_origins:
        warnings.append("ALLOWED_ORIGINS contains '*'; list the real web address instead.")
    if settings.demo_data:
        warnings.append("DEMO_DATA is on: synthetic expenses load into an empty database.")
    if settings.rate_limit_per_minute <= 0 or settings.feedback_rate_limit_per_minute <= 0:
        warnings.append("A rate limit is 0 or below, which blocks every request it covers.")
    public = os.getenv("EXPENSE_PUBLIC_URL", "")
    if public.startswith("http://") and not any(h in public for h in ("localhost", "127.0.0.1")):
        warnings.append("EXPENSE_PUBLIC_URL is not https: links in emails would send people to an unencrypted page.")
    if os.getenv("EXPENSE_BILLING_ENFORCE", "0") == "1" and not os.getenv("EXPENSE_PAYSTACK_SECRET_KEY"):
        warnings.append("EXPENSE_BILLING_ENFORCE is on but Paystack isn't set up, so nobody can pay to lift a limit.")
    key = os.getenv("EXPENSE_PAYSTACK_SECRET_KEY", "")
    if key and not key.startswith(("sk_test_", "sk_live_")):
        warnings.append("EXPENSE_PAYSTACK_SECRET_KEY doesn't look like a Paystack secret key (sk_test_ or sk_live_).")
    return warnings
