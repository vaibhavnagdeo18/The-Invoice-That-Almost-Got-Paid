import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

DEFAULT_DB_PATH = os.environ.get("DB_PATH", "invoices.db")


@contextmanager
def get_connection(db_path: str | None = None) -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection with row access and close it on exit."""
    path = db_path or os.environ.get("DB_PATH", DEFAULT_DB_PATH)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db(db_path: str | None = None) -> None:
    """Create the approved_invoices table if it does not exist."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS approved_invoices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vendor TEXT NOT NULL,
                vendor_norm TEXT NOT NULL,
                invoice_number TEXT NOT NULL,
                invoice_number_norm TEXT NOT NULL,
                invoice_date TEXT NOT NULL,
                due_date TEXT,
                currency TEXT,
                subtotal REAL,
                tax REAL,
                total REAL NOT NULL,
                verdict TEXT NOT NULL,
                filename TEXT,
                approved_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_vendor_inv_norm
            ON approved_invoices (vendor_norm, invoice_number_norm)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_vendor_total
            ON approved_invoices (vendor_norm, total)
            """
        )


def normalize_text(value: str | None) -> str:
    """Normalize vendor names and invoice numbers for duplicate matching."""
    if not value:
        return ""
    return " ".join(value.strip().lower().split())


def find_duplicates(
    vendor: str | None,
    invoice_number: str | None,
    total: float | None,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Check SQLite for exact (vendor + invoice_number) or possible (vendor + total) duplicates."""
    vendor_norm = normalize_text(vendor)
    inv_norm = normalize_text(invoice_number)
    result: dict[str, Any] = {"exact_match": None, "total_match": None}

    if not vendor_norm:
        return result

    with get_connection(db_path) as conn:
        if inv_norm:
            row = conn.execute(
                """
                SELECT id, vendor, invoice_number, total, approved_at
                FROM approved_invoices
                WHERE vendor_norm = ? AND invoice_number_norm = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (vendor_norm, inv_norm),
            ).fetchone()
            if row:
                result["exact_match"] = dict(row)

        if total is not None:
            row = conn.execute(
                """
                SELECT id, vendor, invoice_number, total, approved_at
                FROM approved_invoices
                WHERE vendor_norm = ? AND ABS(total - ?) <= 0.005
                ORDER BY id DESC
                LIMIT 1
                """,
                (vendor_norm, float(total)),
            ).fetchone()
            if row:
                result["total_match"] = dict(row)

    return result


def log_approved_invoice(
    invoice: dict[str, Any],
    verdict: str,
    filename: str | None = None,
    db_path: str | None = None,
) -> int:
    """Insert an approved invoice record into SQLite and return its row ID."""
    vendor = (invoice.get("vendor") or "").strip()
    invoice_number = (invoice.get("invoice_number") or "").strip()
    invoice_date = (invoice.get("invoice_date") or "").strip()
    due_date = invoice.get("due_date")
    currency = invoice.get("currency")
    subtotal = invoice.get("subtotal")
    tax = invoice.get("tax")
    total = float(invoice["total"])
    approved_at = datetime.now(timezone.utc).isoformat()

    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO approved_invoices (
                vendor, vendor_norm, invoice_number, invoice_number_norm,
                invoice_date, due_date, currency, subtotal, tax, total,
                verdict, filename, approved_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                vendor,
                normalize_text(vendor),
                invoice_number,
                normalize_text(invoice_number),
                invoice_date,
                due_date,
                currency,
                subtotal,
                tax,
                total,
                verdict,
                filename,
                approved_at,
            ),
        )
        return int(cursor.lastrowid)


def list_approved_invoices(limit: int = 50, db_path: str | None = None) -> list[dict[str, Any]]:
    """Return the most recently approved invoices."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, vendor, invoice_number, invoice_date, due_date,
                   currency, subtotal, tax, total, verdict, filename, approved_at
            FROM approved_invoices
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
