import calendar
import io
import re
from datetime import date

def valid_gtin(code):
    """Check digit test for EAN-13 and GTIN-14."""
    if not re.fullmatch(r"\d{13,14}", code):
        return False
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(code[:-1])))
    return (10 - total % 10) % 10 == int(code[-1])

def parse_gs1(text):
    """Reads GTIN (01), expiry (17), batch (10), mfg date (11), serial (21)."""
    text = text.removeprefix("]d2").lstrip("\x1d")
    if text.startswith("("):   # typed form: (01)...(17)...(10)...
        text = "\x1d".join(a + v for a, v in re.findall(r"\((\d\d)\)([^(]+)", text))
    out = {}
    while text:
        ai, text = text[:2], text[2:]
        if ai in ("01", "11", "17"):
            size = 14 if ai == "01" else 6
            value, text = text[:size], text[size:]
            if len(value) != size or not value.isdigit():
                raise ValueError("Invalid GS1 data.")
        elif ai in ("10", "21"):
            value, _, text = text.partition("\x1d")
            if not 1 <= len(value) <= 20:
                raise ValueError("Invalid GS1 data.")
        else:
            raise ValueError("Unsupported or invalid GS1 data.")
        text = text.lstrip("\x1d")
        if ai == "01":
            if not valid_gtin(value):
                raise ValueError("GS1 product number has a wrong check digit.")
            out["gtin"] = value
        elif ai in ("11", "17"):
            y, m, d = 2000 + int(value[:2]), int(value[2:4]), int(value[4:])
            if d == 0 and 1 <= m <= 12:   # day 00 means end of month
                d = calendar.monthrange(y, m)[1]
            out["expiry" if ai == "17" else "mfg"] = date(y, m, d)
        else:
            out["batch" if ai == "10" else "serial"] = value
    return out

def label_png(code, title, batch_no=""):
    """Code 128 label with medicine name and batch number on top."""
    import barcode
    from barcode.writer import ImageWriter
    from PIL import Image, ImageDraw, ImageFont
    bars = barcode.get("code128", code, writer=ImageWriter()).render(
        {"module_width": 0.3, "quiet_zone": 6.5})
    lines = [title] + ([f"Batch: {batch_no}"] if batch_no else [])
    font = ImageFont.load_default(size=28)
    width = max([bars.width] + [int(font.getlength(t)) + 40 for t in lines])
    top = 40 * len(lines) + 10
    img = Image.new("RGB", (width, top + bars.height), "white")
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        draw.text((width / 2, 10 + 40 * i), line, fill="black", font=font, anchor="ma")
    img.paste(bars, ((width - bars.width) // 2, top))
    buf = io.BytesIO()
    img.save(buf, format="PNG", dpi=(300, 300))
    return buf.getvalue()

def decode_image(file):
    """Returns the first linear or DataMatrix barcode in a photo, else None."""
    import zxingcpp
    from PIL import Image
    for r in zxingcpp.read_barcodes(Image.open(file).convert("RGB")):
        if "QR" in str(r.format):   # QR codes are not used in MedTrack
            continue
        if r.symbology_identifier == "]d2":
            return "]d2" + r.bytes.decode("ascii", "replace")
        return r.text
    return None

def lookup(s, scanned):
    """Returns (medicine, batch or None, parsed GS1 data)."""
    from database.models import Barcode, Batch, Medicine
    code, gs1 = scanned.strip(), {}
    if code.startswith(("]d2", "(01)")):
        gs1 = parse_gs1(code)
        if "gtin" not in gs1:
            raise ValueError("GS1 code has no product number.")
        code = gs1["gtin"][1:] if gs1["gtin"].startswith("0") else gs1["gtin"]
    found = s.query(Barcode).filter_by(code=code).first()
    if not found:
        raise ValueError(f"No medicine is registered for barcode {code}.")
    batch = s.get(Batch, found.batch_id) if found.batch_id else None
    if "batch" in gs1:
        batch = s.query(Batch).filter_by(medicine_id=found.medicine_id,
                                         batch_no=gs1["batch"].upper()).first()
    return s.get(Medicine, found.medicine_id), batch, gs1
