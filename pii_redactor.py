#!/usr/bin/env python3
"""
pii_redactor.py
================
A regex + heuristic PII redaction tool.

Detects and replaces personally identifiable information (PII) with
realistic, consistent fake substitutes. Designed to be run either as a
CLI ("read a text file, write a redacted text file") or imported as a
library (`redact_text`, `find_entities`) so it can be reused inside
other pipelines -- e.g. `redact_docx.py`, which needs the exact
character span of every entity so it can map redactions back onto the
original Word document's XML runs.

Approach
--------
This is a RULE-BASED / REGEX + HEURISTIC redactor (no ML / NER model),
chosen for three reasons: (1) it is fully deterministic and auditable
-- every match can be traced back to the exact rule that fired, which
matters for a compliance/legal document; (2) it needs no GPU/model
download and runs anywhere; (3) for the *structured* PII types (email,
phone, SSN, credit card, IP, pin-coded address) regexes give very high
precision and recall almost for free. The tradeoff is weaker recall on
*unstructured* PII such as full names, which do not follow a fixed
character pattern. To mitigate that, names/companies are detected with
a combination of:
  - "trigger phrase" heuristics (e.g. text immediately following
    "Contact Person:", "Managing Director", etc.)
  - a title-case sequence heuristic bounded by a stop-word list, tuned
    for this document's register (legal/financial English) -- OFF by
    default because it is a poor fit for text full of capitalized
    Defined Terms (see README)
  - a suffix gazetteer for organisations (Limited, LLP, Pvt Ltd, Bank,
    Trust, ...)

Matching is done on an IMMUTABLE copy of the input text: every regex
pass records (start, end) spans on the *original* string, and a
non-overlapping mask prevents a later, broader pass from re-matching
text that an earlier, more specific pass already claimed. This also
means callers who need exact character offsets (`find_entities`) get
offsets that are valid against the original text, which downstream
tools (such as `redact_docx.py`, mapping spans back onto separate XML
runs) rely on.

See README.md for a full discussion of false positives/negatives.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass, field
from typing import Callable

try:
    from faker import Faker
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        "This script requires the 'faker' package: "
        "pip install faker --break-system-packages"
    ) from exc

fake = Faker()
Faker.seed(42)

@dataclass
class Entity:
    label: str
    value: str
    start: int
    end: int


@dataclass
class RedactionResult:
    redacted_text: str
    entities: list[Entity] = field(default_factory=list)
    mapping: dict[str, str] = field(default_factory=dict)

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")

PHONE_RE = re.compile(
    r"(?<![\w@.])"
    r"(?:\+?\d{1,3}[-\s]*)?"
    r"(?:\(?\d{2,4}\)?[-\s]*){2,4}\d{3,4}"
    r"(?![\w@.])"
)

US_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")

CREDIT_CARD_RE = re.compile(r"\b(?:\d[ -]?){13,19}\b")

IPV4_RE = re.compile(
    r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"
)
IPV6_RE = re.compile(r"\b(?:[0-9A-Fa-f]{1,4}:){2,7}[0-9A-Fa-f]{1,4}\b")


PIN_CODE_RE = re.compile(r"(?<=[-\u2013\u2014])\s*\d{3}\s?\d{3}\b")

DOB_KEYWORDS = re.compile(r"\b(?:date of birth|dob|born on|born)\b", re.IGNORECASE)
DATE_RE = re.compile(
    r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
    r"|(?:January|February|March|April|May|June|July|August|September"
    r"|October|November|December)\s+\d{1,2},?\s+\d{4})\b"
)
YEAR_RANGE_RE = re.compile(r"^(?:19|20)\d{2}[-\u2013\u2014](?:19|20)\d{2}$")

def _ws(phrase: str) -> str:
    """Turn a literal phrase into a regex that tolerates a run of
    whitespace between its words (text reconstructed from separate docx
    runs can end up with extra spaces between words that were contiguous
    in the original document)."""
    return r"\s+".join(re.escape(w) for w in phrase.split())

_NAME_WORD = r"[A-Z][a-z'\-]+"

_STOP_LABELS = (
    r"Website|Email|E-mail|Tel|Telephone|SEBI|Registration|Investor"
    r"|Contact|Grievance|CIN|Fax|Address|No\.|Number|Signature|Date"
)

_TRIGGER_PHRASES = [
    "Contact Person", "Managing Director", "Chairman and Executive Director",
    "Chairman", "Chief Executive Officer", "CEO", "Chief Financial Officer", "CFO",
    "Company Secretary and Compliance Officer", "Company Secretary",
    "Whole-time Director", "Joint Managing Director",
    "Customer", "Agent", "Requester", "Reported by", "Assigned to",
    "Customer Name", "Full Name",
]
_TRIGGER_ALTERNATION = "|".join(_ws(p) for p in _TRIGGER_PHRASES)

NAME_TRIGGER_RE = re.compile(
    r"(?:" + _TRIGGER_ALTERNATION + r")\s*[:\*]*\s*"
    r"(?!(?:" + _STOP_LABELS + r")\b)"
    r"(" + _NAME_WORD + r"(?:\s+(?!(?:" + _STOP_LABELS + r")\b)" + _NAME_WORD + r"){0,3})",
)

ORG_SUFFIXES = (
    r"Limited|Ltd\.?|LLP|Pvt\.? Ltd\.?|Private Limited|Bank(?: Limited)?"
    r"|Trust|Inc\.?|Corp\.?|Company|Associates|& Co\.?"
)
ORG_RE = re.compile(
    r"\b([A-Z][\w&.'\-]*(?:\s+[A-Z][\w&.'\-]*){0,6}\s+(?:" + ORG_SUFFIXES + r"))\b"
)

TITLECASE_SEQ_RE = re.compile(r"\b([A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+){1,3})\b")

STOPWORD_PHRASES = {
    "red herring", "red herring prospectus", "book running", "book running lead",
    "lead managers", "equity shares", "equity share", "offer price", "price band",
    "floor price", "cap price", "bid amount", "draft red", "stock exchange",
    "stock exchanges", "companies act", "securities and", "exchange board",
    "designated stock", "designated stock exchange", "registrar of", "registrar of companies",
    "book building", "book building process", "anchor investor", "anchor investors",
    "qualified institutional", "institutional buyers", "non institutional",
    "retail individual", "individual investors", "general information",
    "material contracts", "risk factors", "offer document", "offer procedure",
    "capital structure", "financial statements", "summary financial",
    "corporate office", "registered office", "board of", "board of directors",
    "audit committee", "our company", "our board", "our management",
    "objects of", "objects of the", "net proceeds", "gross proceeds",
    "working days", "bid lot", "escrow account", "escrow accounts",
    "public offer", "public offer account", "designated date", "pricing date",
    "offer agreement", "share escrow", "syndicate members", "sponsor banks",
}

def _luhn_ok(digits: str) -> bool:
    nums = [int(d) for d in digits]
    checksum = 0
    parity = len(nums) % 2
    for i, d in enumerate(nums):
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


# --------------------------------------------------------------------------
# Fake value generators (kept consistent per unique original value)
# --------------------------------------------------------------------------

def _fake_generator(label: str) -> Callable[[], str]:
    return {
        "EMAIL": fake.email,
        "PHONE": lambda: "+91 " + fake.msisdn()[2:12],
        "SSN": fake.ssn,
        "CREDIT_CARD": fake.credit_card_number,
        "IP_ADDRESS": fake.ipv4,
        "DATE_OF_BIRTH": lambda: fake.date_of_birth().strftime("%B %d, %Y"),
        "PIN_CODE": lambda: "".join(c for c in fake.postcode() if c.isdigit()).rjust(6, "4")[:6],
        "PERSON_NAME": fake.name,
        "COMPANY": lambda: fake.company() + " Limited",
    }[label]


class _SpanMask:
    """Tracks which (start, end) character ranges of the source text have
    already been claimed by an earlier, higher-priority match, so a later
    pass can skip anything that overlaps."""

    def __init__(self):
        self._claimed: list[tuple[int, int]] = []

    def overlaps(self, start: int, end: int) -> bool:
        return any(start < e and s < end for s, e in self._claimed)

    def claim(self, start: int, end: int) -> None:
        self._claimed.append((start, end))


def find_entities(text: str, redact_generic_names: bool = True,
                   redact_companies: bool = True) -> list[Entity]:
    """Scan `text` and return every detected PII entity as an (label,
    value, start, end) record, with spans valid against the *original*
    `text`. Passes run in priority order (most specific/structured first);
    a `_SpanMask` prevents a later pass from re-claiming characters an
    earlier pass already matched.
    """
    mask = _SpanMask()
    entities: list[Entity] = []

    def add(label: str, s: int, e: int, value: str | None = None):
        if mask.overlaps(s, e):
            return
        mask.claim(s, e)
        entities.append(Entity(label, value if value is not None else text[s:e], s, e))

    for m in EMAIL_RE.finditer(text):
        add("EMAIL", m.start(), m.end())

    for m in IPV4_RE.finditer(text):
        add("IP_ADDRESS", m.start(), m.end())
    for m in IPV6_RE.finditer(text):
        add("IP_ADDRESS", m.start(), m.end())

    for m in US_SSN_RE.finditer(text):
        add("SSN", m.start(), m.end())

    for m in CREDIT_CARD_RE.finditer(text):
        raw = m.group(0)
        digits = re.sub(r"[ -]", "", raw)
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            add("CREDIT_CARD", m.start(), m.end())

    for m in DATE_RE.finditer(text):
        window = text[max(0, m.start() - 40):m.start()]
        if DOB_KEYWORDS.search(window):
            add("DATE_OF_BIRTH", m.start(), m.end())

    for m in PHONE_RE.finditer(text):
        candidate = m.group(0)
        digit_count = len(re.sub(r"\D", "", candidate))
        if digit_count < 8 or digit_count > 13:
            continue

        if not re.search(r"[+\-() ]", candidate):
            continue
        if YEAR_RANGE_RE.match(candidate):
            continue
        add("PHONE", m.start(), m.end())

    for m in PIN_CODE_RE.finditer(text):
        add("PIN_CODE", m.start(), m.end())

    for m in NAME_TRIGGER_RE.finditer(text):
        add("PERSON_NAME", m.start(1), m.end(1))

    if redact_companies:
        for m in ORG_RE.finditer(text):
            add("COMPANY", m.start(1), m.end(1))

    if redact_generic_names:
        for m in TITLECASE_SEQ_RE.finditer(text):
            candidate = m.group(1)
            if candidate.lower() in STOPWORD_PHRASES:
                continue
            add("PERSON_NAME", m.start(1), m.end(1))

    entities.sort(key=lambda e: e.start)
    return entities


def redact_text(text: str, redact_generic_names: bool = True,
                 redact_companies: bool = True) -> RedactionResult:
    entities = find_entities(text, redact_generic_names=redact_generic_names,
                              redact_companies=redact_companies)
    mapping: dict[str, str] = {}

    def get_fake(label: str, original: str) -> str:
        key = f"{label}:{original.strip().lower()}"
        if key not in mapping:
            mapping[key] = _fake_generator(label)()
        return mapping[key]

    out = []
    last = 0
    for e in entities:
        out.append(text[last:e.start])
        out.append(get_fake(e.label, e.value))
        last = e.end
    out.append(text[last:])

    return RedactionResult(redacted_text="".join(out), entities=entities, mapping=mapping)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", help="Path to input text file")
    ap.add_argument("-o", "--output", required=True, help="Path to write redacted text")
    ap.add_argument("--entities-json", help="Optional path to dump detected entities as JSON")
    ap.add_argument("--no-generic-names", action="store_true",
                     help="Disable the generic title-case name fallback (higher precision, lower recall)")
    ap.add_argument("--no-companies", action="store_true",
                     help="Do not redact company/organisation names")
    args = ap.parse_args()

    with open(args.input, encoding="utf-8") as f:
        text = f.read()

    result = redact_text(
        text,
        redact_generic_names=not args.no_generic_names,
        redact_companies=not args.no_companies,
    )

    with open(args.output, "w", encoding="utf-8") as f:
        f.write(result.redacted_text)

    print(f"Redacted {len(result.entities)} entities -> {args.output}")

    if args.entities_json:
        with open(args.entities_json, "w", encoding="utf-8") as f:
            json.dump(
                [{"label": e.label, "value": e.value, "start": e.start, "end": e.end}
                 for e in result.entities],
                f, indent=2, ensure_ascii=False,
            )


if __name__ == "__main__":
    main()
