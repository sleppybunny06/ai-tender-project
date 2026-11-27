import io
from pathlib import Path

import docx
import openpyxl
import pymupdf

from app.reading.convert import Converted, PageText, convert, looks_garbled, render_png
from tests.reading_fixtures import make_pdf

FIXTURES = Path(__file__).parent / "fixtures" / "reading"

KRUTI_DEV = (
    "fufonk lwpuk ,oa vU; 'krsZ fufonk nkrk }kjk izLrqr dh tkus okyh fufonk dk ewY; vkSj vfxze /kujkf'k dk Hkqxrku fd;k tk;sxk"
)
ENGLISH = (
    "The bidder shall submit the tender documents online on or before the closing date. Any bid received after "
    "the closing date and time will not be accepted. The earnest money deposit shall be paid by the bidder through "
    "the portal, and the amount of the deposit is stated in the notice inviting tender for this work."
)


def test_text_pdf_pages_keep_numbers():
    result = convert(make_pdf(ENGLISH, "EMD Amount : Rs. 1,95,100 to be paid online before the bid end date."), "NIT.pdf")
    assert result.unsupported is None
    assert [p.page for p in result.pages] == [1, 2]
    assert all(p.method == "text" for p in result.pages)
    assert "1,95,100" in result.pages[1].text


def test_blank_page_needs_ocr():
    result = convert(make_pdf(ENGLISH, ""), "scan.pdf")
    assert result.pages[1] == PageText(page=2, text="", method="pending")


def test_garbled_page_needs_ocr():
    result = convert(make_pdf(" ".join([KRUTI_DEV] * 3)), "hindi.pdf")
    assert result.pages == [PageText(page=1, text="", method="pending")]


def test_looks_garbled_false_for_english_and_hindi_unicode():
    assert looks_garbled(" ".join([KRUTI_DEV] * 3)) is True
    assert looks_garbled(ENGLISH) is False
    assert looks_garbled(" ".join(["निविदा सूचना ई-निविदा आमंत्रण सूचना"] * 10)) is False


def test_xlsx_one_page_per_sheet():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BOQ"
    ws.append(["Item", "Description", "Qty"])
    ws.append([1, "Cement bags", 200])
    ws.append([None, None, None])
    terms = wb.create_sheet("Terms")
    terms.append(["Payment within 30 days"])
    buf = io.BytesIO()
    wb.save(buf)
    result = convert(buf.getvalue(), "boq.xlsx")
    assert [p.page for p in result.pages] == [1, 2]
    assert result.pages[0].text == "Sheet: BOQ\nItem | Description | Qty\n1 | Cement bags | 200"
    assert result.pages[1].text == "Sheet: Terms\nPayment within 30 days"
    assert result.pages[0].method == "text"


def test_xls_boq_fixture():
    result = convert((FIXTURES / "boq.xls").read_bytes(), "BOQ.XLS")
    assert "Sheet: BOQ" in result.pages[0].text
    assert "Excavation in earth" in result.pages[0].text


def test_docx_paragraphs_and_tables():
    d = docx.Document()
    d.add_paragraph("Notice Inviting Tender")
    table = d.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "EMD Amount"
    table.rows[0].cells[1].text = "Rs. 50,000"
    buf = io.BytesIO()
    d.save(buf)
    result = convert(buf.getvalue(), "nit.docx")
    assert len(result.pages) == 1
    assert "Notice Inviting Tender" in result.pages[0].text
    assert "EMD Amount | Rs. 50,000" in result.pages[0].text


def test_csv_and_txt_decode():
    assert convert("Item,Qty\nCement,10".encode(), "boq.csv").pages[0].text == "Item,Qty\nCement,10"
    assert convert("Café rate".encode("cp1252"), "note.txt").pages[0].text == "Café rate"


def test_image_needs_ocr():
    result = convert(b"\xff\xd8\xff\xe0 not really a jpeg", "scan.JPG")
    assert result == Converted(pages=[PageText(page=1, text="", method="pending")], unsupported=None)


def test_doc_unsupported_message():
    result = convert(b"\xd0\xcf\x11\xe0", "old.doc")
    assert result.pages == []
    assert result.unsupported == "Old Word (.doc) files can't be read; save it as PDF or .docx and upload it again."


def test_unknown_type_unsupported():
    assert convert(b"x", "drawing.dwg").unsupported == "This file type can't be read."


def test_damaged_pdf_unsupported():
    result = convert(b"%PDF-1.4 this is not a real pdf", "broken.pdf")
    assert result.pages == []
    assert result.unsupported == "This PDF is password-protected or damaged."


def test_encrypted_pdf_unsupported():
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 72), ENGLISH[:80])
    data = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user")
    assert convert(data, "locked.pdf").unsupported == "This PDF is password-protected or damaged."


def test_render_png_returns_png():
    png = render_png(make_pdf(ENGLISH, "second"), 2, 72)
    assert png.startswith(b"\x89PNG")


def test_damaged_spreadsheet_or_word_file_unsupported():
    assert convert(b"PK\x03\x04 not a workbook", "boq.xlsx").unsupported == "This file is damaged and can't be read."
    assert convert(b"not a word file", "nit.docx").unsupported == "This file is damaged and can't be read."
    assert convert(b"not an xls", "boq.xls").unsupported == "This file is damaged and can't be read."


def test_scanned_page_with_signature_text_needs_ocr():
    doc = pymupdf.open()
    page = doc.new_page()
    scan = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 80), False)
    scan.clear_with(200)
    page.insert_image(page.rect, pixmap=scan)
    page.insert_text((300, 800), "Digitally signed by A. Officer Date: 2026.11.27 16:01:25 IST Location: Jharkhand-JH", fontsize=6)
    result = convert(doc.tobytes(), "Tendernotice_1.pdf")
    assert result.pages == [PageText(page=1, text="", method="pending")]


def test_render_png_caps_huge_pages():
    doc = pymupdf.open()
    doc.new_page(width=2384, height=3370).insert_text((100, 100), "A0 drawing", fontsize=40)  # an A0 sheet
    png = pymupdf.Pixmap(render_png(doc.tobytes(), 1, 200))
    assert png.width * png.height <= 12_000_000
    assert png.width > 2000  # still readable, just not 62 megapixels


JUNK_LINE = "thLkVh iath;u izek.k i= dh LdSu izfr ,oa vU; 'krsZ"


def test_mixed_page_with_legacy_font_hindi_lines_goes_to_ocr():
    lines = []
    for n in range(1, 6):
        lines += [f"{n}. Scanned copy of registration certificate number {n} issued by the department.", JUNK_LINE]
    assert convert(make_pdf("\n".join(lines)), "nit.pdf").pages[0].method == "pending"


def test_a_stray_junk_line_is_dropped_from_a_text_page():
    english = [f"{n}. The bidder shall submit the documents listed in clause {n} of this notice." for n in range(1, 12)]
    page = convert(make_pdf("\n".join(english[:5] + [JUNK_LINE] + english[5:])), "nit.pdf").pages[0]
    assert page.method == "text"
    assert "thLkVh" not in page.text and "clause 11" in page.text
