"""pn_tally.py: for every Property Node and Invoke Node in the extracted corpus
(one copy per distinct block diagram), read the stored nodeName and the reference
terminal's type descriptor (vi.xml VCTP TypeDesc via heap -> consolidated -> flat),
and tally whether nodeName is determined by the stored type.

Usage: pn_tally.py <extract root> <out tsv> [max files]
"""

import hashlib
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

HEAP = re.compile(r"Heap TypeID\s+(\d+)\s*=\s*Consolidated TypeID\s+(\d+)")
TID = re.compile(r"TypeID\((\d+)\)")
VERS = re.compile(r'<!-- Version block -->\s*<Section[^>]*>\s*<Version Major="(\d+)"')


def type_descs(vi_xml: Path):
    text = vi_xml.read_text(encoding="utf-8", errors="replace")
    heap = {int(a): int(b) for a, b in HEAP.findall(text)}
    root = ET.fromstring(text.encode("utf-8"))
    del text
    cons = {}
    for td in root.findall(".//VCTP//TopLevel/TypeDesc"):
        if td.get("Index") and td.get("FlatTypeID"):
            cons[int(td.get("Index"))] = int(td.get("FlatTypeID"))
    flat = []
    for sec in root.findall(".//VCTP/Section"):
        flat.extend(sec.findall("TypeDesc"))
    return heap, cons, flat


def describe(td: ET.Element) -> str:
    attrs = {k: v for k, v in td.attrib.items() if k not in ("Label",)}
    kids = [
        c.get("Type") or (c.tag + ":" + ET.tostring(c, encoding="unicode")[:120])
        for c in td
    ]
    return f"{sorted(attrs.items())} kids={kids}"


def main() -> None:
    root = Path(sys.argv[1])
    out = Path(sys.argv[2])
    cap = int(sys.argv[3]) if len(sys.argv) > 3 else 10**9
    seen: set[str] = set()
    rows = []
    n = 0
    for bd in sorted(root.rglob("vi_BDHb.xml")):
        raw = bd.read_bytes()
        if b'class="propNode"' not in raw and b'class="invokeNode"' not in raw:
            continue
        h = hashlib.sha1(raw).hexdigest()
        if h in seen:
            continue
        seen.add(h)
        n += 1
        if n > cap:
            break
        vi = bd.with_name("vi.xml")
        if not vi.exists():
            continue
        try:
            heap, cons, flat = type_descs(vi)
            bdroot = ET.fromstring(raw)
            vm = VERS.search(vi.read_text(encoding="utf-8", errors="replace"))
            version = vm.group(1) if vm else None
        except ET.ParseError:
            continue
        del raw
        for node in bdroot.iter("SL__arrayElement"):
            cls = node.get("class")
            if cls not in ("propNode", "invokeNode"):
                continue
            name_el = node.find("nodeName")
            name = name_el.text if name_el is not None else None
            terms = node.find("termList")
            ref_td = None
            if terms is not None:
                for term in terms:
                    t = term.find("dco/typeDesc")
                    if t is not None and t.text:
                        m = TID.search(t.text)
                        if m:
                            hid = int(m.group(1))
                            fid = cons.get(heap.get(hid, -1))
                            if fid is not None and fid < len(flat):
                                ref_td = flat[fid]
                    break
            linked = node.find("ddo") is not None
            desc = describe(ref_td) if ref_td is not None else "NONE"
            omid_el = node.find("oMId")
            omid = omid_el.text if omid_el is not None else None
            rows.append((cls, name, linked, desc, omid, version, str(bd.parent)))
        del bdroot
    with out.open("w") as f:
        for r in rows:
            f.write("\t".join(str(x) for x in r) + "\n")
    for label, keyf in (
        ("type", lambda r: (r[0], r[3])),
        ("type+version", lambda r: (r[0], r[3], r[5])),
    ):
        by_key: dict[tuple, Counter] = defaultdict(Counter)
        for r in rows:
            by_key[keyf(r)][r[1]] += 1
        ambiguous = {k: v for k, v in by_key.items() if len(v) > 1}
        print(
            "==",
            label,
            "unique diagrams",
            len(seen),
            "nodes",
            len(rows),
            "keys",
            len(by_key),
            "keys with >1 nodeName",
            len(ambiguous),
        )
        for k, v in sorted(ambiguous.items(), key=lambda kv: -sum(kv[1].values()))[:30]:
            print(" ", k[0], k[1][:160], k[2:], dict(v.most_common(8)))


main()
