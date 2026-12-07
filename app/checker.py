from datetime import date, timedelta
from typing import Any

CONFIDENCE_THRESHOLD = 0.85
TOLERANCE = 0.02

FIELD_LABELS = {
    "vendor": "Vendor",
    "invoice_number": "Invoice number",
    "invoice_date": "Invoice date",
    "due_date": "Due date",
    "currency": "Currency",
    "line_items": "Line items",
    "subtotal": "Subtotal",
    "tax": "Tax",
    "total": "Total",
}


def _parse_iso_date(value: Any) -> date | None:
    """Parse a strict YYYY-MM-DD date string, returning None if invalid."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) != 10:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _to_float(value: Any) -> float | None:
    """Convert a numeric value to float if possible, else None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _flag(severity: str, code: str, message: str, field: str | None = None) -> dict[str, Any]:
    return {
        "severity": severity,
        "code": code,
        "message": message,
        "field": field,
    }


def check(
    extracted: dict[str, Any],
    duplicates: dict[str, Any] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """
    Validate extracted invoice data using deterministic business rules.

    The AI only reads; this function decides every 'stop' and 'look' flag.
    """
    flags: list[dict[str, Any]] = []
    ref_today = today or date.today()
    dups = duplicates or {}

    # 1. Required fields
    required = ("vendor", "invoice_number", "invoice_date", "total")
    for key in required:
        val = extracted.get(key)
        if val is None or (isinstance(val, str) and not val.strip()):
            flags.append(
                _flag(
                    "stop",
                    f"missing_{key}",
                    f"{FIELD_LABELS[key]} is missing or could not be read.",
                    field=key,
                )
            )

    # 2. Field confidence below 0.85
    confidence = extracted.get("confidence") or {}
    for key, label in FIELD_LABELS.items():
        conf = _to_float(confidence.get(key))
        if conf is not None and conf < CONFIDENCE_THRESHOLD:
            flags.append(
                _flag(
                    "look",
                    f"low_confidence_{key}",
                    f"{label} has low confidence ({conf:.0%}). Please verify against the document.",
                    field=key,
                )
            )

    # 3. Line item arithmetic (qty * unit_price == amount) and sums
    line_items = extracted.get("line_items") or []
    line_amounts: list[float] = []
    for idx, item in enumerate(line_items, start=1):
        if not isinstance(item, dict):
            continue
        qty = _to_float(item.get("qty"))
        unit_price = _to_float(item.get("unit_price"))
        amount = _to_float(item.get("amount"))

        if amount is not None:
            line_amounts.append(amount)

        if qty is not None and unit_price is not None and amount is not None:
            expected_line = qty * unit_price
            if abs(expected_line - amount) > TOLERANCE:
                desc = item.get("description") or f"Line {idx}"
                flags.append(
                    _flag(
                        "look",
                        "line_item_math",
                        f"Line {idx} ({desc}): {qty:g} x {unit_price:.2f} = {expected_line:.2f}, but line amount is {amount:.2f}.",
                        field="line_items",
                    )
                )

    subtotal = _to_float(extracted.get("subtotal"))
    tax = _to_float(extracted.get("tax"))
    total = _to_float(extracted.get("total"))

    if line_amounts and subtotal is not None:
        line_sum = sum(line_amounts)
        if abs(line_sum - subtotal) > TOLERANCE:
            flags.append(
                _flag(
                    "stop",
                    "subtotal_mismatch",
                    f"Line items sum to {line_sum:.2f}, which does not match subtotal {subtotal:.2f}.",
                    field="subtotal",
                )
            )

    if subtotal is not None and total is not None:
        tax_val = tax if tax is not None else 0.0
        expected_total = subtotal + tax_val
        if abs(expected_total - total) > TOLERANCE:
            flags.append(
                _flag(
                    "stop",
                    "total_mismatch",
                    f"Subtotal ({subtotal:.2f}) + tax ({tax_val:.2f}) = {expected_total:.2f}, which does not match total {total:.2f}.",
                    field="total",
                )
            )
    elif line_amounts and subtotal is None and total is not None:
        tax_val = tax if tax is not None else 0.0
        line_sum = sum(line_amounts)
        if abs((line_sum + tax_val) - total) > TOLERANCE:
            flags.append(
                _flag(
                    "stop",
                    "total_mismatch",
                    f"Line items ({line_sum:.2f}) + tax ({tax_val:.2f}) = {line_sum + tax_val:.2f}, which does not match total {total:.2f}.",
                    field="total",
                )
            )

    # 4. Date checks
    raw_inv_date = extracted.get("invoice_date")
    inv_date: date | None = None
    if raw_inv_date is not None and str(raw_inv_date).strip():
        inv_date = _parse_iso_date(raw_inv_date)
        if inv_date is None:
            flags.append(
                _flag(
                    "stop",
                    "invalid_invoice_date",
                    f"Invoice date '{raw_inv_date}' is not a valid YYYY-MM-DD date.",
                    field="invoice_date",
                )
            )
        else:
            if inv_date > ref_today:
                flags.append(
                    _flag(
                        "stop",
                        "future_invoice_date",
                        f"Invoice date {inv_date.isoformat()} is in the future.",
                        field="invoice_date",
                    )
                )
            elif inv_date < (ref_today - timedelta(days=365)):
                flags.append(
                    _flag(
                        "look",
                        "stale_invoice_date",
                        f"Invoice date {inv_date.isoformat()} is more than 1 year old.",
                        field="invoice_date",
                    )
                )

    raw_due_date = extracted.get("due_date")
    due_date: date | None = None
    if raw_due_date is not None and str(raw_due_date).strip():
        due_date = _parse_iso_date(raw_due_date)
        if due_date is None:
            flags.append(
                _flag(
                    "stop",
                    "invalid_due_date",
                    f"Due date '{raw_due_date}' is not a valid YYYY-MM-DD date.",
                    field="due_date",
                )
            )
        elif inv_date is not None and due_date < inv_date:
            flags.append(
                _flag(
                    "stop",
                    "due_before_invoice_date",
                    f"Due date ({due_date.isoformat()}) is earlier than invoice date ({inv_date.isoformat()}).",
                    field="due_date",
                )
            )

    # 5. Duplicate checks from SQLite
    exact_match = dups.get("exact_match")
    total_match = dups.get("total_match")
    if exact_match:
        flags.append(
            _flag(
                "stop",
                "duplicate_invoice",
                f"Duplicate: {exact_match['vendor']} invoice #{exact_match['invoice_number']} was already approved on {exact_match['approved_at'][:10]}.",
                field="invoice_number",
            )
        )
    elif total_match:
        flags.append(
            _flag(
                "look",
                "possible_duplicate_total",
                f"Possible duplicate: {total_match['vendor']} already has an approved invoice (#{total_match['invoice_number']}) for {total_match['total']:.2f}.",
                field="total",
            )
        )

    # 6. Model notes (illegible, handwritten, cropped, credit note, etc.)
    notes = (extracted.get("notes") or "").strip()
    if notes:
        flags.append(
            _flag(
                "look",
                "model_notes",
                f"Reader note: {notes}",
                field="notes",
            )
        )

    # Verdict
    if not flags:
        verdict = "safe"
    elif any(f["severity"] == "stop" for f in flags):
        verdict = "stop"
    else:
        verdict = "look"

    return {"verdict": verdict, "flags": flags}
