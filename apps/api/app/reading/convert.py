"""Turning a file's bytes into page text.

A page whose text can't be used (a scan, or Hindi typed in an old non-Unicode font that comes out
as junk) is marked "pending": OCR reads it later (app.reading.ocr), one page at a time.
"""

import io
import re
from dataclasses import dataclass
from pathlib import PurePath
from typing import Literal

import pymupdf

# text: read from the file; ocr: read by OCR; pending: OCR still to do; skipped: over the OCR cap;
# failed: OCR was tried and failed (a manual "Read again" tries it again).
PageMethod = Literal["text", "ocr", "pending", "skipped", "failed"]
MAX_RENDER_PIXELS = 12_000_000  # an A0 drawing at 200 dpi would be 62 MP, too much for 512 MB

PDF_UNREADABLE = "This PDF is password-protected or damaged."
OLD_WORD = "Old Word (.doc) files can't be read; save it as PDF or .docx and upload it again."
UNKNOWN_TYPE = "This file type can't be read."
DAMAGED = "This file is damaged and can't be read."
IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png"})

MIN_TEXT_CHARS = 40  # fewer non-space characters than this on a PDF page means it is a scan
# A page mostly covered by an image with only this much text is a scan with a stamp on it: NIC
# portals add "Digitally signed by ... Date ... Location ..." as real text over the scanned page.
SCAN_TEXT_MAX = 300
# Common English words: real English text has many of them; legacy-font Hindi (Kruti Dev) read as
# Latin letters has almost none.
COMMON_WORDS = frozenset(
    "the of and to in for be by is on with shall or as any this that are will from at all not which "
    "bid bidder tender work date amount a an it no if per may should must have has been its their "
    "such than other under each time days after before upon within".split()
)
_LATIN_TOKEN = re.compile(r"[A-Za-z]{2,}")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


@dataclass
class PageText:
    page: int  # 1-based
    text: str
    method: PageMethod


@dataclass
class Converted:
    pages: list[PageText]
    unsupported: str | None


def looks_garbled(text: str) -> bool:
    """True for text that is Latin letters but not language: legacy-font Hindi extracted as junk."""
    tokens = _LATIN_TOKEN.findall(text)
    if len(tokens) < 30:
        return False
    common = sum(1 for t in tokens if t.lower() in COMMON_WORDS)
    if common / len(tokens) >= 0.04:
        return False
    devanagari = sum(1 for ch in text if "ऀ" <= ch <= "ॿ")
    letters = sum(1 for ch in text if ch.isalpha() or "ऀ" <= ch <= "ॿ")
    return not (letters and devanagari / letters >= 0.10)


# Legacy-font Hindi read as Latin letters: "thLkVh iath;u izek.k i= dh LdSu" (case flips inside a
# word, punctuation inside a word, "=" or "]" at the end of one).
_WEIRD_TOKEN = re.compile(r"[a-z][A-Z]|[A-Za-z][;=}\]|\\][A-Za-z]|[A-Za-z][=}\]]$")


def line_looks_garbled(line: str) -> bool:
    """One line of legacy-font Hindi on an otherwise English page."""
    tokens = [t for t in line.split() if re.search(r"[A-Za-z]", t)]
    if len(tokens) < 4:
        return False
    weird = sum(bool(_WEIRD_TOKEN.search(t)) for t in tokens)
    common = sum(t.lower().strip(".,;:()") in COMMON_WORDS for t in tokens)
    return weird / len(tokens) >= 0.25 and common / len(tokens) < 0.15


def _without_junk(text: str) -> str | None:
    """The page text without stray legacy-font lines, or None when there are enough of them that
    the page needs OCR to read its Hindi properly."""
    lines = text.split("\n")
    junk = {i for i, line in enumerate(lines) if line_looks_garbled(line)}
    if not junk:
        return text
    filled = sum(1 for line in lines if line.strip())
    if len(junk) >= 3 or len(junk) / max(filled, 1) >= 0.2:
        return None
    return "\n".join(line for i, line in enumerate(lines) if i not in junk)


def clean_text(text: str) -> str:
    """Drop control characters (Postgres can't store NUL) and trailing spaces."""
    text = _CONTROL.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    return "\n".join(line.rstrip() for line in text.split("\n")).strip()


def _cell(value) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _row_line(values) -> str | None:
    cells = [_cell(v) for v in values if v is not None and str(v).strip()]
    return " | ".join(cells) if cells else None


def _pdf(data: bytes) -> Converted:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception:
        return Converted([], PDF_UNREADABLE)
    with doc:
        if doc.needs_pass or doc.page_count == 0:
            return Converted([], PDF_UNREADABLE)
        pages = []
        for index in range(doc.page_count):
            try:
                page = doc.load_page(index)
                text = clean_text(page.get_text("text"))
            except Exception:
                page, text = None, ""
            chars = len(re.sub(r"\s", "", text))
            scanned = chars < MIN_TEXT_CHARS or (chars < SCAN_TEXT_MAX and page is not None and _image_cover(page) >= 0.5)
            readable = None if scanned or looks_garbled(text) else _without_junk(text)
            if readable is None:
                pages.append(PageText(index + 1, "", "pending"))
            else:
                pages.append(PageText(index + 1, readable, "text"))
        return Converted(pages, None)


def _image_cover(page) -> float:
    """The share of the page covered by images (a scan, perhaps under a digital-signature stamp)."""
    try:
        area = abs(page.rect)
        covered = sum(abs(pymupdf.Rect(info["bbox"]) & page.rect) for info in page.get_image_info())
        return min(1.0, covered / area) if area else 0.0
    except Exception:
        return 0.0


def _xlsx(data: bytes) -> Converted:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        pages = []
        for number, ws in enumerate(wb.worksheets, start=1):
            lines = [f"Sheet: {ws.title}"]
            lines += [line for row in ws.iter_rows(values_only=True) if (line := _row_line(row))]
            pages.append(PageText(number, clean_text("\n".join(lines)), "text"))
        return Converted(pages, None)
    finally:
        wb.close()


def _xls(data: bytes) -> Converted:
    import xlrd

    book = xlrd.open_workbook(file_contents=data, on_demand=True)
    try:
        pages = []
        for number, sheet in enumerate(book.sheets(), start=1):
            lines = [f"Sheet: {sheet.name}"]
            lines += [line for r in range(sheet.nrows) if (line := _row_line(sheet.row_values(r)))]
            pages.append(PageText(number, clean_text("\n".join(lines)), "text"))
        return Converted(pages, None)
    finally:
        book.release_resources()


def _docx(data: bytes) -> Converted:
    import docx

    document = docx.Document(io.BytesIO(data))
    lines = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells: list[str] = []
            for cell in row.cells:
                text = cell.text.strip()
                if text and (not cells or cells[-1] != text):  # merged cells repeat their text
                    cells.append(text)
            if cells:
                lines.append(" | ".join(cells))
    return Converted([PageText(1, clean_text("\n".join(lines)), "text")], None)


def _plain(data: bytes) -> Converted:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    return Converted([PageText(1, clean_text(text), "text")], None)


def convert(data: bytes, filename: str) -> Converted:
    """Page texts of one file, dispatched on its extension."""
    ext = PurePath(filename).suffix.lower()
    if ext == ".pdf":
        return _pdf(data)
    if ext in IMAGE_EXTENSIONS:
        return Converted([PageText(1, "", "pending")], None)
    if ext == ".doc":
        return Converted([], OLD_WORD)
    readers = {".xlsx": _xlsx, ".xls": _xls, ".docx": _docx, ".csv": _plain, ".txt": _plain}
    reader = readers.get(ext)
    if reader is None:
        return Converted([], UNKNOWN_TYPE)
    try:
        return reader(data)
    except Exception:
        return Converted([], DAMAGED)


def render_png(data: bytes, page: int, dpi: int) -> bytes:
    """One PDF page (1-based) as a PNG, for OCR. Only this one image is held in memory, and a huge
    page (a drawing sheet) is drawn at a lower resolution so it stays under MAX_RENDER_PIXELS."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        sheet = doc.load_page(page - 1)
        pixels = (sheet.rect.width / 72 * dpi) * (sheet.rect.height / 72 * dpi)
        if pixels > MAX_RENDER_PIXELS:
            dpi = max(36, int(dpi * (MAX_RENDER_PIXELS / pixels) ** 0.5))
        return sheet.get_pixmap(dpi=dpi).tobytes("png")
