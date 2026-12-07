# Invoice Checker: Vaibhav Nagdeo

## The problem in my words

A city council's accounts payable team receives hundreds of supplier invoices every week as PDFs and scanned images (including phone photos). Staff currently retype invoice details into the payment system by hand. That manual step is slow, prone to transcription errors, and recently allowed the same invoice to be paid twice.

The team needs a simple tool where a clerk can upload an invoice and immediately see:
1. The extracted fields and line items.
2. Whether the invoice is **safe to approve**, **needs a human look**, or must be **stopped** (for example, bad math, missing fields, or a duplicate).

Crucially, the AI must only **read** the document; plain deterministic code must do all arithmetic, date validation, and duplicate checks.

## Questions I asked (and the answers) and questions I'd still ask

### Questions asked / resolved from the brief
- **Who decides if an invoice is valid?** Plain Python code (`app/checker.py`), never the LLM.
- **What file types and size limit?** PDF, PNG, JPG, and WebP, up to 8 MB.
- **How are duplicates caught?** By logging approved invoices in SQLite and matching normalized `(vendor, invoice_number)` as a `stop` and `(vendor, total)` as a `look`.
- **What if a date is ambiguous like `03/04/2025`?** The model is instructed to return `null` rather than guess, which triggers a `stop` (`missing_invoice_date`) so a human checks it.

### Questions I'd still ask the council (5–8)
1. **UK vs US date conventions:** Since this is a city council, should `DD/MM/YYYY` be assumed for UK-registered suppliers, or should ambiguous numeric dates always require manual confirmation?
2. **Purchase Order (PO) matching:** Do supplier invoices need to be checked against a PO number or approved budget code before payment?
3. **Credit notes workflow:** Should credit notes always be blocked from the standard approval button, or routed to a separate refund/credit log?
4. **Vendor name variations:** Do you have an authoritative supplier master list (e.g., "Acme Roadworks Ltd" vs "Acme Roadworks Limited") so duplicate checks can match on supplier ID rather than text?
5. **Multi-currency invoices:** Does the payment system accept foreign currencies (EUR/USD) directly, or should non-GBP invoices automatically trigger a `look` flag?
6. **Retention and audit trail:** How long must uploaded invoice files and approval logs be retained for council audit, and who is recorded as the approving clerk?
7. **Tax / VAT rules:** Should the tool verify that VAT rates match standard UK rates (e.g., 20%, 5%, 0%), or is checking `subtotal + tax == total` sufficient?

## Assumptions I made

- **Default model:** `GEMINI_MODEL` defaults to `gemini-2.5-flash` if unset, while `GEMINI_API_KEY` is required.
- **Currency & tolerance:** The 2p (`0.02`) tolerance applies to floating-point/rounding differences in line-item sums and `subtotal + tax == total`.
- **Date rules:** Invalid date formats, future invoice dates, and `due_date < invoice_date` are `stop` flags; invoice dates older than 365 days are `look` flags.
- **Single-user / no auth:** The take-home scope does not include clerk login; approvals are logged with a UTC timestamp in SQLite.
- **Render free tier storage:** Render's free tier has an ephemeral filesystem, so `/tmp/invoices.db` resets on service restart/redeploy (noted under Known limits).

## What I built and how to run it

### Architecture
- `app/main.py` — FastAPI server serving the static UI and `/api/check`, `/api/approve`, `/api/approved`, `/api/health`.
- `app/gemini.py` — Plain `httpx` REST client calling Gemini `generateContent` with `temperature: 0` and a strict `responseSchema`.
- `app/checker.py` — Deterministic `check()` rule engine returning `verdict` (`safe` / `look` / `stop`) and plain-language `flags`.
- `app/db.py` — SQLite persistence for approved invoices and duplicate detection.
- `static/index.html` — Single-file vanilla HTML/CSS/JS UI with light/dark mode (`prefers-color-scheme`), mobile layout, and visible `:focus-visible` outlines.
- `tests/` — Synthetic fixture generator (`generate_fixtures.py`), unit/integration tests (`test_checker.py`), and end-to-end fixture runner (`run_tests.py`).

### Run locally
```bash
pip install -r requirements.txt
export GEMINI_API_KEY="your-key-here"
export GEMINI_MODEL="gemini-2.5-flash"
uvicorn app.main:app --reload
```
Open `http://127.0.0.1:8000`.

### Deploy on Render (free tier)
1. Push this repository to GitHub.
2. In Render, choose **New + -> Blueprint** (uses `render.yaml`) or **New Web Service**:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Environment Variables:** set `GEMINI_API_KEY` (and optionally `GEMINI_MODEL=gemini-2.5-flash`, `DB_PATH=/tmp/invoices.db`).

## How I checked it works

### Automated unit & integration tests
Ran `python3 -m unittest discover -s tests -p "test_*.py" -v`:
- **Result:** 10/10 tests passed in 0.029s (testing `check()` rules, 2p tolerance, date rules, file validation, SQLite duplicate detection, and `/api/check` + `/api/approve` with mocked Gemini extraction).

### Verification log (synthetic test invoices)
Generated 7 synthetic test invoices in `tests/fixtures/` via `python3 tests/generate_fixtures.py` and ran `python3 tests/run_tests.py` against the live Gemini API (7/7 passed):

| Fixture | Source Scenario | Mode Run | Observed Verdict & Flags | Checked Against Source |
| :--- | :--- | :--- | :--- | :--- |
| `01_clean_invoice.pdf` | Clean digital PDF, GBP 1000 + 200 VAT = 1200 | Live Gemini | `safe` (no flags), approved HTTP 200 | Matches fixture totals & dates |
| `02_messy_scan.png` | Noisy blurred scan + pen scribble | Live Gemini | `look` (`model_notes`) | Human look triggered via `notes`; model confidence stayed >= 0.85 |
| `03_phone_photo_skew.jpg` | Tilted phone photo on dark desk | Live Gemini | `safe` (no flags) | Gemini read skewed text cleanly with >= 0.85 confidence |
| `04_wrong_total.png` | 450 + 90 = 540, printed Total 590 | Live Gemini | `stop` (`total_mismatch`) | Arithmetic mismatch caught by `check()` |
| `05_duplicate_invoice.pdf` | Re-upload of `INV-2026-001` | Live Gemini | `stop` (`duplicate_invoice`) | Caught against SQLite approved log |
| `06_ambiguous_date.png` | Invoice date `03/04/2026` | Live Gemini | `stop` (`missing_invoice_date`), `look` (`low_confidence_invoice_date`, `low_confidence_due_date`, `model_notes`) | Null date caught as `stop` + low confidence |
| `07_credit_note.webp` | Credit note (`-250` + `-50` = `-300`) | Live Gemini | `look` (`model_notes`) | Flagged for human review |

> **Honest observation from live run:** On `02_messy_scan.png`, Gemini caught the scan artifacts in `notes` (triggering `look`), though it still scored field confidences >= 0.85. On `03_phone_photo_skew.jpg`, Gemini read the 6.5°-tilted image accurately without flagging any issues (`safe`).

## How I used AI tools

See [AI_LOG.md](AI_LOG.md) for the step-by-step log of prompts, design decisions, and fixes made during development.

## Known limits

- **Model confidence calibration:** On `02_messy_scan.png`, Gemini reported field confidences >= 0.85 despite visual noise, so the `look` verdict relied on `model_notes` rather than the `< 0.85` threshold.
- **Ephemeral SQLite on Render free tier:** Render's free tier does not include persistent disk, so the SQLite duplicate log resets when the instance spins down or redeploys.
- **Exact text normalization for duplicates:** Duplicate detection normalizes case and whitespace, but does not fuzzy-match vendor name variations (e.g., `Ltd` vs `Limited`).
- **Single-file upload:** Clerks check one invoice at a time; batch zip/folder upload is not supported.
- **No user authentication:** Any user with the URL can view the approved log or approve non-`stop` invoices.

## What I'd do next

1. Replace SQLite with a managed Postgres database (e.g., Neon or Render Postgres) so the approved log persists across deploys.
2. Add a side-by-side PDF/image preview in the UI so the clerk doesn't have to switch windows when reviewing a `look` flag.
3. Add supplier master-list matching and fuzzy vendor normalization.
4. Add council SSO / basic clerk identity logging to the `approved_invoices` table.
5. Expand the synthetic test suite with handwritten-only totals and multi-page PDFs.

## Demo

[Watch the demo video](https://drive.google.com/file/d/1ptUosz6o07nEG0GnSkDZMKjpbufgyqEo/view?usp=sharing)


