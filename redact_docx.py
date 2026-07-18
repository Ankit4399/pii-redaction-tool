#!/usr/bin/env python3
"""
redact_docx.py
==============
Applies pii_redactor.py to an already-unpacked .docx directory
(word/document.xml) in place, preserving all original formatting,
tables, and images.

Strategy
--------
1. Parse word/document.xml and pull out every <w:t> text node, in
   document order. Concatenate their *decoded* text into one long
   "flattened" string (joined with a single space between nodes), while
   recording exactly which (node_index, local_offset) range of the
   flattened string came from which node. This gives the redactor full
   document context -- some of its heuristics (e.g. the DOB
   keyword-proximity check, or a "Contact Person:" label sitting in a
   different, differently-styled run than the name that follows it)
   need to see text that spans multiple runs.
2. Run `pii_redactor.find_entities()` on the flattened string. Because
   it returns exact (start, end) character spans against that string
   (rather than mutating it), we can precisely map every entity back
   onto the one or more original XML nodes it overlaps.
3. For each entity, replace it in place:
     - If the entity is fully contained in a single node, the fake
       value replaces just that substring -- everything else in the
       node (and all of its XML formatting) is untouched.
     - If the entity spans multiple nodes (this is common: Word often
       gives each visual "word" or number-group its own run), the fake
       value is written into the first node it overlaps, and the
       entity's remaining text in the other overlapping nodes is
       deleted (formatting of those now-empty runs is left as-is;
       Word renders an empty run as nothing).

This keeps 100% of the document's XML structure, styling, and
pagination intact -- only the text content changes.
"""

import argparse
import html
import json
import re
import sys

sys.path.insert(0, ".")
from pii_redactor import find_entities  # noqa: E402
from pii_redactor import _fake_generator  # noqa: E402


W_T_RE = re.compile(r"(<w:t(?:\s[^>]*)?(?<!/)>)(.*?)(</w:t>)", re.DOTALL)


def xml_unescape(s: str) -> str:
    return html.unescape(s)


def xml_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("document_xml", help="Path to word/document.xml (already unpacked, already merge_runs'd)")
    ap.add_argument("--entities-json", help="Optional path to dump detected entities as JSON")
    ap.add_argument("--mapping-json", help="Optional path to dump the original->fake mapping as JSON")
    ap.add_argument("--no-generic-names", action="store_true",
                     help="Disable the generic title-case name fallback (recommended for "
                          "legal/financial documents full of capitalized Defined Terms)")
    ap.add_argument("--no-companies", action="store_true")
    args = ap.parse_args()

    with open(args.document_xml, encoding="utf-8") as f:
        xml = f.read()

    nodes = list(W_T_RE.finditer(xml))
    flattened_parts = [xml_unescape(m.group(2)) for m in nodes]

    node_char_ranges = []
    flat_chunks = []
    cursor = 0
    for i, part in enumerate(flattened_parts):
        if i > 0:
            flat_chunks.append(" ")
            cursor += 1
        start = cursor
        flat_chunks.append(part)
        cursor += len(part)
        node_char_ranges.append((start, cursor))
    flattened_text = "".join(flat_chunks)

    entities = find_entities(
        flattened_text,
        redact_generic_names=not args.no_generic_names,
        redact_companies=not args.no_companies,
    )
    print(f"Detected {len(entities)} entities in flattened document text.")

    mapping: dict[str, str] = {}

    def get_fake(label: str, original: str) -> str:
        key = f"{label}:{original.strip().lower()}"
        if key not in mapping:
            mapping[key] = _fake_generator(label)()
        return mapping[key]

    node_edits: dict[int, list[tuple[int, int, str]]] = {}

    def node_index_for(flat_pos: int) -> int:
        for i, (s, e) in enumerate(node_char_ranges):
            if s <= flat_pos < e:
                return i
        return -1

    for ent in entities:
        fake_value = get_fake(ent.label, ent.value)
        start_node = node_index_for(ent.start)
        end_node = node_index_for(ent.end - 1)
        if start_node == -1 or end_node == -1:
            continue

        if start_node == end_node:
            s0, _ = node_char_ranges[start_node]
            local_s = ent.start - s0
            local_e = ent.end - s0
            node_edits.setdefault(start_node, []).append((local_s, local_e, fake_value))
        else:
            s0, e0 = node_char_ranges[start_node]
            local_s = ent.start - s0
            local_e = min(ent.end, e0) - s0
            node_edits.setdefault(start_node, []).append((local_s, local_e, fake_value))
            for ni in range(start_node + 1, end_node + 1):
                ns, ne = node_char_ranges[ni]
                blank_s = max(ent.start, ns) - ns
                blank_e = min(ent.end, ne) - ns
                node_edits.setdefault(ni, []).append((blank_s, blank_e, ""))

    def apply_edits(text: str, edits: list[tuple[int, int, str]]) -> str:
        for s, e, repl in sorted(edits, key=lambda x: x[0], reverse=True):
            text = text[:s] + repl + text[e:]
        return text

    out_parts = []
    last_end = 0
    for i, m in enumerate(nodes):
        out_parts.append(xml[last_end:m.start()])
        inner = flattened_parts[i]
        open_tag = m.group(1)
        if i in node_edits:
            inner = apply_edits(inner, node_edits[i])
            needs_preserve = inner != inner.strip()
            if needs_preserve and "xml:space=" not in open_tag:
                open_tag = open_tag[:-1] + ' xml:space="preserve">'
        out_parts.append(open_tag + xml_escape(inner) + m.group(3))
        last_end = m.end()
    out_parts.append(xml[last_end:])
    new_xml = "".join(out_parts)

    with open(args.document_xml, "w", encoding="utf-8") as f:
        f.write(new_xml)

    print(f"Wrote redacted XML back to {args.document_xml}")

    if args.entities_json:
        with open(args.entities_json, "w", encoding="utf-8") as f:
            json.dump(
                [{"label": e.label, "value": e.value} for e in entities],
                f, indent=2, ensure_ascii=False,
            )
    if args.mapping_json:
        with open(args.mapping_json, "w", encoding="utf-8") as f:
            json.dump(mapping, f, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
