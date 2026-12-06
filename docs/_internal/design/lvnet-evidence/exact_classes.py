"""exact_classes.py: for each VI Server class number in pn_rows.tsv outside NI's
Class ID table (and not 1/2), list its stored node class names (" (strict)"
removed) and the one that exactly equals a class name in NI's VI Server Class
Hierarchy, if any.

Usage: exact_classes.py <pn_rows.tsv> <class-hierarchy.json> <control_classes.json>

<class-hierarchy.json> is NI's public page, fetched as JSON:
https://docs-be.ni.com/api/bundle/labview-api-ref/page/properties-and-methods/vi-server/class-hierarchy.html
"""

import html
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

rows = Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()
body = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))["topic_html"]
hierarchy = {
    html.unescape(t).strip()
    for t in re.findall(r"<li[^>]*>\s*(?:<[^>]+>\s*)*([A-Za-z0-9]+)", body)
}
table = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))["class_ids"]
table_numbers = set(table.values()) | {1, 2}

names: dict[int, Counter[str]] = defaultdict(Counter)
for row in rows:
    cols = row.split("\t")
    m = re.search(r"CtlFlags', '0x([0-9A-Fa-f]+)'", cols[3])
    if not m:
        continue
    number = int(m.group(1), 16)
    names[number][cols[1].strip('"').removesuffix(" (strict)")] += 1

print("hierarchy names read:", len(hierarchy))
for number in sorted(names):
    if number in table_numbers:
        continue
    seen = names[number]
    exact = sorted(n for n in seen if n in hierarchy)
    word = (
        exact[0]
        if len(exact) == 1
        else ("?" if not exact else "AMBIGUOUS " + "/".join(exact))
    )
    print(f"0x{number:04X}\t{word}\t{dict(seen)}")
