"""FastAPI Service for AIOps Expense Tracker ML & Analytics."""

from __future__ import annotations

import csv
from collections import OrderedDict
import datetime as dt
import logging
import os
import threading
from contextlib import asynccontextmanager
import time
from decimal import Decimal
from typing import Any, Literal

import pandas as pd
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, field_validator

from ml.analytics import detect_spending_anomalies, forecast_category_spend
from ml.categoriser import ExpenseCategoriser
from ml.config import check_settings, get_settings
from ml import store
from ml.data import ALL_CATEGORIES, CATEGORIES, generate_ngn_expenses_dataset
from ml.account_api import router as account_router
from ml.accounts import LEGACY_WORKSPACE_ID, AccountError
from ml import billing, learning, money, recurring, reqctx, tax, xlsx
from ml.exporting import rows_to_csv
from ml.auth import Principal, can_own, can_read, can_write, get_control_plane, maybe_read, reset_control_planes
from ml.security import limiter, rate_limit_default, rate_limit_feedback
from ml.ingestion import (
    EARLIEST_DATE,
    MAPPABLE,
    extract_receipt_fields,
    fingerprint_rows,
    parse_bank_csv_report,
)
from ml import ocr, statements

_STATE: dict[str, Any] = {}
_STATE_LOCK = threading.Lock()
_BASE_ROWS = 450
MAX_CSV_ROWS = 5000  # rows are classified in one batch; bounds request time and response size
log = logging.getLogger("ml.api")


def reset_state() -> None:
    """Clear cached state (used by tests)."""
    with _STATE_LOCK:
        _STATE.clear()
    limiter.reset()
    reset_control_planes()
    learning.reset()


def _get_state() -> dict[str, Any]:
    with _STATE_LOCK:
        if "df" not in _STATE:
            settings = get_settings()
            if settings.dataset_path.exists():
                df = pd.read_csv(settings.dataset_path)
            else:
                df = generate_ngn_expenses_dataset(n_rows=600, seed=42)
            model = None
            # NOTE: joblib files are pickles; only load from a trusted local path.
            if settings.model_path.exists():
                try:
                    model = ExpenseCategoriser.load(settings.model_path)
                except Exception:  # noqa: BLE001
                    log.warning("Model file failed to load; retraining", exc_info=True)
            if model is None:
                model = ExpenseCategoriser(confidence_threshold=0.45, random_state=42)
                model.fit(df.iloc[:_BASE_ROWS])
                settings.model_path.parent.mkdir(parents=True, exist_ok=True)
                model.save(settings.model_path)
            _STATE["df"] = df
            _STATE["model"] = model
            get_control_plane()  # creates control.db and the pre-accounts workspace
            # Synthetic demo rows only ever go into the pre-accounts workspace, never a customer's.
            if settings.demo_data and store.count_expenses(LEGACY_WORKSPACE_ID) == 0:
                store.seed_rows(LEGACY_WORKSPACE_ID, df.to_dict(orient="records"))
        return _STATE


@asynccontextmanager
async def lifespan(_: FastAPI):
    for warning in check_settings(get_settings()):
        log.warning("Settings: %s", warning)
    _get_state()
    yield


_PRODUCTION = os.getenv("EXPENSE_ENV", "").lower() == "production"

app = FastAPI(
    title="AIOps Expense Tracker API",
    description="NGN-first expense auto-categorisation, receipt-text parsing, bank CSV ingestion, MAD anomaly detection, and 3-month spend forecasting.",
    version="1.0.0",
    lifespan=lifespan,
    # The developer pages show every route; a live server keeps them to itself (EXPENSE_ENV=production).
    docs_url=None if _PRODUCTION else "/docs",
    redoc_url=None if _PRODUCTION else "/redoc",
    openapi_url=None if _PRODUCTION else "/openapi.json",
)

from ml.bodylimit import BodySizeLimit  # noqa: E402

# Small JSON everywhere (64 KB); larger limits only where a request carries a statement, a batch or a photo.
app.add_middleware(
    BodySizeLimit,
    max_bytes=64 * 1024,
    limits={"/v1/csv/import": 2_100_000, "/v1/statement/import": statements.MAX_BASE64_CHARS + 8192,
            "/v1/alerts/import": 400_000, "/v1/anomalies": 4_500_000, "/v1/receipt/photo": ocr.MAX_BASE64_CHARS + 4096},
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    request_id = reqctx.new_request_id(request.headers.get("x-request-id"))
    token = reqctx.set_meta(request_id, request.client.host if request.client else None,
                            request.headers.get("user-agent"))
    try:
        response = await call_next(request)
    finally:
        reqctx.reset(token)
    h = response.headers
    # Quote this id when something goes wrong; the server's logs and the activity log carry it too.
    h["X-Request-Id"] = request_id
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "no-referrer")
    if request.url.path.startswith("/legal/"):
        h.setdefault("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'")
    elif request.url.path not in ("/docs", "/redoc"):  # the API pages load their own scripts
        h.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    # Money data must not sit in shared caches or the browser's back/forward cache.
    if request.url.path.startswith("/v1/"):
        h.setdefault("Cache-Control", "no-store")
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().allowed_origins,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-API-Key", "Authorization", "X-Workspace-Id"],
    expose_headers=["X-Request-Id", "Content-Disposition"],
    allow_credentials=False,
)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """422 without echoing inputs: a JSON number like 1e400 parses to inf, which
    the default handler cannot serialise (it returned 500)."""
    errors = [{k: v for k, v in e.items() if k in ("type", "loc", "msg")} for e in exc.errors()]
    return JSONResponse({"detail": errors}, status_code=422)


@app.exception_handler(AccountError)
async def account_error_handler(_: Request, exc: AccountError) -> JSONResponse:
    return JSONResponse({"detail": exc.message}, status_code=exc.status)


app.include_router(account_router)

Category = Literal[tuple(ALL_CATEGORIES)]  # type: ignore[valid-type]


class CategoriseItemRequest(BaseModel):
    merchant: str = Field(default="", max_length=120, description="Merchant or beneficiary name")
    narration: str = Field(..., min_length=1, max_length=500, description="Bank statement narration or expense description")
    channel: str = Field(default="POS", max_length=120, description="Payment channel: POS, NIP, USSD, WEB, BANK_FEE")
    bank: str = Field(default="GTBank", max_length=120, description="Bank or wallet name")


class FeedbackItemRequest(CategoriseItemRequest):
    true_category: Category = Field(..., description="User-corrected category label")


class ReceiptParseRequest(BaseModel):
    raw_text: str = Field(
        ..., min_length=1, max_length=10_000,
        description="Raw receipt text (e.g. pasted or from an external OCR tool)",
    )


class CsvImportRequest(BaseModel):
    csv_text: str = Field("", max_length=1_000_000, description="Raw CSV export from a Nigerian bank or wallet")
    xlsx_base64: str = Field("", max_length=1_400_000,
                             description="An Excel (.xlsx) statement, base64-encoded, instead of csv_text")
    bank_hint: str = Field(default="auto", max_length=60, description="Bank name or 'auto'")
    mapping: dict[str, str] | None = Field(
        default=None, description="Your file's column names for an unfamiliar layout: date, narration, debit, credit, amount, type"
    )
    save: bool = Field(default=False, description="Save the expense rows; rows already saved are skipped")

    @field_validator("mapping")
    @classmethod
    def _mapping_keys(cls, v: dict[str, str] | None) -> dict[str, str] | None:
        if v is None:
            return v
        bad = set(v) - set(MAPPABLE)
        if bad or len(v) > len(MAPPABLE) or any(len(x) > 60 for x in v.values()):
            raise ValueError(f"mapping keys must be among {', '.join(MAPPABLE)}, values up to 60 characters")
        return v


def _check_mapping(v: dict[str, str] | None) -> dict[str, str] | None:
    if v is not None and (set(v) - set(MAPPABLE) or any(len(x) > 60 for x in v.values())):
        raise ValueError(f"mapping keys must be among {', '.join(MAPPABLE)}, values up to 60 characters")
    return v


class StatementImportRequest(BaseModel):
    file_base64: str = Field(..., min_length=4, max_length=statements.MAX_BASE64_CHARS)
    password: str = Field(default="", max_length=120, description="For a locked PDF; used once, never stored")
    bank_hint: str = Field(default="auto", max_length=60)
    mapping: dict[str, str] | None = None
    save: bool = False
    skip_similar: bool = Field(default=False, description="Leave out rows that match the date and amount of a saved one")

    _mapping = field_validator("mapping")(classmethod(lambda cls, v: _check_mapping(v)))


class AlertsImportRequest(BaseModel):
    text: str = Field(..., min_length=5, max_length=100_000)
    default_date: str = Field(default="", max_length=10, description="YYYY-MM-DD for alerts that carry no date")
    bank_hint: str = Field(default="auto", max_length=60, description="Bank name or 'auto'")
    save: bool = False
    skip_similar: bool = True


class ReceiptPhotoRequest(BaseModel):
    image_base64: str = Field(..., min_length=16, max_length=ocr.MAX_BASE64_CHARS)


class AnomalyTxItem(BaseModel):
    tx_id: str = Field(default="TX-1", max_length=60)
    date: str = Field(default="2026-02-15", max_length=20)
    merchant: str = Field(default="", max_length=120)
    narration: str = Field(default="", max_length=500)
    category: Category
    amount_ngn: float = Field(..., gt=0, le=1e10)


class AnomalyDetectRequest(BaseModel):
    transactions: list[AnomalyTxItem] = Field(..., max_length=5000)
    z_threshold: float = Field(default=2.5, ge=1.0, le=10.0)


@app.exception_handler(Exception)
async def unexpected_error(_: Request, exc: Exception) -> JSONResponse:
    """Log the details; tell the caller nothing about the inside of the server."""
    log.exception("Unhandled error", exc_info=exc)
    return JSONResponse({"detail": "Something went wrong on our side. Please try again."}, status_code=500)


@app.get("/health")
def health_check() -> dict[str, Any]:
    state = _get_state()
    # No counts of stored expenses here: this endpoint is public.
    return {
        "status": "ok",
        "service": "aiops-expense-tracker-ml",
        "model_fitted": bool(state["model"].is_fitted),
        "signup_open": get_settings().allow_signup,
    }


@app.post("/v1/categorise", dependencies=[Depends(rate_limit_default)])
def categorise_expense(req: CategoriseItemRequest, who: Principal | None = Depends(maybe_read)) -> dict[str, Any]:
    """Public with the shared model; signed in, it also uses your workspace's rules and corrections."""
    return _predict(who, [req.model_dump()])[0]


def _predict(who: Principal | None, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    shared: ExpenseCategoriser = _get_state()["model"]
    if who is None:
        return shared.predict_many(rows)
    return learning.predict(who.ws, rows, shared)


def _base_rows() -> pd.DataFrame:
    return _get_state()["df"].iloc[:_BASE_ROWS]


_RETRAIN_LOCK = threading.Lock()


def retrain_from_queue() -> dict[str, Any]:
    """Build a NEW model from base rows + the pre-accounts workspace's corrections, then swap it in.

    The shared model learns only from the server owner's own corrections, so one customer can't
    change how every other customer's expenses are sorted. Each workspace's corrections are kept
    for its own model (rebuild plan, stage 4). The live model is never mutated in place; on
    failure it is kept and the pending corrections stay queued.
    """
    if not _RETRAIN_LOCK.acquire(blocking=False):
        return {"status": "busy"}
    try:
        corrections = store.all_corrections(LEGACY_WORKSPACE_ID)
        if not any(not c["applied"] for c in corrections):
            return {"status": "noop", "corrections_used": 0}
        started = time.monotonic()
        state = _get_state()
        corr_df = pd.DataFrame(corrections)[["merchant", "narration", "channel", "bank", "category"]]
        new_model = ExpenseCategoriser(confidence_threshold=0.45, random_state=42)
        try:
            new_model.fit_with_corrections(state["df"].iloc[:_BASE_ROWS], corr_df, correction_weight=5.0)
            new_model.save(get_settings().model_path)
        except Exception:  # noqa: BLE001
            log.exception("Retrain failed; previous model kept")
            return {"status": "failed"}
        with _STATE_LOCK:
            _STATE["model"] = new_model
        store.mark_applied(LEGACY_WORKSPACE_ID, max(c["id"] for c in corrections))
        return {
            "status": "retrained",
            "corrections_used": len(corrections),
            "duration_ms": int((time.monotonic() - started) * 1000),
        }
    finally:
        _RETRAIN_LOCK.release()


@app.post(
    "/v1/categorise/feedback",
    status_code=202,
    dependencies=[Depends(rate_limit_feedback)],
)
def categorise_feedback(
    req: FeedbackItemRequest, background: BackgroundTasks, who: Principal = Depends(can_write)
) -> dict[str, Any]:
    _get_state()
    pending = store.add_correction(who.ws, req.merchant, req.narration, req.channel, req.bank, req.true_category)
    batch = get_settings().feedback_batch_size
    status = "queued"
    if pending >= batch:
        if who.ws == LEGACY_WORKSPACE_ID:
            background.add_task(retrain_from_queue)
        else:
            background.add_task(learning.train_workspace_model, who.ws, _base_rows())
        status = "queued_retrain_scheduled"
    return {"status": status, "pending_count": pending, "batch_size": batch}


@app.post(
    "/v1/categorise/retrain",
    dependencies=[Depends(rate_limit_feedback)],
)
def categorise_retrain(who: Principal = Depends(can_write)) -> Any:
    if who.ws != LEGACY_WORKSPACE_ID or who.role != "owner":
        raise HTTPException(403, "Only the server owner retrains the shared model; your corrections are saved")
    result = retrain_from_queue()
    if result["status"] == "busy":
        return JSONResponse({"detail": "A retrain is already running"}, status_code=409)
    if result["status"] == "failed":
        return JSONResponse({"detail": "Retrain failed; previous model kept"}, status_code=500)
    return result


@app.post("/v1/receipt/parse", dependencies=[Depends(rate_limit_default)])
def parse_receipt_endpoint(req: ReceiptParseRequest, who: Principal | None = Depends(maybe_read)) -> dict[str, Any]:
    parsed = extract_receipt_fields(req.raw_text)
    cat_pred = _predict(who, [{"merchant": parsed["merchant"], "narration": req.raw_text,
                               "channel": parsed["payment_channel"], "bank": ""}])[0]
    parsed["suggested_category"] = cat_pred["category"]
    parsed["category_confidence"] = cat_pred["confidence"]
    return parsed


@app.post(
    "/v1/csv/import",
    dependencies=[Depends(rate_limit_default)],
)
def import_bank_csv_endpoint(req: CsvImportRequest, who: Principal = Depends(can_write)) -> dict[str, Any]:
    try:
        text = req.csv_text
        if req.xlsx_base64:
            content = statements.decode_file(req.xlsx_base64)
            if not content.startswith(b"PK"):
                raise HTTPException(422, "That isn't an Excel .xlsx file")
            text = statements.to_csv_text(content)
        if not text.strip():
            raise HTTPException(422, "Send the statement as csv_text or xlsx_base64")
        rows, skipped = parse_bank_csv_report(text, bank_hint=req.bank_hint, mapping=req.mapping)
    except statements.StatementError as e:
        raise HTTPException(422, str(e)) from None
    except csv.Error as e:  # e.g. a field over the csv module's 131072-char limit
        raise HTTPException(422, f"Unreadable CSV: {e}") from None
    return _import_rows(who, rows, skipped, save=req.save)


@app.post("/v1/statement/import", dependencies=[Depends(rate_limit_feedback)])
def import_statement(req: StatementImportRequest, who: Principal = Depends(can_write)) -> dict[str, Any]:
    """Read a PDF, Excel or CSV statement. The file is read from memory and never stored."""
    try:
        text = statements.to_csv_text(statements.decode_file(req.file_base64), req.password)
        rows, skipped = parse_bank_csv_report(text, bank_hint=req.bank_hint, mapping=req.mapping)
    except statements.PasswordNeeded as e:
        raise HTTPException(423, str(e)) from None
    except statements.StatementError as e:
        raise HTTPException(422, str(e)) from None
    except csv.Error:
        raise HTTPException(422, "That file couldn't be read as a statement.") from None
    return _import_rows(who, rows, skipped, save=req.save, skip_similar=req.skip_similar)


@app.post("/v1/alerts/import", dependencies=[Depends(rate_limit_default)])
def import_alerts(req: AlertsImportRequest, who: Principal = Depends(can_write)) -> dict[str, Any]:
    """Read pasted SMS or email alerts from a bank."""
    if req.default_date and not statements.valid_iso_date(req.default_date):
        raise HTTPException(422, "Pick a real date for the alerts that have none")
    try:
        rows, skipped = statements.parse_alerts(req.text, req.default_date, req.bank_hint)
    except statements.StatementError as e:
        raise HTTPException(422, str(e)) from None
    return _import_rows(who, rows, skipped, save=req.save, skip_similar=req.skip_similar)


def _import_rows(
    who: Principal, rows: list[dict[str, Any]], skipped: list[dict[str, Any]], *, save: bool,
    skip_similar: bool = False,
) -> dict[str, Any]:
    """Sort the rows into categories and, when asked, save them. Shared by every kind of import."""
    if len(rows) > MAX_CSV_ROWS:
        raise HTTPException(422, f"That has {len(rows)} rows; up to {MAX_CSV_ROWS} can be read at once. "
                                 "Download a shorter date range.")
    enriched = [{**r, **pred} for r, pred in zip(rows, _predict(who, rows))]
    prints = fingerprint_rows(enriched)
    similar = store.find_similar(who.ws, enriched, prints)
    for i in similar:
        enriched[i]["similar"] = True
    out: dict[str, Any] = {
        "imported_count": len(enriched),
        "skipped_count": len(skipped),
        "skipped": skipped[:100],
        "corrected_by_balance_count": sum(1 for r in rows if r.get("corrected_by_balance")),
        "similar_count": len(similar),
        "balance_check": statements.check_balance(rows),
        "transactions": enriched,
    }
    if save:
        expenses, income = [], []
        for i, (r, fp) in enumerate(zip(enriched, prints)):
            if skip_similar and i in similar:
                continue
            if r["tx_type"] == "income":
                income.append({**r, "fingerprint": fp})
            else:
                expenses.append({**r, "fingerprint": fp, "category_source": r["source"],
                                 "category_confidence": r["confidence"]})
        control = get_control_plane()
        billing.check_room(control, who.ws, store.count_new_fingerprints(who.ws, [e["fingerprint"] for e in expenses]))
        saved, duplicates = store.insert_imported(who.ws, expenses)
        billing.count_expenses(control, who.ws, saved)
        inc_saved, inc_dupes = store.insert_imported_income(who.ws, income)
        links = store.pair_links(who.ws)
        out.update(saved_count=saved, duplicate_count=duplicates,
                   income_saved_count=inc_saved, income_duplicate_count=inc_dupes,
                   moved_pairs=links["moved"], reversed_pairs=links["reversed"])
    return out


@app.get("/v1/recurring")
def recurring_charges(who: Principal = Depends(can_read)) -> dict[str, Any]:
    """Charges that repeat every month, price rises first."""
    items = recurring.find(who.ws)
    return {"recurring": items, "yearly_total_ngn": round(sum(i["yearly_ngn"] for i in items), 2)}


@app.get("/v1/tax-year")
def tax_year(
    year: int | None = Query(None, ge=2020, le=2100),
    deductions_ngn: float = Query(0, ge=0, le=1e11, description="Pension, NHF and life assurance paid in the year"),
    who: Principal = Depends(can_read),
) -> dict[str, Any]:
    """The year's income, spending, bank charges and rent for the tax return, with an estimate.
    Defaults to last year until April, then this year."""
    today = dt.date.today()
    year = year or (today.year - 1 if today.month <= 3 else today.year)
    return tax.year_summary(who.ws, year, deductions_ngn, today)


@app.post("/v1/links/{row_id}/keep", dependencies=[Depends(rate_limit_default)])
def keep_counting(row_id: str, who: Principal = Depends(can_write)) -> dict[str, Any]:
    """Undo a pairing: the row (and the one it was paired with) count in totals again."""
    if not store.keep_counting(who.ws, row_id):
        raise HTTPException(404, "No paired row with that id")
    return {"detail": "Both sides count in your totals again."}


@app.post("/v1/receipt/photo", dependencies=[Depends(rate_limit_feedback)])
def parse_receipt_photo(req: ReceiptPhotoRequest, who: Principal = Depends(can_write)) -> dict[str, Any]:
    """Read a receipt photo (JPEG or PNG) with OCR, then parse it like pasted text.

    Off unless the server has OCR installed and RECEIPT_OCR=1 (see requirements-ocr.txt)."""
    text = ocr.image_to_text(req.image_base64)
    parsed = extract_receipt_fields(text)
    pred = _predict(who, [{"merchant": parsed["merchant"], "narration": text[:500],
                           "channel": parsed["payment_channel"], "bank": ""}])[0]
    parsed.update(suggested_category=pred["category"], category_confidence=pred["confidence"],
                  ocr_text=text[:2000])
    return parsed


@app.post("/v1/anomalies", dependencies=[Depends(rate_limit_default)])
def detect_anomalies_endpoint(req: AnomalyDetectRequest) -> dict[str, Any]:
    state = _get_state()
    base_df: pd.DataFrame = state["df"]
    from ml.analytics import compute_category_mad_stats

    ref_stats = compute_category_mad_stats(base_df)
    in_df = pd.DataFrame([t.model_dump() for t in req.transactions])
    if in_df.empty:
        return {"flagged_count": 0, "results": []}
    scored_df = detect_spending_anomalies(in_df, z_threshold=req.z_threshold, reference_stats=ref_stats)
    results = scored_df.to_dict(orient="records")
    flagged = [r for r in results if r["anomaly_flag"] == 1]
    return {
        "evaluated_count": len(results),
        "flagged_count": len(flagged),
        "z_threshold": req.z_threshold,
        "results": results,
    }


_STATS_CACHE: "OrderedDict[str, tuple[tuple, dict]]" = OrderedDict()
_STATS_CACHE_MAX = 256
_STATS_LOCK = threading.Lock()


def _category_stats(ws: str) -> dict[str, dict[str, float]]:
    """Per-category spending statistics, recomputed only when the workspace's spending changes.

    Listing expenses used to load every row of the workspace into pandas on each request;
    now one GROUP BY query decides whether the cached numbers still hold."""
    from ml.analytics import compute_category_mad_stats

    key = store.category_fingerprint(ws)
    with _STATS_LOCK:
        hit = _STATS_CACHE.get(ws)
        if hit and hit[0] == key:
            _STATS_CACHE.move_to_end(ws)
            return hit[1]
    stats = compute_category_mad_stats(_store_df(ws))
    with _STATS_LOCK:
        _STATS_CACHE[ws] = (key, stats)
        _STATS_CACHE.move_to_end(ws)
        while len(_STATS_CACHE) > _STATS_CACHE_MAX:
            _STATS_CACHE.popitem(last=False)
    return stats


def _store_df(ws: str) -> pd.DataFrame:
    rows = store.all_expenses(ws)
    if not rows:
        return pd.DataFrame(columns=["date", "month", "category", "amount_ngn"])
    df = pd.DataFrame(rows)
    df["month"] = df["date"].str.slice(0, 7)
    return df


@app.get("/v1/forecast")
def get_spend_forecast(
    horizon_months: int = Query(3, ge=1, le=12), who: Principal = Depends(can_read)
) -> dict[str, Any]:
    _get_state()
    df = _store_df(who.ws)
    if df["month"].nunique() < 3:
        raise HTTPException(422, "Need at least 3 months of history to forecast")
    # A month still in progress would look like a drop in spending, so it is forecast, not learned from.
    this_month = dt.date.today().strftime("%Y-%m")
    finished = df[df["month"] < this_month]
    if finished["month"].nunique() < 3:
        raise HTTPException(422, "Need at least 3 finished months of history to forecast")
    out = forecast_category_spend(finished, horizon_months=horizon_months)
    totals = df.groupby("month")["amount_ngn"].sum()
    # What was really spent, one-off spikes included, so the chart matches the monthly summary.
    out["actual_monthly_total_ngn"] = {m: round(float(v), 2) for m, v in totals.items() if m < this_month}
    out["this_month_so_far_ngn"] = round(float(totals.get(this_month, 0.0)), 2)
    out["this_month"] = this_month
    return out


@app.get("/v1/categories")
def list_categories() -> dict[str, Any]:
    return {"categories": list(ALL_CATEGORIES)}


MONTH_RE = r"^\d{4}-(0[1-9]|1[0-2])$"


@app.get("/v1/expenses")
def list_expenses(
    month: str | None = Query(None, pattern=MONTH_RE),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    tag: str | None = Query(None, max_length=40),
    who: Principal = Depends(can_read),
) -> dict[str, Any]:
    from ml.analytics import compute_category_mad_stats

    _get_state()
    items, total = store.list_expenses(who.ws, month, limit, offset, tag=tag)
    if items:
        stats = _category_stats(who.ws)
        scored = detect_spending_anomalies(pd.DataFrame(items), z_threshold=2.5, reference_stats=stats)
        for it, (_, sc) in zip(items, scored.iterrows()):
            it["anomaly"] = {
                "flag": bool(sc["anomaly_flag"]),
                "z_mad": float(sc["z_mad"]),
                "reason": str(sc["anomaly_reason"]),
            }
    return {"items": items, "total": total}


class ExpenseCreate(BaseModel):
    date: dt.date
    merchant: str = Field(default="", max_length=120)
    narration: str = Field(..., min_length=1, max_length=500)
    amount_ngn: float = Field(..., gt=0, le=1e10)
    channel: str = Field(default="POS", max_length=20)
    bank: str = Field(default="", max_length=60)
    category: Category | None = None
    tag: str = Field(default="", max_length=40, description="Optional project or tag, e.g. 'Lekki office'")

    @field_validator("tag")
    @classmethod
    def _tag(cls, v: str) -> str:
        return " ".join(v.split())

    @field_validator("date")
    @classmethod
    def _not_future(cls, v: dt.date) -> dt.date:
        if v > dt.date.today() + dt.timedelta(days=1):
            raise ValueError("date cannot be in the future")
        if v < EARLIEST_DATE:
            raise ValueError(f"date cannot be before {EARLIEST_DATE.isoformat()}")
        return v

    @field_validator("amount_ngn")
    @classmethod
    def _two_dp(cls, v: float) -> float:
        if Decimal(str(v)).as_tuple().exponent < -2:  # type: ignore[operator]
            raise ValueError("amount_ngn allows at most 2 decimal places")
        return v


@app.post(
    "/v1/expenses",
    status_code=201,
    dependencies=[Depends(rate_limit_default)],
)
def create_expense(req: ExpenseCreate, who: Principal = Depends(can_write)) -> dict[str, Any]:
    from ml.analytics import compute_category_mad_stats

    if req.category:
        category, source, conf = req.category, "user", None
    else:
        pred = _predict(who, [{"merchant": req.merchant, "narration": req.narration, "channel": req.channel,
                               "bank": req.bank or "GTBank"}])[0]
        category, source, conf = pred["category"], pred["source"], pred["confidence"]
    billing.check_room(get_control_plane(), who.ws, 1)
    row = store.insert_expense(
        who.ws, date=req.date.isoformat(), merchant=req.merchant, narration=req.narration, channel=req.channel,
        bank=req.bank, amount_ngn=req.amount_ngn, category=category, category_source=source,
        category_confidence=conf, tag=req.tag,
    )
    billing.count_expenses(get_control_plane(), who.ws, 1)
    row["budget_alert"] = money.check_budget(who.ws, category, req.date.isoformat()[:7])
    scored = detect_spending_anomalies(
        pd.DataFrame([row]), z_threshold=2.5, reference_stats=_category_stats(who.ws)
    ).iloc[0]
    row["anomaly"] = {
        "flag": bool(scored["anomaly_flag"]),
        "z_mad": float(scored["z_mad"]),
        "reason": str(scored["anomaly_reason"]),
    }
    return row


@app.get("/v1/summary")
def get_summary(
    month: str | None = Query(None, pattern=MONTH_RE), who: Principal = Depends(can_read)
) -> dict[str, Any]:
    _get_state()
    months = sorted(set(store.available_months(who.ws)) | set(store.income_months(who.ws)), reverse=True)
    month = month or (months[0] if months else None)
    if month is None:
        return {"month": None, "demo_data": False, "available_months": [], "income_ngn": 0, "net_ngn": 0, "total_ngn": 0, "count": 0, "by_category": [],
                "previous_month": None, "previous_total_ngn": None, "change_pct": None}
    total_k, count, cats = store.month_totals(who.ws, month)
    prev_dt = (dt.date.fromisoformat(month + "-01") - dt.timedelta(days=1))
    prev = prev_dt.strftime("%Y-%m")
    prev_k, prev_n, _ = store.month_totals(who.ws, prev)
    has_prev = prev_n > 0
    return {
        "month": month,
        "demo_data": store.has_seed_rows(who.ws),
        "income_ngn": store.month_income_kobo(who.ws, month) / 100,
        "net_ngn": (store.month_income_kobo(who.ws, month) - total_k) / 100,
        "available_months": months,
        "total_ngn": total_k / 100,
        "count": count,
        "by_category": cats,
        "previous_month": prev if has_prev else None,
        "previous_total_ngn": prev_k / 100 if has_prev else None,
        "change_pct": round((total_k - prev_k) / prev_k * 100, 2) if prev_k else None,
        # Left out of the totals above: money moved between your own accounts and reversed debits.
        "left_out": store.linked_totals(who.ws, month),
        "bank_charges": store.bank_charges(who.ws, month),
    }


# ---- learning: category changes, rules, the workspace's own model --------------------------


class CategoryChange(BaseModel):
    category: Category


class RuleCreate(BaseModel):
    pattern: str = Field(..., min_length=2, max_length=60, description="Text the merchant or narration contains")
    category: Category

    @field_validator("pattern")
    @classmethod
    def _clean(cls, v: str) -> str:
        cleaned = " ".join(v.upper().split())
        if len(cleaned) < 2:
            raise ValueError("pattern needs at least 2 characters")
        return cleaned


@app.patch("/v1/expenses/{exp_id}", dependencies=[Depends(rate_limit_default)])
def change_category(
    exp_id: str, req: CategoryChange, background: BackgroundTasks, who: Principal = Depends(can_write)
) -> dict[str, Any]:
    """Change an expense's category. The change is remembered for this merchant in this workspace."""
    if len(exp_id) > 60:
        raise HTTPException(404, "Expense not found")
    before = store.get_expense(who.ws, exp_id)
    if before is None:
        raise HTTPException(404, "Expense not found")
    row = store.set_category(who.ws, exp_id, req.category)
    pending = store.add_correction(who.ws, before["merchant"], before["narration"], before["channel"],
                                   before["bank"], req.category)
    if who.ws != LEGACY_WORKSPACE_ID and pending >= get_settings().feedback_batch_size:
        background.add_task(learning.train_workspace_model, who.ws, _base_rows())
    return row


@app.get("/v1/rules")
def list_rules(who: Principal = Depends(can_read)) -> dict[str, Any]:
    return {"rules": store.list_rules(who.ws), "limit": store.MAX_RULES}


@app.post("/v1/rules", status_code=201, dependencies=[Depends(rate_limit_default)])
def add_rule(req: RuleCreate, who: Principal = Depends(can_write)) -> dict[str, Any]:
    rule = store.add_rule(who.ws, req.pattern, req.category)
    if rule is None:
        raise HTTPException(409, f"A workspace can have up to {store.MAX_RULES} rules")
    return rule


@app.delete("/v1/rules/{rule_id}", status_code=204)
def delete_rule(rule_id: int, who: Principal = Depends(can_write)) -> None:
    if not store.delete_rule(who.ws, rule_id):
        raise HTTPException(404, "Rule not found")


@app.get("/v1/learning")
def learning_status(who: Principal = Depends(can_read)) -> dict[str, Any]:
    """What this workspace has taught the categoriser, and how much it helps on unseen corrections."""
    corrections = store.all_corrections(who.ws)
    return {
        "corrections": len(corrections),
        "rules": len(store.list_rules(who.ws)),
        "own_model": learning._model_path(who.ws).exists() if who.ws != LEGACY_WORKSPACE_ID else False,
        "own_model_after": learning.MIN_CORRECTIONS_FOR_MODEL,
        "accuracy": learning.accuracy(who.ws, _base_rows(), _get_state()["model"]),
    }


@app.post("/v1/learning/retrain", dependencies=[Depends(rate_limit_feedback)])
def learning_retrain(who: Principal = Depends(can_own)) -> Any:
    """Build this workspace's own model now (owners only)."""
    if who.ws == LEGACY_WORKSPACE_ID:
        return categorise_retrain(who)
    result = learning.train_workspace_model(who.ws, _base_rows())
    codes = {"busy": 409, "failed": 500, "not_enough": 422}
    if result["status"] in codes:
        return JSONResponse(result, status_code=codes[result["status"]])
    return result


# ---- money: income, budgets, monthly summary, export ----------------------------------------


class IncomeCreate(BaseModel):
    date: dt.date
    source: str = Field(default="", max_length=120, description="Who paid you")
    narration: str = Field(..., min_length=1, max_length=500)
    amount_ngn: float = Field(..., gt=0, le=1e10)
    bank: str = Field(default="", max_length=60)
    tag: str = Field(default="", max_length=40)

    _date_ok = field_validator("date")(ExpenseCreate._not_future.__func__)  # type: ignore[attr-defined]
    _amount_ok = field_validator("amount_ngn")(ExpenseCreate._two_dp.__func__)  # type: ignore[attr-defined]


class BudgetSet(BaseModel):
    monthly_ngn: float = Field(..., gt=0, le=1e10)


def _this_month() -> str:
    return dt.date.today().strftime("%Y-%m")


@app.delete("/v1/expenses/{exp_id}", status_code=204, dependencies=[Depends(rate_limit_default)])
def delete_expense(exp_id: str, who: Principal = Depends(can_write)) -> None:
    if len(exp_id) > 60 or not store.delete_expense(who.ws, exp_id):
        raise HTTPException(404, "Expense not found")


@app.post("/v1/income", status_code=201, dependencies=[Depends(rate_limit_default)])
def add_income(req: IncomeCreate, who: Principal = Depends(can_write)) -> dict[str, Any]:
    return store.insert_income(who.ws, date=req.date.isoformat(), source=req.source, narration=req.narration,
                               bank=req.bank, amount_ngn=req.amount_ngn, tag=" ".join(req.tag.split()))


@app.get("/v1/income")
def list_income(
    month: str | None = Query(None, pattern=MONTH_RE),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    who: Principal = Depends(can_read),
) -> dict[str, Any]:
    items, total = store.list_income(who.ws, month, limit, offset)
    return {"items": items, "total": total}


@app.delete("/v1/income/{inc_id}", status_code=204, dependencies=[Depends(rate_limit_default)])
def delete_income(inc_id: str, who: Principal = Depends(can_write)) -> None:
    if len(inc_id) > 60 or not store.delete_income(who.ws, inc_id):
        raise HTTPException(404, "Income not found")


@app.get("/v1/budgets")
def get_budgets(month: str | None = Query(None, pattern=MONTH_RE), who: Principal = Depends(can_read)) -> dict[str, Any]:
    month = month or _this_month()
    return {"month": month, "budgets": money.budget_status(who.ws, month)}


@app.put("/v1/budgets/{category}", dependencies=[Depends(rate_limit_default)])
def set_budget(category: str, req: BudgetSet, who: Principal = Depends(can_write)) -> dict[str, Any]:
    if category not in ALL_CATEGORIES:
        raise HTTPException(404, "No such category")
    store.set_budget(who.ws, category, req.monthly_ngn)
    return {"category": category, "monthly_ngn": req.monthly_ngn}


@app.delete("/v1/budgets/{category}", status_code=204)
def delete_budget(category: str, who: Principal = Depends(can_write)) -> None:
    if not store.delete_budget(who.ws, category):
        raise HTTPException(404, "No budget for that category")


@app.get("/v1/summary/monthly")
def monthly_summary(month: str | None = Query(None, pattern=MONTH_RE), who: Principal = Depends(can_read)) -> dict[str, Any]:
    """The month in one place: spent, income, left over, top categories, budgets, tags, and the email text."""
    month = month or money.previous_month()
    s = money.monthly_summary(who.ws, month)
    s["email_text"] = money.summary_text(who.workspace.name, s)
    return s


@app.get("/v1/export", dependencies=[Depends(rate_limit_default)])
def export_expenses(
    format: Literal["csv", "xlsx"] = Query("csv"),
    month: str | None = Query(None, pattern=MONTH_RE),
    who: Principal = Depends(can_read),
) -> Response:
    """Download expenses as CSV or Excel. Text is written so no cell can run as a formula."""
    columns = ["date", "merchant", "narration", "category", "amount_ngn", "channel", "bank", "tag", "category_source"]
    rows = store.expenses_for_export(who.ws, month)
    name = f"expenses-{month or 'all'}"
    if format == "xlsx":
        return Response(
            xlsx.workbook(rows, columns),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'},
        )
    return Response(rows_to_csv(rows, columns), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
