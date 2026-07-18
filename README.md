# PII Redaction Tool — README

## Quick start

```bash
git clone <your-repo-url>
cd pii-redaction-tool
pip install -r requirements.txt   # just faker

# Redact a plain text file:
python3 pii_redactor.py eval/synthetic_ticket_log.txt -o redacted.txt --entities-json entities.json

# Redact a .docx (preserves formatting/tables/pagination):
./redact_docx_pipeline.sh examples/Red_Herring_Prospectus.docx examples/Red_Herring_Prospectus_REDACTED.docx --no-generic-names
```

## Results at a glance

Full methodology and category-by-category breakdown in [`evaluation_report.md`](evaluation_report.md).

| | Precision | Recall | F1 |
|---|---|---|---|
| Synthetic ticket-log ground truth (mode used for the deliverable) | **1.00** | **0.94** | **0.97** |
| Real prospectus — emails (recall cross-checked independently) | — | 100% | — |
| Real prospectus — names (manually reviewed, n=26) | 1.00 | not measurable (no ground truth) | — |
| Real prospectus — companies (manually sampled, n=40/251) | ~0.88 | not measurable (no ground truth) | — |

## What's here

| File | Purpose |
|---|---|
| `pii_redactor.py` | Core detection + redaction library and CLI. Works on plain text. |
| `redact_docx.py` | Applies `pii_redactor` to a Word document's internal XML, preserving all formatting, tables, and pagination. |
| `merge_runs.py` | Coalesces adjacent identically-formatted `<w:t>` runs before redaction, so PII split across runs by Word is still matchable. |
| `redact_docx_pipeline.sh` | One-command wrapper: unpack → merge runs → redact → repack. |
| `examples/Red_Herring_Prospectus_REDACTED.docx` | The deliverable: the uploaded prospectus with PII replaced by fake values. |
| `evaluation_report.md` | Methodology + precision/recall/F1/accuracy numbers. |
| `eval/synthetic_ticket_log.txt` | A hand-built, fully-labeled sample ("ground truth") used to score the tool, since the real prospectus doesn't naturally contain every required PII type (no SSNs, credit cards, DOBs, or IPs — it's a corporate/legal filing, not a customer database). |


## Approach: regex + heuristics, not an NER model

I chose a **rule-based (regex + heuristic) redactor** over a machine-learning NER model for three reasons:

1. **Auditability.** Every redaction traces back to one named rule (an email regex, a "Contact Person:" trigger, a Luhn-validated card number, ...). For a compliance-adjacent task like this, being able to say *exactly* why something was or wasn't redacted matters more than a marginal recall bump from a black-box model.
2. **No dependencies / no GPU.** It runs anywhere Python does, in milliseconds, with only `faker` installed for generating realistic replacement values.
3. **Structured PII is naturally regex-friendly.** Emails, phone numbers, SSNs, credit cards (Luhn-checked), and IP addresses have fixed shapes — regex gets these to near-perfect precision and recall basically for free. This is where a heavier NER model would have offered the least additional value.

The known weak spot of this approach is **unstructured PII — full names** — which don't have a fixed character pattern. I mitigate this with two layers, and expose the tradeoff as a flag rather than hiding it:

- **Trigger-phrase detection (default, always on).** Looks for a name immediately following a role/field label — `Contact Person:`, `Managing Director`, `Customer:`, `Agent:`, etc. High precision, but only catches names that are actually labeled that way.
- **Generic Title-Case fallback (`--no-generic-names` to disable).** Flags any 2–4 word Title-Case sequence not on a stop-list as a possible name. This catches unlabeled names, but on a document dense with capitalized legal Defined Terms ("Book Running Lead Managers", "Escrow Collection Bank") it produces a lot of false positives. **I left it OFF for the actual prospectus redaction** (see evaluation report) and ON only for the ticket-log-style synthetic test, where it performs much better because there's no dense legal boilerplate to confuse it with.

Company names are matched via an organisation-suffix gazetteer (`Limited`, `LLP`, `Pvt Ltd`, `Bank`, `Trust`, `Inc`, ...). Physical addresses are handled narrowly: I only redact the **postal/PIN code** portion, matched via the `<City> – <PIN>` idiom common in Indian addresses. I did **not** attempt full street-address NER — see "Known limitations" below.

## Design choice: what counts as PII to redact

Per the assignment's own example ("Order"/"Ticket" numbers should generally *not* be redacted unless you say so explicitly) — here is what I chose to treat as sensitive vs. not, explicitly:

- **Redacted:** full names, emails, phone numbers, company names, PIN/postal codes, SSNs, credit card numbers, dates of birth, IP addresses.
- **Not redacted:** ticket/order/invoice reference numbers, CINs, SEBI registration numbers, generic monetary figures, page/section numbers, and — deliberately — **website domains/URLs** (e.g. `www.kshinternational.com`). URLs weren't in the assignment's required list, and treating every domain-looking string as PII would have produced a lot of noise; this is called out as a limitation rather than silently handled.

## How the docx redaction works (technical note)

Word documents split visible text into many small `<w:t>` XML runs, one per distinct formatting span — a bold field label and the plain value after it are usually *separate* runs, and even a single phone number can be split into several runs (`"20"`, `" "`, `"6606"`, `" "`, `"4494"`, one per hyperlink-style fragment). A naive per-run regex pass misses anything split this way.

`redact_docx.py` (orchestrated by `redact_docx_pipeline.sh`) handles this by:
1. `merge_runs.py` first coalesces adjacent runs that share identical formatting, reducing (but not eliminating) how fragmented the text is,
2. Concatenating every remaining `<w:t>` node's text into one long string (preserving exact node boundaries),
3. Running detection once on that full string so multi-run entities are found correctly,
4. Mapping each detected span back onto the specific run(s) it falls in — writing the fake value into the first run and blanking the rest — so only the text changes, not the surrounding XML/formatting.

The resulting document was validated (via a Word-schema round-trip and PDF render) to have identical paragraph structure to the original.

## Known false positives / false negatives

**False positives (generic-name mode only):** legal defined-term pairs that happen to be Title-Case get flagged as names — e.g. "Credit Card", "Support Ticket", street/building names like "Baker Street" or "Lotus Apartments" mistaken for surnames. This is why generic-name mode is off by default for legal/financial text (see evaluation report — precision on the synthetic test drops from **1.00 → 0.76** when it's enabled, for a **0%** recall gain in that specific test since the trigger-phrase pass already caught every name).

**False negatives:**
- ISO-format dates of birth (`1979-11-02`) aren't matched — only `MM/DD/YYYY` and `Month DD, YYYY` are.
- Non-Indian postal codes (e.g. US ZIPs `CA 94105`) aren't matched — the PIN-code detector is deliberately narrow (dash-prefixed 6-digit groups) to avoid false-flagging the many 6-digit financial figures in the prospectus; this trade-off costs recall on non-Indian addresses.
- Street/building-line address text (as opposed to the PIN code) is only redacted when it happens to also look like a Title-Case name — there's no dedicated street-address detector.
- A name split across more than the two runs the mapping logic explicitly handles, or one where the "label" and "name" runs are separated by intervening unrelated text, could be missed.

## Extending to a new PII type

Add a compiled regex (or gazetteer) near the top of `pii_redactor.py`, add a matching block inside `find_entities()` that calls `add(LABEL, start, end)`, and add a fake-value generator to `_fake_generator()`. Nothing else needs to change — the span-based `find_entities` → `redact_text` → `redact_docx` pipeline is generic across labels.
