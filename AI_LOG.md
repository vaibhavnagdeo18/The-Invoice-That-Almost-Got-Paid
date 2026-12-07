# AI Development Log

This log records the prompts, architecture decisions, and fixes made while building Invoice Checker.

## Key Design Decisions

1. **Strict separation of reading vs. deciding:**
   - `app/gemini.py` only sends the file to Gemini (`temperature: 0`, `responseMimeType: "application/json"`, `responseSchema`) and returns raw extracted values + per-field confidence + `notes`.
   - `app/checker.py` (`check()`) performs all arithmetic (`qty * unit_price`, line sum vs subtotal, `subtotal + tax == total` with 2p tolerance), date validation, confidence threshold checks (`< 0.85`), and duplicate checks.

2. **Plain `httpx` instead of an SDK:**
   - Used `httpx.AsyncClient` directly against the Gemini `v1beta` `generateContent` endpoint so there are no heavy SDK dependencies and every HTTP detail is transparent.

3. **Standard-library `unittest` for tests:**
   - Initially wrote `tests/test_checker.py` with bare `test_*` functions, which `python3 -m unittest discover` did not pick up without `pytest`. Converted `tests/test_checker.py` to `unittest.TestCase` so tests run with zero extra test-runner dependencies.

4. **SQLite connection lifecycle fix:**
   - During the first test run, Python reported a `ResourceWarning: unclosed database` because `with sqlite3.connect(path) as conn:` only commits/rolls back transactions without closing the connection. Wrapped `get_connection` in `@contextmanager` with `finally: conn.close()` in `app/db.py`.

5. **Honest verification reporting:**
   - `GEMINI_API_KEY` was not present in the build environment. Built `tests/run_tests.py` to support both live API runs (`python3 tests/run_tests.py`) and offline deterministic verification (`python3 tests/run_tests.py --mock`), and documented this distinction clearly in `README.md`.
