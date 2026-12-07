"""Generate synthetic test invoices in tests/fixtures/ for Invoice Checker."""

import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in (
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                pass
    return ImageFont.load_default()


def write_simple_pdf(path: Path, lines: list[str]) -> None:
    """Write a minimal, valid single-page PDF with selectable Helvetica text."""
    escaped = []
    y = 750
    for line in lines:
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        escaped.append(f"BT /F1 12 Tf 50 {y} Td ({safe}) Tj ET")
        y -= 20
    stream_data = "\n".join(escaped).encode("latin-1", errors="replace")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n"
        ),
        (
            f"4 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
            + stream_data
            + b"\nendstream\nendobj\n"
        ),
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    path.write_bytes(bytes(pdf))


def draw_invoice_image(lines: list[str], bg=(255, 255, 255), fg=(20, 20, 20)) -> Image.Image:
    img = Image.new("RGB", (900, 1100), color=bg)
    draw = ImageDraw.Draw(img)
    font = _load_font(24)
    y = 60
    for line in lines:
        draw.text((60, y), line, fill=fg, font=font)
        y += 42
    return img


def main() -> None:
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Clean PDF
    clean_lines = [
        "INVOICE",
        "Vendor: Acme Roadworks Ltd",
        "Invoice Number: INV-2026-001",
        "Invoice Date: 2026-11-15",
        "Due Date: 2026-12-15",
        "Currency: GBP",
        "------------------------------------------------------------",
        "Asphalt patching (sq m)       | Qty: 10 | Unit: 65.00 | 650.00",
        "Traffic cone hire (days)      | Qty: 7  | Unit: 50.00 | 350.00",
        "------------------------------------------------------------",
        "Subtotal: 1000.00",
        "VAT (20%): 200.00",
        "Total: 1200.00",
    ]
    write_simple_pdf(FIXTURES_DIR / "01_clean_invoice.pdf", clean_lines)

    # 2. Messy scan-like PNG (noise, blur, handwritten mark)
    messy_lines = [
        "INVOICE (SCANNED COPY)",
        "Vendor: Greenpark Grounds Maintenance",
        "Invoice Number: GPM-8841",
        "Invoice Date: 2026-11-10",
        "Due Date: 2026-12-10",
        "Currency: GBP",
        "------------------------------------------------------------",
        "Park hedge trimming           | Qty: 4  | Unit: 120.00 | 480.00",
        "Green waste disposal          | Qty: 1  | Unit: 95.00  | 95.00",
        "------------------------------------------------------------",
        "Subtotal: 575.00",
        "Tax: 115.00",
        "Total: 690.00",
    ]
    messy = draw_invoice_image(messy_lines, bg=(242, 240, 232), fg=(45, 45, 45))
    draw = ImageDraw.Draw(messy)
    # Handwritten-style pen scribble and smudge
    draw.line([(540, 560), (690, 545), (720, 575)], fill=(30, 60, 160), width=4)
    draw.ellipse([(120, 460), (260, 540)], outline=(180, 155, 120), width=3)
    rng = random.Random(42)
    pixels = messy.load()
    for _ in range(18000):
        x = rng.randint(0, messy.width - 1)
        y = rng.randint(0, messy.height - 1)
        noise = rng.randint(-35, 35)
        r, g, b = pixels[x, y]
        pixels[x, y] = (
            max(0, min(255, r + noise)),
            max(0, min(255, g + noise)),
            max(0, min(255, b + noise)),
        )
    messy = messy.filter(ImageFilter.GaussianBlur(radius=0.8))
    messy.save(FIXTURES_DIR / "02_messy_scan.png", "PNG")

    # 3. Phone-photo style JPG with skew on dark background
    phone_lines = [
        "INVOICE",
        "Vendor: Thames Office Supplies",
        "Invoice Number: TOS-4410",
        "Invoice Date: 2026-11-20",
        "Due Date: 2026-12-20",
        "Currency: GBP",
        "------------------------------------------------------------",
        "A4 Printer Paper (boxes)      | Qty: 12 | Unit: 22.50 | 270.00",
        "Black Toner Cartridges        | Qty: 2  | Unit: 85.00 | 170.00",
        "------------------------------------------------------------",
        "Subtotal: 440.00",
        "VAT (20%): 88.00",
        "Total: 528.00",
    ]
    paper = draw_invoice_image(phone_lines, bg=(250, 249, 245))
    skewed = paper.rotate(-6.5, expand=True, fillcolor=(48, 38, 30))
    skewed = skewed.filter(ImageFilter.GaussianBlur(radius=0.4))
    skewed.save(FIXTURES_DIR / "03_phone_photo_skew.jpg", "JPEG", quality=75)

    # 4. Wrong total PNG (math mismatch: 450 + 90 = 540, printed 590)
    wrong_lines = [
        "INVOICE",
        "Vendor: Metro IT Services",
        "Invoice Number: MIT-2026-19",
        "Invoice Date: 2026-11-22",
        "Due Date: 2026-12-22",
        "Currency: GBP",
        "------------------------------------------------------------",
        "Network switch setup          | Qty: 3  | Unit: 150.00 | 450.00",
        "------------------------------------------------------------",
        "Subtotal: 450.00",
        "Tax: 90.00",
        "Total: 590.00",
    ]
    draw_invoice_image(wrong_lines).save(FIXTURES_DIR / "04_wrong_total.png", "PNG")

    # 5. Uploaded-twice duplicate PDF (same vendor & invoice number as 01_clean_invoice.pdf)
    write_simple_pdf(FIXTURES_DIR / "05_duplicate_invoice.pdf", clean_lines)

    # 6. Ambiguous date PNG (03/04/2026)
    ambig_lines = [
        "INVOICE",
        "Vendor: Oakwood Cleaning Co",
        "Invoice Number: OCC-902",
        "Invoice Date: 03/04/2026",
        "Due Date: 04/05/2026",
        "Currency: GBP",
        "------------------------------------------------------------",
        "Town Hall Deep Clean          | Qty: 1  | Unit: 320.00 | 320.00",
        "------------------------------------------------------------",
        "Subtotal: 320.00",
        "Tax: 64.00",
        "Total: 384.00",
    ]
    draw_invoice_image(ambig_lines).save(FIXTURES_DIR / "06_ambiguous_date.png", "PNG")

    # 7. Credit note WebP
    credit_lines = [
        "CREDIT NOTE",
        "Vendor: Acme Roadworks Ltd",
        "Credit Note Number: CN-2026-004",
        "Date: 2026-11-25",
        "Currency: GBP",
        "------------------------------------------------------------",
        "Returned unused traffic cones | Qty: -5 | Unit: 50.00 | -250.00",
        "------------------------------------------------------------",
        "Subtotal: -250.00",
        "VAT (20%): -50.00",
        "Total Credit: -300.00",
    ]
    draw_invoice_image(credit_lines).save(FIXTURES_DIR / "07_credit_note.webp", "WEBP")
    print(f"Generated 7 synthetic fixtures in {FIXTURES_DIR}")


if __name__ == "__main__":
    main()
