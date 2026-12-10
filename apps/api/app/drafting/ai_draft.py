"""Claude fills in a form from a tender (an annexure, appendix or format) for the bidding company.

Without AI, the form is copied from the tender and its "Label : ____" lines are filled by rules (fill.fill_form_text).
"""

import json

from pydantic import BaseModel

from app.ai.client import structured

SYSTEM = """You prepare bid documents for an Indian company bidding in government tenders. You are given one form \
copied from a tender document (an annexure, appendix, proforma or format; the text may come from OCR), the \
company's details and the tender's details as JSON.

Write the form out completely, filled in for this company:
- Keep the form's own title, wording, numbering, tables and order. Do not summarise, shorten or reword it, and do \
not add clauses it doesn't have.
- Fill every field you can from the JSON: the bidder's name, address, registrations, contacts, bank details, \
signatory, the tender's reference, title and authority, today's date and place.
- Where the form asks for something the JSON doesn't give (an experience list, prices, a stamp paper number, a \
choice the bidder must make), leave exactly ______________________ there. Never invent facts, numbers or names.
- Write "I/We" statements in the company's name. Keep instructions meant for the bidder ("to be submitted on \
letterhead") out of the filled form.

Markup for `body`: "# " for the title, "## " for subheadings; a blank line between paragraphs (single line breaks \
are kept); tables as rows of "| cell | cell |" with the header row first; put the line [[signature]] where the \
signatory signs (it prints the company name, signature, name, designation, date and place, so don't repeat those \
around it).

`missing`: short names of the fields you had to leave blank."""


class AiFilledForm(BaseModel):
    title: str
    body: str
    missing: list[str]


async def fill_form_with_ai(form_title: str, form_text: str, ctx: dict[str, str | None]) -> AiFilledForm:
    known = {k: v for k, v in ctx.items() if v not in (None, "")}
    content = [
        {"type": "text", "text": f"<form title={json.dumps(form_title)}>\n{form_text}\n</form>"},
        {"type": "text", "text": f"<details>\n{json.dumps(known, ensure_ascii=False, indent=1)}\n</details>\n\nFill in this form."},
    ]
    return await structured(SYSTEM, content, AiFilledForm)
