"""Property Nodes: does the reference terminal's type equal the class type stored on
each property row's first segment (omidTypeDesc)?  Usage: refvsrow.py <rows.tsv>"""

import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

HEAP = re.compile(r"Heap TypeID\s+(\d+)\s*=\s*Consolidated TypeID\s+(\d+)")
TID = re.compile(r"TypeID\((\d+)\)")


def key(td, flat, depth=0):
    if td is None:
        return "NONE"
    if td.get("TypeID") is not None and td.get("Type") is None:
        i = int(td.get("TypeID"))
        return key(flat[i], flat, depth) if i < len(flat) else "?"
    t = td.get("Type")
    if t in ("VoidBlock", "TypeDef") and depth < 3:
        kids = [c for c in td if c.tag == "TypeDesc"]
        return key(kids[0], flat, depth + 1) if kids else t
    bits = [t] + [
        f"{k}={td.get(k)}" for k in ("RefType", "CtlFlags", "Ident") if td.get(k)
    ]
    bits += [c.get("ClassID") for c in td if c.tag == "Item" and c.get("ClassID")]
    bits += [c.get("Text") for c in td if c.tag == "Item" and c.get("Text")]
    bits.append("strict" if any(c.tag == "TypeDesc" for c in td) else "")
    return " ".join(b for b in bits if b)


folders = sorted({ln.rstrip("\n").split("\t")[6] for ln in open(sys.argv[1])})
same = diff = untraced = 0
examples = Counter()
names_by_rowclass = {}
for f in folders:
    f = Path(f).expanduser()
    try:
        text = (f / "vi.xml").read_text(encoding="utf-8", errors="replace")
        heap = {int(a): int(b) for a, b in HEAP.findall(text)}
        root = ET.fromstring(text.encode("utf-8"))
        del text
        cons = {
            int(td.get("Index")): int(td.get("FlatTypeID"))
            for td in root.findall(".//VCTP//TopLevel/TypeDesc")
            if td.get("Index") and td.get("FlatTypeID")
        }
        flat = [
            td
            for sec in root.findall(".//VCTP/Section")
            for td in sec.findall("TypeDesc")
        ]
        bd = ET.parse(f / "vi_BDHb.xml").getroot()
    except (ET.ParseError, FileNotFoundError):
        continue

    def res(txt):
        m = TID.search(txt or "")
        fid = cons.get(heap.get(int(m.group(1)), -1)) if m else None
        return key(flat[fid], flat) if fid is not None and fid < len(flat) else None

    for node in bd.iter("SL__arrayElement"):
        if node.get("class") != "propNode":
            continue
        name = node.findtext("nodeName")
        terms = node.find("termList")
        t = terms[0].find("dco/typeDesc") if terms is not None and len(terms) else None
        ref = res(t.text) if t is not None else None
        for row in node.iter("SL__arrayElement"):
            if row.get("class") != "term":
                continue
            infos = [
                i
                for i in row.iter("SL__arrayElement")
                if i.get("class") == "propItemInfo"
            ]
            if not infos:
                continue
            first = res(infos[0].findtext("omidTypeDesc"))
            if ref is None or first is None:
                untraced += 1
            elif ref == first:
                same += 1
            else:
                diff += 1
                examples[(name, ref[:70], first[:70])] += 1
            if first is not None:
                names_by_rowclass.setdefault(first, Counter())[name] += 1
print("rows: same", same, "different", diff, "untraced", untraced)
for k, v in examples.most_common(40):
    print(" ", v, k)
amb = {k: v for k, v in names_by_rowclass.items() if len(v) > 1}
print("first-row class types", len(names_by_rowclass), "with >1 stored name", len(amb))
for k, v in amb.items():
    print("  ", k[:100], dict(v))
