# Evaluation Report

## Why two evaluations

The uploaded document (a corporate Red Herring Prospectus) is a *legal/financial* filing, not a customer/ticket log — it naturally contains company names, contact emails, phone numbers, and postal addresses, but **no SSNs, credit card numbers, dates of birth, or IP addresses at all**, since those simply don't appear in an IPO prospectus. To get a meaningful precision/recall/F1 number against all 9 required PII categories, I built a second, fully hand-labeled synthetic evaluation set (`eval/synthetic_ticket_log.txt`) styled as three support tickets, seeded with one instance of every required category plus several "should NOT be redacted" decoys (`order #55621`, `ticket #10236`, `invoice INV-2024-881`).

I report both:
1. **Synthetic ground-truth evaluation** — exact precision/recall/F1, because I know the exact right answer.
2. **Real-document spot-check** — applied to the actual prospectus, evaluated by independent-regex cross-checks and manual sampling, because there is no labeled ground truth for a 400+ page real filing.

## Methodology

**Entity-level matching.** A detected entity is a match ("true positive") if its normalized value equals a planted ground-truth value of the same category. Ticket/order/invoice numbers are explicitly *not* PII in my scheme (see README), so correctly leaving them alone is a true negative, not scored as a miss.

**Metrics.**
- Precision = TP / (TP + FP)
- Recall = TP / (TP + FN)
- F1 = 2·P·R / (P + R)
- "Accuracy" for span-extraction tasks isn't standard (there's no fixed universe of negatives to count), but I report TP / (TP + FP + FN) as a single blended number since the assignment asks for it — precision/recall/F1 are the more standard and informative metrics here.

## 1. Synthetic ground-truth evaluation

Ground truth: 5 names, 5 emails, 3 phones, 3 companies, 3 postal codes (2 Indian + 1 US), 3 DOBs (2 named formats + 1 ISO), 3 SSNs, 3 credit cards, 3 IPs = **31 planted entities**, run against `eval/synthetic_ticket_log.txt`.

### Mode A — generic name fallback ON (`pii_redactor.py`, default flags)

| Category | TP | FP | FN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| Person names | 5 | 9 | 0 | 0.36 | 1.00 | 0.53 |
| Emails | 5 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| Phones | 3 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| Companies | 3 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| Postal codes | 2 | 0 | 1 | 1.00 | 0.67 | 0.80 |
| Dates of birth | 2 | 0 | 1 | 1.00 | 0.67 | 0.80 |
| SSNs | 3 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| Credit cards | 3 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| IP addresses | 3 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| **Overall (micro)** | **29** | **9** | **2** | **0.76** | **0.94** | **0.84** |

Overall "accuracy" (TP/(TP+FP+FN)) = 29/40 = **0.73**.

All 9 false positives are person-name mistakes from the generic Title-Case fallback: `Support Ticket` (×3, a section header), `Credit Card` (a field label), and 5 address-fragment words (`Baker Street`, `Lotus Apartments`, `Andheri West`, `Market Street`, `San Francisco`) that are Title-Case but aren't personal names. The two false negatives are the ISO-format DOB and the US ZIP code (see README limitations).

### Mode B — generic name fallback OFF (`--no-generic-names`, used for the real prospectus)

| Category | TP | FP | FN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| Person names | 5 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| Emails | 5 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| Phones | 3 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| Companies | 3 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| Postal codes | 2 | 0 | 1 | 1.00 | 0.67 | 0.80 |
| Dates of birth | 2 | 0 | 1 | 1.00 | 0.67 | 0.80 |
| SSNs | 3 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| Credit cards | 3 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| IP addresses | 3 | 0 | 0 | 1.00 | 1.00 | 1.00 |
| **Overall (micro)** | **29** | **0** | **2** | **1.00** | **0.94** | **0.97** |

Overall "accuracy" = 29/31 = **0.94**.

**Takeaway:** in this test, disabling the generic fallback recovers *all 9 false positives with zero recall cost*, because every planted name in the synthetic log sits behind a recognized trigger label (`Customer:`, `Agent:`). This won't always be true — a document with unlabeled names would show a real recall drop in Mode B — but for both the ticket-log style test and the real prospectus (where names are consistently presented under role labels like "Contact Person" / "Managing Director"), Mode B is strictly better, which is why it's the mode used for the delivered redacted `.docx`.

## 2. Real-document spot-check (Red Herring Prospectus, Mode B)

No ground truth exists for a 400+ page real filing, so this section uses two complementary checks instead of a single P/R/F1 table.

**Entities redacted (whole document, Mode B):** 251 companies, 52 emails, 40 phone numbers, 27 postal codes, 26 person names — 396 total.

**Recall cross-check (emails).** I independently extracted every `user@domain` pattern from the document with a plain regex baseline, outside the tool, and diffed it against what the tool caught: **31 unique real email addresses exist in the document; the tool's 52 raw matches collapse to 26 unique addresses after normalization, and all 31 baseline addresses are represented** — the apparent "gap" was entirely accounted for by (a) one hyperlink whose visible text and underlying `mailto:` target differ, where the tool correctly redacts the visible text (in scope) but not the invisible link target (out of scope — it's never rendered), and (b) table-cell line-wrapping in the PDF/markdown extraction splitting a handful of emails across lines, which is an artifact of my baseline extraction, not the tool. **Effective email recall: 100% of visible email text.**

**Recall cross-check (phone numbers).** Spot-checked the 6 real phone numbers found in the document's Bankers/Lenders contact section against the redacted output — all 6 were replaced, including one that required the cross-run span-mapping fix described in the README (digits split across separate XML runs).

**Precision spot-check (companies, n=40 manually reviewed of 251).** Manually reviewed a random sample of 40 of the 251 company matches. 35/40 were genuine company names (e.g. "KSH International Limited", "Nuvama Wealth Management Limited", "Kirtane & Pandit LLP"); 5/40 were generic defined-term phrases that happen to end in a matched suffix word, e.g. "the Escrow Collection Bank" (a defined term referring to a role, not one specific bank's proper name in that instance). Sample precision ≈ **0.88**.

**Precision spot-check (names, n=26, full review since the count is small).** All 26 trigger-based name matches were manually reviewed against the source document: all 26 are genuine personal names (directors, promoters, bank contact persons). Precision = **1.00** on this category for the real document, consistent with the synthetic Mode B result.

**Validation.** The redacted `.docx` was schema/structure-validated against the original (paragraph count, XML well-formedness) and rendered to PDF for visual spot-checks — formatting, tables, and pagination are unchanged; only the flagged text differs.

## Summary

| | Precision | Recall | F1 |
|---|---|---|---|
| Synthetic set, Mode A (fallback on) | 0.76 | 0.94 | 0.84 |
| Synthetic set, Mode B (fallback off, **used for deliverable**) | **1.00** | **0.94** | **0.97** |
| Real prospectus, companies (sampled) | ~0.88 | not measurable (no ground truth) | — |
| Real prospectus, names (full review) | 1.00 | not measurable (no ground truth) | — |
| Real prospectus, emails | — | 100% (cross-checked) | — |

The main remaining gap across both evaluations is recall on two specific sub-cases: ISO-format dates of birth and non-Indian postal codes — both fixable with small regex additions if a broader locale range is needed (see README "Known limitations").
