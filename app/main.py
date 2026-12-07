from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.checker import check
from app.db import find_duplicates, init_db, list_approved_invoices, log_approved_invoice
from app.gemini import GeminiError, extract_invoice

MAX_FILE_BYTES = 8 * 1024 * 1024  # 8 MB

ALLOWED_MIME_TYPES = {
    "application/pdf": "application/pdf",
    "image/png": "image/png",
    "image/jpeg": "image/jpeg",
    "image/jpg": "image/jpeg",
    "image/webp": "image/webp",
}

EXTENSION_TO_MIME = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="Invoice Checker", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class ApproveRequest(BaseModel):
    invoice: dict[str, Any]
    filename: str | None = None


def _resolve_mime_type(file: UploadFile) -> str:
    """Determine and validate the uploaded file's MIME type."""
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type in ALLOWED_MIME_TYPES:
        return ALLOWED_MIME_TYPES[content_type]

    ext = Path(file.filename or "").suffix.lower()
    if ext in EXTENSION_TO_MIME:
        return EXTENSION_TO_MIME[ext]

    raise HTTPException(
        status_code=400,
        detail="Unsupported file type. Please upload a PDF, PNG, JPG, or WebP file.",
    )


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/check")
async def check_invoice(file: UploadFile = File(...)) -> dict[str, Any]:
    mime_type = _resolve_mime_type(file)
    file_bytes = await file.read()

    if not file_bytes:
        raise HTTPException(
            status_code=400,
            detail="The uploaded file is empty. Please choose a valid invoice file.",
        )

    if len(file_bytes) > MAX_FILE_BYTES:
        size_mb = len(file_bytes) / (1024 * 1024)
        raise HTTPException(
            status_code=400,
            detail=f"File is too large ({size_mb:.1f} MB). Maximum allowed size is 8 MB.",
        )

    try:
        extracted = await extract_invoice(file_bytes, mime_type)
    except GeminiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    duplicates = find_duplicates(
        vendor=extracted.get("vendor"),
        invoice_number=extracted.get("invoice_number"),
        total=extracted.get("total"),
    )
    result = check(extracted, duplicates=duplicates)

    return {
        "filename": file.filename,
        "extracted": extracted,
        "verdict": result["verdict"],
        "flags": result["flags"],
    }


@app.post("/api/approve")
async def approve_invoice(payload: ApproveRequest) -> dict[str, Any]:
    invoice = payload.invoice
    duplicates = find_duplicates(
        vendor=invoice.get("vendor"),
        invoice_number=invoice.get("invoice_number"),
        total=invoice.get("total"),
    )
    result = check(invoice, duplicates=duplicates)

    if result["verdict"] == "stop":
        raise HTTPException(
            status_code=400,
            detail="This invoice has STOP flags and cannot be approved.",
        )

    row_id = log_approved_invoice(
        invoice=invoice,
        verdict=result["verdict"],
        filename=payload.filename,
    )
    return {"approved_id": row_id, "verdict": result["verdict"]}


@app.get("/api/approved")
async def get_approved() -> dict[str, Any]:
    return {"items": list_approved_invoices()}
