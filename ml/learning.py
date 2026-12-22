"""Categories that learn from each workspace: its own rules, its own corrections, its own model.

For each transaction the first of these that applies decides the category:

1. A rule the workspace wrote ("narration contains BOLT -> Transport & Fuel"), longest pattern first.
2. A merchant the workspace has corrected before: the latest correction for that merchant wins.
3. The workspace's own model, once it has enough corrections (built on top of the shared
   training rows, corrections weighted 5x).
4. The shared model everyone starts with.

Nothing a workspace teaches reaches any other workspace.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from ml import store
from ml.categoriser import ExpenseCategoriser
from ml.config import get_settings

log = logging.getLogger("ml.learning")

MIN_CORRECTIONS_FOR_MODEL = 20
MIN_CORRECTIONS_FOR_ACCURACY = 10
CORRECTION_WEIGHT = 5.0
_MODEL_CACHE_SIZE = 32
_WS_ID = re.compile(r"^ws_[0-9a-f]{16}$")

_models: OrderedDict[str, ExpenseCategoriser] = OrderedDict()
_lock = threading.Lock()
_training: set[str] = set()
_accuracy_cache: dict[tuple[str, int], dict[str, Any]] = {}


def reset() -> None:
    with _lock:
        _models.clear()
        _training.clear()
        _accuracy_cache.clear()


def merchant_key(merchant: str, narration: str) -> str:
    """Upper case, digits and punctuation removed: 'POS SPAR LEKKI 0042' and 'pos spar lekki' match."""
    text = merchant.strip() or narration
    text = re.sub(r"[^A-Za-z ]+", " ", text.upper())
    return " ".join(text.split())[:80]


def _model_path(ws: str) -> Path:
    if not _WS_ID.match(ws):
        raise ValueError("bad workspace id")
    return get_settings().model_path.parent / "workspaces" / f"{ws}.joblib"


def delete_workspace_model(ws: str) -> None:
    with _lock:
        _models.pop(ws, None)
    try:
        _model_path(ws).unlink(missing_ok=True)
    except ValueError:
        pass


def _load_model(ws: str) -> ExpenseCategoriser | None:
    with _lock:
        if ws in _models:
            _models.move_to_end(ws)
            return _models[ws]
    path = _model_path(ws)
    if not path.exists():
        return None
    try:
        model = ExpenseCategoriser.load(path)  # written only by this server, never uploaded
    except Exception:  # noqa: BLE001
        log.warning("Workspace model failed to load; using the shared model", exc_info=True)
        return None
    with _lock:
        _models[ws] = model
        while len(_models) > _MODEL_CACHE_SIZE:
            _models.popitem(last=False)
    return model


def _corrections_df(corrections: list[dict[str, Any]]) -> pd.DataFrame:
    return pd.DataFrame(corrections)[["merchant", "narration", "channel", "bank", "category"]].fillna("")


def train_workspace_model(ws: str, base_rows: pd.DataFrame) -> dict[str, Any]:
    """Build the workspace's own model from the shared rows plus its corrections, then swap it in."""
    with _lock:
        if ws in _training:
            return {"status": "busy"}
        _training.add(ws)
    try:
        corrections = store.all_corrections(ws)
        if len(corrections) < MIN_CORRECTIONS_FOR_MODEL:
            return {"status": "not_enough", "corrections": len(corrections), "needed": MIN_CORRECTIONS_FOR_MODEL}
        started = time.monotonic()
        model = ExpenseCategoriser(confidence_threshold=0.45, random_state=42)
        model.fit_with_corrections(base_rows, _corrections_df(corrections), correction_weight=CORRECTION_WEIGHT)
        path = _model_path(ws)
        tmp = path.with_suffix(".tmp")
        model.save(tmp)
        tmp.replace(path)
        with _lock:
            _models[ws] = model
            _models.move_to_end(ws)
        store.mark_applied(ws, max(c["id"] for c in corrections))
        return {"status": "trained", "corrections_used": len(corrections),
                "duration_ms": int((time.monotonic() - started) * 1000)}
    except Exception:  # noqa: BLE001
        log.exception("Workspace model training failed; previous model kept")
        return {"status": "failed"}
    finally:
        with _lock:
            _training.discard(ws)


def _rule_for(text: str, rules: list[dict[str, Any]]) -> dict[str, Any] | None:
    up = text.upper()
    for r in rules:
        if r["pattern"] in up:
            return r
    return None


def predict(ws: str, rows: list[dict[str, Any]], shared: ExpenseCategoriser) -> list[dict[str, Any]]:
    """Category for each row, using this workspace's rules, memory and model before the shared one."""
    if not rows:
        return []
    rules = sorted(store.list_rules(ws), key=lambda r: -len(r["pattern"]))
    memory: dict[str, str] = {}
    for c in store.all_corrections(ws):  # oldest first, so the latest correction wins
        memory[merchant_key(c["merchant"] or "", c["narration"] or "")] = c["category"]
    model = _load_model(ws) or shared
    model_source = "workspace_model" if model is not shared else None
    out: list[dict[str, Any] | None] = [None] * len(rows)
    rest: list[int] = []
    for i, r in enumerate(rows):
        text = f"{r.get('merchant', '')} {r.get('narration', '')}"
        rule = _rule_for(text, rules)
        if rule:
            out[i] = {"category": rule["category"], "confidence": 1.0, "source": "your_rule",
                      "reason": f"Your rule: contains '{rule['pattern']}'"}
            continue
        key = merchant_key(str(r.get("merchant", "")), str(r.get("narration", "")))
        if key and key in memory:
            out[i] = {"category": memory[key], "confidence": 1.0, "source": "your_correction",
                      "reason": "You sorted this merchant before"}
            continue
        rest.append(i)
    if rest:
        preds = model.predict_many([rows[i] for i in rest])
        for i, p in zip(rest, preds):
            if model_source and p["source"] == "ml_tfidf_logreg":
                p = {**p, "source": model_source, "reason": p["reason"] + " (your workspace's model)"}
            out[i] = p
    return out  # type: ignore[return-value]


def accuracy(ws: str, base_rows: pd.DataFrame, shared: ExpenseCategoriser) -> dict[str, Any]:
    """How the workspace's own learning does on its newest corrections, which it has not seen.

    Holds out the latest 20% of corrections (at least 3), trains on the rest, and compares with the
    shared model on the same held-out rows. Cached until the next correction."""
    corrections = store.all_corrections(ws)
    n = len(corrections)
    if n < MIN_CORRECTIONS_FOR_ACCURACY:
        return {"available": False, "corrections": n, "needed": MIN_CORRECTIONS_FOR_ACCURACY}
    key = (ws, n)
    if key in _accuracy_cache:
        return _accuracy_cache[key]
    k = max(3, n // 5)
    train, test = corrections[:-k], corrections[-k:]
    personal = ExpenseCategoriser(confidence_threshold=0.45, random_state=42)
    personal.fit_with_corrections(base_rows, _corrections_df(train), correction_weight=CORRECTION_WEIGHT)
    memory = {merchant_key(c["merchant"] or "", c["narration"] or ""): c["category"] for c in train}
    truth = [c["category"] for c in test]

    def score(fn: Callable[[dict[str, Any]], str]) -> float:
        return round(sum(fn(c) == t for c, t in zip(test, truth)) / len(test), 4)

    def personal_pick(c: dict[str, Any]) -> str:
        hit = memory.get(merchant_key(c["merchant"] or "", c["narration"] or ""))
        return hit or personal.predict_one(c["merchant"] or "", c["narration"], c["channel"] or "", c["bank"] or "")["category"]

    result = {
        "available": True,
        "corrections": n,
        "held_out": k,
        "with_your_learning": score(personal_pick),
        "shared_model_only": score(
            lambda c: shared.predict_one(c["merchant"] or "", c["narration"], c["channel"] or "", c["bank"] or "")["category"]
        ),
        "note": "Scored on your newest corrections, which the learning had not seen.",
    }
    _accuracy_cache[key] = result
    return result
