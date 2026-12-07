"""Unit and integration tests for Invoice Checker (no live API key required)."""

import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.checker import check
from app.db import init_db
from app.main import app


def _base_invoice() -> dict:
    return {
        "vendor": "Acme Roadworks Ltd",
        "invoice_number": "INV-2026-001",
        "invoice_date": "2026-11-15",
        "due_date": "2026-12-15",
        "currency": "GBP",
        "line_items": [
            {"description": "Asphalt patching", "qty": 10, "unit_price": 65.0, "amount": 650.0},
            {"description": "Traffic cone hire", "qty": 7, "unit_price": 50.0, "amount": 350.0},
        ],
        "subtotal": 1000.0,
        "tax": 200.0,
        "total": 1200.0,
        "confidence": {
            "vendor": 0.99,
            "invoice_number": 0.99,
            "invoice_date": 0.99,
            "due_date": 0.99,
            "currency": 0.99,
            "line_items": 0.98,
            "subtotal": 0.99,
            "tax": 0.99,
            "total": 0.99,
        },
        "notes": None,
    }


class TestInvoiceChecker(unittest.TestCase):
    def test_clean_invoice_is_safe(self):
        res = check(_base_invoice(), today=date(2026, 12, 7))
        self.assertEqual(res["verdict"], "safe")
        self.assertEqual(res["flags"], [])

    def test_missing_required_fields_stop(self):
        inv = _base_invoice()
        inv["vendor"] = None
        inv["invoice_date"] = None
        res = check(inv, today=date(2026, 12, 7))
        self.assertEqual(res["verdict"], "stop")
        codes = {f["code"] for f in res["flags"]}
        self.assertIn("missing_vendor", codes)
        self.assertIn("missing_invoice_date", codes)

    def test_low_confidence_is_look(self):
        inv = _base_invoice()
        inv["confidence"]["vendor"] = 0.72
        res = check(inv, today=date(2026, 12, 7))
        self.assertEqual(res["verdict"], "look")
        self.assertEqual(res["flags"][0]["code"], "low_confidence_vendor")

    def test_subtotal_and_total_mismatch_stop(self):
        inv = _base_invoice()
        inv["total"] = 1250.0
        res = check(inv, today=date(2026, 12, 7))
        self.assertEqual(res["verdict"], "stop")
        self.assertTrue(any(f["code"] == "total_mismatch" for f in res["flags"]))

    def test_tolerance_2p_allowed(self):
        inv = _base_invoice()
        inv["total"] = 1200.02
        res = check(inv, today=date(2026, 12, 7))
        self.assertEqual(res["verdict"], "safe")

    def test_line_item_math_is_look(self):
        inv = _base_invoice()
        inv["line_items"][0]["qty"] = 9  # 9 * 65 = 585 != 650
        res = check(inv, today=date(2026, 12, 7))
        self.assertEqual(res["verdict"], "look")
        self.assertTrue(any(f["code"] == "line_item_math" for f in res["flags"]))

    def test_date_rules(self):
        today = date(2026, 12, 7)

        # Future date -> stop
        inv = _base_invoice()
        inv["invoice_date"] = (today + timedelta(days=5)).isoformat()
        inv["due_date"] = (today + timedelta(days=35)).isoformat()
        self.assertEqual(check(inv, today=today)["verdict"], "stop")

        # Older than 1 year -> look
        inv = _base_invoice()
        inv["invoice_date"] = "2025-10-01"
        inv["due_date"] = "2025-11-01"
        res = check(inv, today=today)
        self.assertEqual(res["verdict"], "look")
        self.assertTrue(any(f["code"] == "stale_invoice_date" for f in res["flags"]))

        # Due date before invoice date -> stop
        inv = _base_invoice()
        inv["invoice_date"] = "2026-11-15"
        inv["due_date"] = "2026-11-01"
        self.assertEqual(check(inv, today=today)["verdict"], "stop")

    def test_notes_trigger_look(self):
        inv = _base_invoice()
        inv["notes"] = "Document is a credit note."
        res = check(inv, today=date(2026, 12, 7))
        self.assertEqual(res["verdict"], "look")
        self.assertTrue(any(f["code"] == "model_notes" for f in res["flags"]))

    def test_api_check_approve_and_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "test.db")
            os.environ["DB_PATH"] = db_path
            init_db(db_path)

            mock_inv = _base_invoice()
            with patch("app.main.extract_invoice", new=AsyncMock(return_value=mock_inv)):
                with TestClient(app) as client:
                    res1 = client.post(
                        "/api/check",
                        files={"file": ("inv.pdf", b"%PDF-1.4 test", "application/pdf")},
                    )
                    self.assertEqual(res1.status_code, 200)
                    data1 = res1.json()
                    self.assertEqual(data1["verdict"], "safe")

                    app_res = client.post(
                        "/api/approve",
                        json={"invoice": data1["extracted"], "filename": "inv.pdf"},
                    )
                    self.assertEqual(app_res.status_code, 200)

                    res2 = client.post(
                        "/api/check",
                        files={"file": ("inv.pdf", b"%PDF-1.4 test", "application/pdf")},
                    )
                    self.assertEqual(res2.status_code, 200)
                    data2 = res2.json()
                    self.assertEqual(data2["verdict"], "stop")
                    self.assertTrue(any(f["code"] == "duplicate_invoice" for f in data2["flags"]))

                    app_res2 = client.post(
                        "/api/approve",
                        json={"invoice": data2["extracted"], "filename": "inv.pdf"},
                    )
                    self.assertEqual(app_res2.status_code, 400)

                    mock_inv_same_total = _base_invoice()
                    mock_inv_same_total["invoice_number"] = "INV-2026-999"
                    with patch("app.main.extract_invoice", new=AsyncMock(return_value=mock_inv_same_total)):
                        res3 = client.post(
                            "/api/check",
                            files={"file": ("inv2.pdf", b"%PDF-1.4 test", "application/pdf")},
                        )
                        self.assertEqual(res3.status_code, 200)
                        self.assertEqual(res3.json()["verdict"], "look")

    def test_file_validation(self):
        with TestClient(app) as client:
            bad_type = client.post(
                "/api/check",
                files={"file": ("script.txt", b"hello", "text/plain")},
            )
            self.assertEqual(bad_type.status_code, 400)

            empty = client.post(
                "/api/check",
                files={"file": ("empty.pdf", b"", "application/pdf")},
            )
            self.assertEqual(empty.status_code, 400)


if __name__ == "__main__":
    unittest.main()
