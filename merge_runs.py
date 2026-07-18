#!/usr/bin/env python3
"""
merge_runs.py
=============
Word fragments paragraph text across many <w:r> (run) elements -- every
spell-check boundary, autocorrect, or past edit can start a new run, even
when two adjacent runs have *identical* formatting. That makes naive
find-and-replace on word/document.xml unreliable: the string you're
searching for is frequently split across two or more runs.

This is a minimal, self-contained pass that merges adjacent <w:r> elements
within the same paragraph when their <w:rPr> (run properties/formatting)
are byte-for-byte identical, concatenating their <w:t> text content into a
single run. Rendering is unchanged -- this only reduces how many pieces
the same visible text is split into, which is exactly what
`redact_docx.py` needs so that entities like a hyperlinked phone number or
name aren't invisible to it because they're split mid-string.

Usage:
    python3 merge_runs.py path/to/unpacked_docx_dir/

Only word/document.xml is processed (not headers/footers/footnotes).
"""

import re
import sys

RUN_RE = re.compile(r"<w:r(?:\s[^>]*)?>.*?</w:r>", re.DOTALL)
RPR_RE = re.compile(r"<w:rPr(?:\s[^>]*)?>.*?</w:rPr>|<w:rPr\s*/>", re.DOTALL)
TEXT_RE = re.compile(r"<w:t(?:\s[^>]*)?(?<!/)>(.*?)</w:t>", re.DOTALL)
PARA_RE = re.compile(r"<w:p(?:\s[^>]*)?>.*?</w:p>", re.DOTALL)


def _rpr_of(run_xml: str) -> str:
    m = RPR_RE.search(run_xml)
    return m.group(0) if m else ""


def _text_of(run_xml: str) -> str:
    return "".join(TEXT_RE.findall(run_xml))


def _merge_paragraph(para_xml: str) -> str:
    runs = list(RUN_RE.finditer(para_xml))
    if len(runs) < 2:
        return para_xml

    groups = []
    for m in runs:
        run_xml = m.group(0)
        rpr = _rpr_of(run_xml)
        if groups and groups[-1][0] == rpr:
            groups[-1][1].append(run_xml)
        else:
            groups.append((rpr, [run_xml]))

    out_chunks = []
    last_end = 0
    group_idx = 0
    i = 0
    while i < len(runs):
        rpr, members = groups[group_idx]
        first_run = runs[i]
        out_chunks.append(para_xml[last_end:first_run.start()])

        merged_text = "".join(_text_of(r) for r in members)
        needs_preserve = merged_text != merged_text.strip() or merged_text == ""
        preserve_attr = ' xml:space="preserve"' if needs_preserve else ""
        rpr_block = rpr
        new_run = f"<w:r>{rpr_block}<w:t{preserve_attr}>{merged_text}</w:t></w:r>"
        out_chunks.append(new_run)

        i += len(members)
        last_end = runs[i - 1].end()
        group_idx += 1

    out_chunks.append(para_xml[last_end:])
    return "".join(out_chunks)


def merge_document(xml: str) -> str:
    def repl(m):
        return _merge_paragraph(m.group(0))
    return PARA_RE.sub(repl, xml)


def main():
    if len(sys.argv) != 2:
        print("Usage: python3 merge_runs.py path/to/unpacked_docx_dir/")
        sys.exit(1)

    doc_path = sys.argv[1].rstrip("/") + "/word/document.xml"
    with open(doc_path, encoding="utf-8") as f:
        xml = f.read()

    before = len(RUN_RE.findall(xml))
    merged = merge_document(xml)
    after = len(RUN_RE.findall(merged))

    with open(doc_path, "w", encoding="utf-8") as f:
        f.write(merged)

    print(f"Merged runs: {before} -> {after}")


if __name__ == "__main__":
    main()
