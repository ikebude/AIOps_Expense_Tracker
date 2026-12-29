"""Browser test of the web app against a real API (runs in CI; skipped without E2E_BASE_URL).

CI starts the API on :8000 and the built web app on :4173, then runs:
    E2E_BASE_URL=http://127.0.0.1:4173 pytest e2e -q
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest

BASE = os.environ.get("E2E_BASE_URL")
pw = pytest.importorskip("playwright.sync_api") if BASE else None
pytestmark = pytest.mark.skipif(not BASE, reason="E2E_BASE_URL not set")

STATEMENT = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "banks" / "gtbank.csv"


@pytest.fixture(params=[(390, 844), (1280, 800)], ids=["phone", "laptop"])
def page(request):
    with pw.sync_playwright() as p:
        browser = p.chromium.launch()
        w, h = request.param
        pg = browser.new_page(viewport={"width": w, "height": h})
        yield pg
        browser.close()


def no_sideways_scroll(page) -> bool:
    return page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def test_sign_up_import_budget_and_settings(page):
    email = f"e2e-{uuid.uuid4().hex[:8]}@example.com"
    page.goto(BASE)
    page.get_by_role("button", name="Create an account").click()
    page.get_by_label("Email").fill(email)
    page.get_by_label("Password").fill("correct horse battery")
    page.get_by_role("button", name="Create your account").click()
    page.get_by_text("No expenses yet").wait_for()
    assert no_sideways_scroll(page)

    # Add an expense.
    page.get_by_label("Narration").fill("POS SPAR LEKKI")
    page.get_by_label("Amount (₦)").fill("2500")
    page.get_by_role("button", name="Add expense").click()
    page.get_by_text("Expense added").wait_for()

    # Import a statement and save it twice: the second save adds nothing.
    page.get_by_role("link", name="Import").click()
    page.get_by_label("Statement file (CSV or Excel)").set_input_files(str(STATEMENT))
    page.get_by_role("button", name="Preview").click()
    page.get_by_text("Found 3 rows from GTBank").wait_for()
    page.get_by_role("button", name="Save 3 rows").click()
    page.get_by_text("Saved 2 expenses and 1 income rows").wait_for()
    page.get_by_role("button", name="Save 3 rows").click()
    page.get_by_text("were already saved").wait_for()
    assert no_sideways_scroll(page)

    # Budget.
    page.get_by_role("link", name="Budgets").click()
    page.get_by_label("Category").select_option("Feeding & Groceries")
    page.get_by_label("Monthly amount (₦)").fill("100000")
    page.get_by_role("button", name="Save budget").click()
    page.get_by_text("of ₦100,000.00").wait_for()

    # Rule.
    page.get_by_role("link", name="Rules").click()
    page.get_by_label("Contains").fill("bolt")
    page.get_by_label("Category").select_option("Transport & Fuel")
    page.get_by_role("button", name="Save rule").click()
    page.get_by_text("BOLT", exact=True).wait_for()

    # Settings and sign out.
    page.get_by_role("link", name="Settings").click()
    page.get_by_role("heading", name="Your account", exact=True).wait_for()
    assert no_sideways_scroll(page)
    page.get_by_role("heading", name="Delete your account").wait_for()
    page.get_by_role("button", name="Sign out").click()
    page.get_by_role("heading", name="Sign in").wait_for()
