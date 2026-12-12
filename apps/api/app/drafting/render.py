"""Turning a draft (markup, see app/drafting/templates.py) into a PDF ready to upload, or a Word file to edit.

The PDF has the company letterhead on top when the library holds a "Letterhead" image, and the signature and seal
images in the signatory block when it holds "Signature" and "Company seal" images.
"""

import html
import io
import re
from dataclasses import dataclass, field

import pymupdf
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.shared import Mm, Pt

from app.drafting.fill import BLANK, indian_amount


@dataclass
class Images:
    letterhead: bytes | None = None
    signature: bytes | None = None
    seal: bytes | None = None


@dataclass
class Block:
    kind: str  # h1 | h2 | p | table | signature | turnover
    text: str = ""
    rows: list[list[str]] = field(default_factory=list)


def parse(body: str) -> list[Block]:
    blocks: list[Block] = []
    paragraph: list[str] = []
    table: list[list[str]] = []

    def flush() -> None:
        if paragraph:
            blocks.append(Block("p", "\n".join(paragraph)))
            paragraph.clear()
        if table:
            blocks.append(Block("table", rows=[r[:] for r in table]))
            table.clear()

    for raw in body.replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|") and len(stripped) > 1:
            if paragraph:
                blocks.append(Block("p", "\n".join(paragraph)))
                paragraph.clear()
            cells = [c.strip() for c in stripped[1:-1].split("|")]
            if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):  # skip a markdown separator row
                table.append(cells)
            continue
        if table:
            blocks.append(Block("table", rows=[r[:] for r in table]))
            table.clear()
        if not stripped:
            flush()
        elif stripped in ("[[signature]]", "[[turnover_table]]"):
            flush()
            blocks.append(Block("signature" if "signature" in stripped else "turnover"))
        elif stripped.startswith("## "):
            flush()
            blocks.append(Block("h2", stripped[3:].strip()))
        elif stripped.startswith("# "):
            flush()
            blocks.append(Block("h1", stripped[2:].strip()))
        else:
            paragraph.append(stripped)
    flush()
    return blocks


def turnover_rows(turnover: list[dict]) -> list[list[str]]:
    rows = [["Financial year", "Turnover (Rs.)"]]
    amounts = []
    for row in sorted(turnover or [], key=lambda r: r.get("year", ""), reverse=True)[:5]:
        rows.append([row.get("year", ""), indian_amount(row.get("amount_inr")) or ""])
        try:
            amounts.append(float(row.get("amount_inr")))
        except (TypeError, ValueError):
            pass
    if len(rows) == 1:
        rows += [[BLANK, BLANK], [BLANK, BLANK], [BLANK, BLANK]]
    elif len(amounts) > 1:
        rows.append([f"Average of {len(amounts)} years", indian_amount(round(sum(amounts) / len(amounts), 2)) or ""])
    return rows


def signature_lines(ctx: dict) -> tuple[str, list[str]]:
    company = ctx.get("company.legal_name") or BLANK
    lines = [ctx.get("signatory.name") or "(Name of the authorised signatory)", ctx.get("signatory.designation") or "(Designation)"]
    lines += [f"Date: {ctx.get('today') or BLANK}", f"Place: {ctx.get('place') or BLANK}"]
    return f"For {company}", lines


# --- PDF -----------------------------------------------------------------------------------------

_CSS = """
* { font-family: sans-serif; }
body { font-size: 10.5pt; line-height: 1.45; color: #111; }
h1 { font-size: 13.5pt; text-align: center; margin: 4pt 0 12pt 0; font-weight: bold; }
h2 { font-size: 11.5pt; margin: 10pt 0 6pt 0; font-weight: bold; }
p { margin: 0 0 9pt 0; text-align: justify; }
table { border-collapse: collapse; width: 100%; margin: 4pt 0 12pt 0; }
td, th { border: 0.6pt solid #555; padding: 3pt 5pt; vertical-align: top; font-size: 10pt; }
th { background-color: #eeeeee; font-weight: bold; text-align: left; }
.sig { margin-top: 18pt; }
.sig p { margin: 0 0 2pt 0; text-align: left; }
.letterhead { margin-bottom: 10pt; }
.blank { background-color: #fff176; }
table.review td { border: 1pt solid #b45309; background-color: #fffbeb; font-size: 9.5pt; padding: 5pt 7pt; }
"""


def _cell(text: str) -> str:
    """Escaped text; blanks still to fill are highlighted for the person reviewing."""
    return html.escape(text).replace("\n", "<br/>").replace(BLANK, f'<span class="blank">{BLANK}</span>')


def _review_html(review: list[str]) -> str:
    lines = "".join(f"<br/>&#8226; {html.escape(line)}" for line in review)
    return f'<table class="review"><tr><td><b>Before submitting</b>{lines}</td></tr></table>'


def to_html(blocks: list[Block], ctx: dict, turnover: list[dict], images: Images | None = None, letterhead: bool = True,
            review: list[str] | None = None) -> str:
    images = images or Images()
    parts: list[str] = []
    if review:
        parts.append(_review_html(review))
    if letterhead and images.letterhead:
        parts.append('<div class="letterhead"><img src="letterhead" width="495"/></div>')
    for block in blocks:
        if block.kind == "h1":
            parts.append(f"<h1>{_cell(block.text)}</h1>")
        elif block.kind == "h2":
            parts.append(f"<h2>{_cell(block.text)}</h2>")
        elif block.kind == "p":
            parts.append(f"<p>{_cell(block.text)}</p>")
        elif block.kind in ("table", "turnover"):
            rows = block.rows if block.kind == "table" else turnover_rows(turnover)
            out = ["<table>"]
            for i, row in enumerate(rows):
                tag = "th" if i == 0 else "td"
                out.append("<tr>" + "".join(f"<{tag}>{_cell(c)}</{tag}>" for c in row) + "</tr>")
            out.append("</table>")
            parts.append("".join(out))
        elif block.kind == "signature":
            head, lines = signature_lines(ctx)
            sig = ['<div class="sig">', f"<p><b>{_cell(head)}</b></p>"]
            pics = []
            if images.signature:
                pics.append('<img src="signature" height="42"/>')
            if images.seal:
                pics.append('<img src="seal" height="58"/>')
            sig.append(f"<p>{'&#160;&#160;'.join(pics) if pics else '<br/><br/>'}</p>")
            sig.append("<p>(Signature of the authorised signatory with seal)</p>")
            sig += [f"<p>{_cell(line)}</p>" for line in lines]
            sig.append("</div>")
            parts.append("".join(sig))
    return f"<html><body>{''.join(parts)}</body></html>"


def to_pdf(blocks: list[Block], ctx: dict, turnover: list[dict], images: Images | None = None, letterhead: bool = True,
           review: list[str] | None = None) -> bytes:
    images = images or Images()
    archive = pymupdf.Archive()
    for name in ("letterhead", "signature", "seal"):
        data = getattr(images, name)
        if data:
            archive.add(data, name)
    story = pymupdf.Story(html=to_html(blocks, ctx, turnover, images, letterhead, review), user_css=_CSS, archive=archive)
    buffer = io.BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    page = pymupdf.paper_rect("a4")
    area = page + (50, 46, -50, -46)
    more = True
    pages = 0
    while more and pages < 40:
        device = writer.begin_page(page)
        more, _ = story.place(area)
        story.draw(device)
        writer.end_page()
        pages += 1
    writer.close()
    return buffer.getvalue()


# --- Word ----------------------------------------------------------------------------------------


def _picture(run_parent, data: bytes, width_mm: float | None = None, height_mm: float | None = None) -> None:
    try:
        run_parent.add_run().add_picture(io.BytesIO(data), width=Mm(width_mm) if width_mm else None,
                                         height=Mm(height_mm) if height_mm else None)
    except Exception:  # an image Word can't take (e.g. WEBP) is left out rather than failing the file
        pass


def _add_text(paragraph, text: str, bold: bool = False) -> None:
    """Runs for the text; each blank still to fill is its own run, highlighted for the reviewer."""
    pieces = text.split(BLANK)
    for i, piece in enumerate(pieces):
        if piece:
            paragraph.add_run(piece).bold = bold
        if i < len(pieces) - 1:
            run = paragraph.add_run(BLANK)
            run.bold = bold
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW


def _review_docx(doc, review: list[str]) -> None:
    box = doc.add_table(rows=1, cols=1)
    box.style = "Table Grid"
    cell = box.cell(0, 0)
    cell.paragraphs[0].add_run("Before submitting").bold = True
    for line in review:
        cell.add_paragraph(f"\u2022 {line}")
    doc.add_paragraph()


def to_docx(blocks: list[Block], ctx: dict, turnover: list[dict], images: Images | None = None, letterhead: bool = True,
            review: list[str] | None = None) -> bytes:
    images = images or Images()
    doc = Document()
    section = doc.sections[0]
    section.page_height, section.page_width = Mm(297), Mm(210)
    section.left_margin = section.right_margin = Mm(18)
    section.top_margin = section.bottom_margin = Mm(16)
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)
    if review:
        _review_docx(doc, review)
    if letterhead and images.letterhead:
        _picture(doc.add_paragraph(), images.letterhead, width_mm=174)
    for block in blocks:
        if block.kind == "h1":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run(block.text)
            run.bold, run.font.size = True, Pt(13.5)
        elif block.kind == "h2":
            run = doc.add_paragraph().add_run(block.text)
            run.bold, run.font.size = True, Pt(11.5)
        elif block.kind == "p":
            p = doc.add_paragraph()
            for i, line in enumerate(block.text.split("\n")):
                if i:
                    p.add_run().add_break()
                _add_text(p, line)
        elif block.kind in ("table", "turnover"):
            rows = block.rows if block.kind == "table" else turnover_rows(turnover)
            width = max(len(r) for r in rows)
            table = doc.add_table(rows=len(rows), cols=width)
            table.style = "Table Grid"
            for r, row in enumerate(rows):
                for c in range(width):
                    cell = table.cell(r, c)
                    _add_text(cell.paragraphs[0], row[c] if c < len(row) else "", bold=r == 0)
            doc.add_paragraph()
        elif block.kind == "signature":
            head, lines = signature_lines(ctx)
            doc.add_paragraph().add_run(head).bold = True
            pics = doc.add_paragraph()
            if images.signature:
                _picture(pics, images.signature, height_mm=15)
            if images.seal:
                pics.add_run("   ")
                _picture(pics, images.seal, height_mm=20)
            doc.add_paragraph("(Signature of the authorised signatory with seal)")
            for line in lines:
                doc.add_paragraph(line)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def safe_filename(title: str, extension: str) -> str:
    name = re.sub(r"[^A-Za-z0-9 ._()-]+", "", title).strip()[:80] or "document"
    return f"{name}.{extension}"
