"""Run all synthetic test invoices through Invoice Checker.

Usage:
  Live Gemini API (requires GEMINI_API_KEY):
    python3 tests/run_tests.py

  Offline / mocked Gemini extraction (tests check() + SQLite + HTTP endpoints):
    python3 tests/run_tests.py --mock
"""

import argparse
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.db import init_db  # noqa: E402
from app.main import app  # noqa: E402

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

FIXTURE_CASES = [
    ("01_clean_invoice.pdf", "application/pdf", "safe", True),
    ("02_messy_scan.png", "image/png", "look", False),
    ("03_phone_photo_skew.jpg", "image/jpeg", "safe_or_look", False),
    ("04_wrong_total.png", "image/png", "stop", False),
    ("05_duplicate_invoice.pdf", "application/pdf", "stop", False),
    ("06_ambiguous_date.png", "image/png", "stop", False),
    ("07_credit_note.webp", "image/webp", "look", False),
]

MOCK_EXTRACTIONS = {
    "01_clean_invoice.pdf": {
        "vendor": "Acme Roadworks Ltd",
        "invoice_number": "INV-2026-001",
        "invoice_date": "2026-11-15",
        "due_date": "2026-12-15",
        "currency": "GBP",
        "line_items": [
            {"description": "Asphalt patching (sq m)", "qty": 10, "unit_price": 65.0, "amount": 650.0},
            {"description": "Traffic cone hire (days)", "qty": 7, "unit_price": 50.0, "amount": 350.0},
        ],
        "subtotal": 1000.0,
        "tax": 200.0,
        "total": 1200.0,
        "confidence": {k: 0.99 for k in ["vendor", "invoice_number", "invoice_date", "due_date", "currency", "line_items", "subtotal", "tax", "total"]},
        "notes": None,
    },
    "02_messy_scan.png": {
        "vendor": "Greenpark Grounds Maintenance",
        "invoice_number": "GPM-8841",
        "invoice_date": "2026-11-10",
        "due_date": "2026-12-10",
        "currency": "GBP",
        "line_items": [
            {"description": "Park hedge trimming", "qty": 4, "unit_price": 120.0, "amount": 480.0},
            {"description": "Green waste disposal", "qty": 1, "unit_price": 95.0, "amount": 95.0},
        ],
        "subtotal": 575.0,
        "tax": 115.0,
        "total": 690.0,
        "confidence": {"vendor": 0.91, "invoice_number": 0.88, "invoice_date": 0.92, "due_date": 0.90, "currency": 0.95, "line_items": 0.82, "subtotal": 0.86, "tax": 0.86, "total": 0.78},
        "notes": "Scan has noise, smudge, and handwritten pen mark near totals.",
    },
    "03_phone_photo_skew.jpg": {
        "vendor": "Thames Office Supplies",
        "invoice_number": "TOS-4410",
        "invoice_date": "2026-11-20",
        "due_date": "2026-12-20",
        "currency": "GBP",
        "line_items": [
            {"description": "A4 Printer Paper (boxes)", "qty": 12, "unit_price": 22.5, "amount": 270.0},
            {"description": "Black Toner Cartridges", "qty": 2, "unit_price": 85.0, "amount": 170.0},
        ],
        "subtotal": 440.0,
        "tax": 88.0,
        "total": 528.0,
        "confidence": {k: 0.92 for k in ["vendor", "invoice_number", "invoice_date", "due_date", "currency", "line_items", "subtotal", "tax", "total"]},
        "notes": "Image is tilted/skewed.",
    },
    "04_wrong_total.png": {
        "vendor": "Metro IT Services",
        "invoice_number": "MIT-2026-19",
        "invoice_date": "2026-11-22",
        "due_date": "2026-12-22",
        "currency": "GBP",
        "line_items": [
            {"description": "Network switch setup", "qty": 3, "unit_price": 150.0, "amount": 450.0},
        ],
        "subtotal": 450.0,
        "tax": 90.0,
        "total": 590.0,
        "confidence": {k: 0.99 for k in ["vendor", "invoice_number", "invoice_date", "due_date", "currency", "line_items", "subtotal", "tax", "total"]},
        "notes": None,
    },
    "05_duplicate_invoice.pdf": {
        "vendor": "Acme Roadworks Ltd",
        "invoice_number": "INV-2026-001",
        "invoice_date": "2026-11-15",
        "due_date": "2026-12-15",
        "currency": "GBP",
        "line_items": [
            {"description": "Asphalt patching (sq m)", "qty": 10, "unit_price": 65.0, "amount": 650.0},
            {"description": "Traffic cone hire (days)", "qty": 7, "unit_price": 50.0, "amount": 350.0},
        ],
        "subtotal": 1000.0,
        "tax": 200.0,
        "total": 1200.0,
        "confidence": {k: 0.99 for k in ["vendor", "invoice_number", "invoice_date", "due_date", "currency", "line_items", "subtotal", "tax", "total"]},
        "notes": None,
    },
    "06_ambiguous_date.png": {
        "vendor": "Oakwood Cleaning Co",
        "invoice_number": "OCC-902",
        "invoice_date": None,
        "due_date": None,
        "currency": "GBP",
        "line_items": [
            {"description": "Town Hall Deep Clean", "qty": 1, "unit_price": 320.0, "amount": 320.0},
        ],
        "subtotal": 320.0,
        "tax": 64.0,
        "total": 384.0,
        "confidence": {k: 0.99 for k in ["vendor", "invoice_number", "invoice_date", "due_date", "currency", "line_items", "subtotal", "tax", "total"]},
        "notes": "Invoice date '03/04/2026' and due date '04/05/2026' are ambiguous (DD/MM vs MM/DD).",
    },
    "07_credit_note.webp": {
        "vendor": "Acme Roadworks Ltd",
        "invoice_number": "CN-2026-004",
        "invoice_date": "2026-11-25",
        "due_date": None,
        "currency": "GBP",
        "line_items": [
            {"description": "Returned unused traffic cones", "qty": -5, "unit_price": 50.0, "amount": -250.0},
        ],
        "subtotal": -250.0,
        "tax": -50.0,
        "total": -300.0,
        "confidence": {k: 0.98 for k in ["vendor", "invoice_number", "invoice_date", "due_date", "currency", "line_items", "subtotal", "tax", "total"]},
        "notes": "Document is a CREDIT NOTE with negative amounts.",
    },
}


def run_suite(use_mock: bool) -> int:
    if not use_mock and not os.environ.get("GEMINI_API_KEY"):
        print("ERROR: GEMINI_API_KEY is not set. Set it or run with --mock.")
        return 2

    with tempfile.TemporaryDirectory() as tmp:
        db_path = str(Path(tmp) / "run_tests.db")
        os.environ["DB_PATH"] = db_path
        init_db(db_path)

        failures = 0
        with TestClient(app) as client:
            for filename, mime, expected_verdict, should_approve in FIXTURE_CASES:
                file_path = FIXTURES_DIR / filename
                if not file_path.exists():
                    print(f"[FAIL] {filename}: fixture missing")
                    failures += 1
                    continue

                if use_mock:
                    patcher = patch(
                        "app.main.extract_invoice",
                        new=AsyncMock(return_value=MOCK_EXTRACTIONS[filename]),
                    )
                    patcher.start()
                else:
                    patcher = None

                try:
                    with open(file_path, "rb") as f:
                        resp = client.post("/api/check", files={"file": (filename, f, mime)})
                finally:
                    if patcher:
                        patcher.stop()

                if resp.status_code != 200:
                    print(f"[FAIL] {filename}: HTTP {resp.status_code} -> {resp.text}")
                    failures += 1
                    continue

                data = resp.json()
                verdict = data["verdict"]
                ok = (
                    verdict in ("safe", "look")
                    if expected_verdict == "safe_or_look"
                    else verdict == expected_verdict
                )
                status = "PASS" if ok else "FAIL"
                if not ok:
                    failures += 1

                flag_summary = "; ".join(f"[{fl['severity'].upper()}] {fl['code']}" for fl in data["flags"]) or "none"
                print(f"[{status}] {filename} -> verdict={verdict} (expected {expected_verdict}) | flags: {flag_summary}")

                if should_approve and verdict != "stop":
                    app_resp = client.post(
                        "/api/approve",
                        json={"invoice": data["extracted"], "filename": filename},
                    )
                    print(f"       approved -> HTTP {app_resp.status_code}")

        print(f"\nCompleted {len(FIXTURE_CASES)} fixtures with {failures} failure(s).")
        return 1 if failures else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true", help="Use mocked Gemini responses instead of live API")
    args = parser.parse_args()
    raise SystemExit(run_suite(use_mock=args.mock))
