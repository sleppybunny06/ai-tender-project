"""Keeping the company's PAN and bank account numbers out of everything sent to Claude.

Every request goes through `sanitize` (app/ai/client.py: `structured`, and the chat loop) before it leaves:

1. Known values are replaced by opaque tokens: the company's PAN, GSTIN (it contains the PAN) and bank account
   numbers, from the profile, its directors and the facts read from its documents. Matching ignores case and the
   spaces, dashes, dots and slashes people and OCR put inside numbers ("AAAPL 1234 C", "5040-6627-371").
2. Values of the same shape that aren't the company's (another party's PAN or GSTIN, an account number written
   after "A/c No.") are replaced by REDACTED tokens.
3. The sanitised request is checked again; if any known value or PAN-shaped text is still there, or the request
   holds content that can't be checked (an image or a PDF), nothing is sent: the caller gets an AiError.

The model may write a company token where a value belongs; `resolve` puts the real value back locally, in the
answer, so documents still print it. A REDACTED token can't be resolved and becomes a blank for a person.

Two operations read the company's own documents in order to find these numbers (`RAW_OPERATIONS`); they are sent
as the document shows them. Nothing else is exempt.
"""

import re
from dataclasses import dataclass, field

PAN_TOKEN = "[[COMPANY_PAN]]"
GSTIN_TOKEN = "[[COMPANY_GSTIN]]"
ACCOUNT_TOKEN = "[[COMPANY_BANK_ACCOUNT]]"
OTHER_PAN = "[[REDACTED_PAN]]"
OTHER_GSTIN = "[[REDACTED_GSTIN]]"
OTHER_ACCOUNT = "[[REDACTED_BANK_ACCOUNT]]"
TOKENS = (PAN_TOKEN, GSTIN_TOKEN, ACCOUNT_TOKEN, OTHER_PAN, OTHER_GSTIN, OTHER_ACCOUNT)

# Operations whose job is to read these numbers off the company's own documents (a PAN card, a cancelled cheque,
# a director list). Their requests are sent unsanitised; their answers are validated and stored locally.
RAW_OPERATIONS = frozenset({"library_reading", "library_lists"})

_SEP = r"[\s\-./]*"  # what may sit between the characters of a number as written or OCR'd
_EDGE_L, _EDGE_R = r"(?<![A-Za-z0-9])", r"(?![A-Za-z0-9])"
# A PAN: 5 letters (the 4th is the holder type), 4 digits, 1 letter; spacing between the groups tolerated.
PAN_SHAPE = re.compile(_EDGE_L + r"[A-Z]{3}[ABCFGHLJPT][A-Z]" + _SEP + r"\d{4}" + _SEP + r"[A-Z]" + _EDGE_R, re.I)
GSTIN_SHAPE = re.compile(_EDGE_L + r"\d{2}" + _SEP + r"[A-Z]{5}" + _SEP + r"\d{4}" + _SEP + r"[A-Z][1-9A-Z]Z[0-9A-Z]" + _EDGE_R, re.I)
# An account number written after its label: "A/c No. 5040 6627 371", "Account Number: 50406627371".
ACCOUNT_AFTER_LABEL = re.compile(
    r"(?P<label>\b(?:a\s*/\s*c|acc(?:oun)?t|acct|account)\.?\s*(?:no|number|num|#)?\.?\s*[:\-]?\s*)"
    r"(?P<number>\d(?:[\s\-]?\d){7,19})(?!\d)", re.I)
MIN_SECRET = 6  # shorter "account numbers" would match ordinary figures


class PrivacyError(Exception):
    """The request could not be made safe, so it was not sent (the AI client raises it as an AiError)."""


def _squash(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", text).upper()


def _flexible(value: str) -> re.Pattern[str] | None:
    chars = _squash(value)
    if len(chars) < MIN_SECRET:
        return None
    return re.compile(_SEP.join(re.escape(c) for c in chars), re.I)


@dataclass
class Redactor:
    """The company's own identifiers (first of each list: the profile's, used to resolve tokens)."""

    pans: list[str] = field(default_factory=list)
    gstins: list[str] = field(default_factory=list)
    accounts: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        def clean(values):
            out = []
            for v in values:
                s = _squash(str(v or ""))
                if len(s) >= MIN_SECRET and s not in out:
                    out.append(s)
            return out

        self.pans, self.gstins, self.accounts = clean(self.pans), clean(self.gstins), clean(self.accounts)
        known = [(g, GSTIN_TOKEN) for g in self.gstins] + [(p, PAN_TOKEN) for p in self.pans] + [(a, ACCOUNT_TOKEN) for a in self.accounts]
        known.sort(key=lambda kv: -len(kv[0]))  # a GSTIN before the PAN inside it
        self._known = [(pattern, token) for value, token in known if (pattern := _flexible(value))]

    # --- outbound ---------------------------------------------------------------------------------

    def redact(self, text: str) -> str:
        if not text:
            return text
        for pattern, token in self._known:
            text = pattern.sub(token, text)
        text = GSTIN_SHAPE.sub(lambda m: GSTIN_TOKEN if _squash(m.group(0))[2:12] in self.pans else OTHER_GSTIN, text)
        text = PAN_SHAPE.sub(lambda m: PAN_TOKEN if _squash(m.group(0)) in self.pans else OTHER_PAN, text)
        return ACCOUNT_AFTER_LABEL.sub(lambda m: m.group("label") + OTHER_ACCOUNT, text)

    def leaks(self, text: str) -> list[str]:
        """What is still in text that must not be sent ([] when it is safe)."""
        squashed = _squash(text)
        found = [kind for kind, values in (("PAN", self.pans), ("GSTIN", self.gstins), ("bank account", self.accounts))
                 if any(v in squashed for v in values)]
        if PAN_SHAPE.search(text) or GSTIN_SHAPE.search(text):
            found.append("PAN-shaped text")
        return found

    # --- inbound ----------------------------------------------------------------------------------

    def resolve(self, text: str, blank: str) -> str:
        """Company tokens back to the real values (local only); tokens nothing can resolve become `blank`."""
        if "[[" not in text:
            return text
        values = {PAN_TOKEN: self.pans[:1], GSTIN_TOKEN: self.gstins[:1], ACCOUNT_TOKEN: self.accounts[:1]}
        for token in TOKENS:
            if token in text:
                real = values.get(token) or []
                text = text.replace(token, real[0] if real else blank)
        return text


def sanitize_text(redactor: Redactor, text: str) -> str:
    safe = redactor.redact(text)
    if problems := redactor.leaks(safe):
        raise PrivacyError(f"not sent to Claude: could not remove {', '.join(problems)} from the request")
    return safe


def sanitize_content(redactor: Redactor, content):
    """A message's content (a string or a list of blocks) with every text sanitised. Content that can't be checked
    (images, PDFs, unknown block types) stops the request."""
    if isinstance(content, str):
        return sanitize_text(redactor, content)
    out = []
    for block in content:
        if not isinstance(block, dict):
            block = block.model_dump(exclude_none=True) if hasattr(block, "model_dump") else dict(vars(block))
        kind = block.get("type")
        if kind == "text":
            out.append({**block, "text": sanitize_text(redactor, block.get("text", ""))})
        elif kind == "tool_result":
            inner = block.get("content", "")
            out.append({**block, "content": sanitize_content(redactor, inner) if inner else inner})
        elif kind == "tool_use":
            import json

            safe_input = json.loads(sanitize_text(redactor, json.dumps(block.get("input") or {}, ensure_ascii=False)))
            out.append({**block, "input": safe_input})
        elif kind in ("thinking", "redacted_thinking"):
            if kind == "thinking" and redactor.leaks(block.get("thinking", "")):
                raise PrivacyError("not sent to Claude: an earlier answer repeats a protected number")
            out.append(block)
        else:
            raise PrivacyError(f"not sent to Claude: {kind or 'unknown'} content can't be checked for protected numbers")
    return out


def sanitize_messages(redactor: Redactor, messages: list[dict]) -> list[dict]:
    return [{**m, "content": sanitize_content(redactor, m["content"])} for m in messages]


def resolve_value(redactor: Redactor, value, blank: str):
    """Tokens resolved in every string of a JSON-like value (a parsed answer)."""
    if isinstance(value, str):
        return redactor.resolve(value, blank)
    if isinstance(value, list):
        return [resolve_value(redactor, v, blank) for v in value]
    if isinstance(value, dict):
        return {k: resolve_value(redactor, v, blank) for k, v in value.items()}
    return value


async def load_redactor(session, company_id) -> Redactor:
    """The company's identifiers: the profile's first, then its directors' PANs and what its documents state."""
    from sqlalchemy import select

    from app.models import CompanyProfile, LibraryDocument

    if company_id is None:
        return Redactor()
    profile = await session.scalar(select(CompanyProfile).where(CompanyProfile.company_id == company_id))
    pans = [profile.pan] if profile and profile.pan else []
    gstins = [profile.gstin] if profile and profile.gstin else []
    accounts = [profile.bank_account_number] if profile and profile.bank_account_number else []
    for d in (profile.directors if profile else None) or []:
        if isinstance(d, dict) and d.get("pan"):
            pans.append(d["pan"])
    docs = await session.scalars(select(LibraryDocument).where(LibraryDocument.company_id == company_id))
    for doc in docs:
        for f in (doc.facts or {}).get("items", []):
            key, value = f.get("key"), f.get("value")
            if not value:
                continue
            if key == "pan":
                pans.append(value)
            elif key == "gstin":
                gstins.append(value)
            elif key == "bank_account_number":
                accounts.append(value)
    for g in list(gstins):  # the PAN inside each GSTIN is the company's too
        if len(_squash(g)) == 15:
            pans.append(_squash(g)[2:12])
    return Redactor(pans=pans, gstins=gstins, accounts=accounts)
