"""For each Property/Invoke Node in the given VI folders: nodeName, the reference
terminal's type, and every other TypeID-valued field under the node (omidTypeDesc,
dataTypeDesc, ...) resolved to its flat TypeDesc summary.

Usage: omid.py <vi folder> [<vi folder> ...]   (or --tally <rows.tsv> for all folders)
"""

import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

HEAP = re.compile(r"Heap TypeID\s+(\d+)\s*=\s*Consolidated TypeID\s+(\d+)")
TID = re.compile(r"TypeID\((\d+)\)")


def load_types(vi_xml: Path):
    text = vi_xml.read_text(encoding="utf-8", errors="replace")
    heap = {int(a): int(b) for a, b in HEAP.findall(text)}
    root = ET.fromstring(text.encode("utf-8"))
    cons = {}
    for td in root.findall(".//VCTP//TopLevel/TypeDesc"):
        if td.get("Index") and td.get("FlatTypeID"):
            cons[int(td.get("Index"))] = int(td.get("FlatTypeID"))
    flat = []
    for sec in root.findall(".//VCTP/Section"):
        flat.extend(sec.findall("TypeDesc"))
    return heap, cons, flat


def summ(td, flat, depth=0):
    if td is None:
        return "NONE"
    if td.get("TypeID") is not None and td.get("Type") is None:
        i = int(td.get("TypeID"))
        return summ(flat[i], flat, depth) if i < len(flat) else "?"
    t = td.get("Type")
    bits = [t]
    for k in ("RefType", "CtlFlags", "Ident", "TypeName"):
        if td.get(k) is not None:
            bits.append(f"{k}={td.get(k)}")
    kids = [c for c in td if c.tag == "TypeDesc"]
    if kids and depth < 2 and t in ("Refnum", "VoidBlock", "TypeDef"):
        bits.append("[" + "; ".join(summ(c, flat, depth + 1) for c in kids) + "]")
    elif kids:
        bits.append(f"+{len(kids)}kids")
    for c in td:
        if c.tag == "Item" and c.get("Text"):
            bits.append(f"Item={c.get('Text')}")
    return " ".join(bits)


def resolve(text, heap, cons, flat):
    m = TID.search(text or "")
    if not m:
        return "NONE"
    fid = cons.get(heap.get(int(m.group(1)), -1))
    if fid is None or fid >= len(flat):
        return "UNTRACED"
    return summ(flat[fid], flat)


def nodes(folder: Path):
    heap, cons, flat = load_types(folder / "vi.xml")
    bd = ET.parse(folder / "vi_BDHb.xml").getroot()
    for node in bd.iter("SL__arrayElement"):
        if node.get("class") not in ("propNode", "invokeNode"):
            continue
        nn = node.find("nodeName")
        name = nn.text if nn is not None else None
        ref = "NONE"
        terms = node.find("termList")
        if terms is not None and len(terms):
            t = terms[0].find("dco/typeDesc")
            if t is not None:
                ref = resolve(t.text, heap, cons, flat)
        omids = [resolve(e.text, heap, cons, flat) for e in node.iter("omidTypeDesc")]
        omid = node.find("oMId")
        yield (
            node.get("class"),
            node.get("uid"),
            name,
            ref,
            omids,
            omid.text if omid is not None else None,
        )


def main():
    if sys.argv[1] == "--tally":
        folders = sorted({ln.rstrip("\n").split("\t")[6] for ln in open(sys.argv[2])})
        by_omid = defaultdict(Counter)  # first row's class type -> names
        by_ref = defaultdict(Counter)
        no_omid = Counter()
        n = 0
        for f in folders:
            try:
                for kind, uid, name, ref, omids, omid in nodes(Path(f).expanduser()):
                    n += 1
                    key = (kind, tuple(sorted(set(omids))))
                    if not omids:
                        no_omid[kind] += 1
                    by_omid[key][name] += 1
                    by_ref[(kind, ref)][name] += 1
            except (ET.ParseError, FileNotFoundError) as e:
                print("skip", f, e)
        print("nodes", n, "without any omidTypeDesc", dict(no_omid))
        amb = {k: v for k, v in by_omid.items() if len(v) > 1}
        print(
            "groups by (kind, set of row class types)",
            len(by_omid),
            "ambiguous",
            len(amb),
        )
        for k, v in sorted(amb.items(), key=lambda kv: -sum(kv[1].values())):
            print("  ", k[0], [s[:90] for s in k[1]][:3], dict(v))
        amb2 = {k: v for k, v in by_ref.items() if len(v) > 1}
        print("groups by (kind, reference type)", len(by_ref), "ambiguous", len(amb2))
        return
    for f in sys.argv[1:]:
        print("==", f)
        for kind, uid, name, ref, omids, omid in nodes(Path(f)):
            print(
                kind,
                uid,
                name,
                "| ref:",
                ref[:110],
                "| oMId",
                omid,
                "| rows:",
                [o[:110] for o in omids],
            )


main()
