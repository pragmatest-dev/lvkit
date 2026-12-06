"""event_tally2.py: extended, de-duplicated tally of Event Structure EventSpec fields.

Differences from fable13/event_sources.py:
- de-duplicates block diagrams by content hash (the cache holds one VI many times)
- counts dynamic-event tunnels (eventDynDCO) per Event Structure
- lists every (source, has-ddo, dyn) combination, the ddo front-panel class per source,
  and the event types per source
- flags: Timeout type with source != 4, source 1 without dynIndex, dynIndex without
  source 1, source 5/4 with a ddoUID, non-empty menuTag, eFlags per source
- for dynamic events: max dynIndex per structure vs number of eventDynDCO tunnels

Usage: event_tally2.py <cache root> <max unique files>
"""

import hashlib
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

root = Path(sys.argv[1]).expanduser()
cap = int(sys.argv[2])
STRUCT = re.compile(r'class="eventStruct"')
SPEC = re.compile(r'<SL__arrayElement class="EventSpec">(.*?)</SL__arrayElement>', re.S)
FIELD = re.compile(r"<(\w+)>([^<]*)</\1>|<(\w+) />")
END = "</EventNodeEvents>"

seen: set[str] = set()
raw_files = 0
uniq = 0
structs = 0
combo: Counter[tuple] = Counter()
ddo_class_by_source: dict[str, Counter[str]] = defaultdict(Counter)
types_by_source: dict[str, Counter[str]] = defaultdict(Counter)
eflags_by: Counter[tuple] = Counter()
regflags: Counter[str] = Counter()
flags: dict[str, list[str]] = defaultdict(list)
field_names: Counter[str] = Counter()
dyn_tunnels: Counter[int] = Counter()
dyn_examples: dict[int, str] = {}
menu_tags: Counter[str] = Counter()
type_src: dict[str, Counter[str]] = defaultdict(Counter)

for bd in root.rglob("*_BDHb.xml"):
    try:
        data = bd.read_bytes()
    except OSError:
        continue
    if b'class="eventStruct"' not in data:
        continue
    raw_files += 1
    digest = hashlib.sha1(data).hexdigest()
    if digest in seen:
        continue
    seen.add(digest)
    uniq += 1
    if uniq > cap:
        break
    text = data.decode("utf-8", errors="replace")
    fp_path = bd.with_name(bd.name.replace("_BDHb.xml", "_FPHb.xml"))
    try:
        fp_text = fp_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        fp_text = ""
    starts = [m.start() for m in STRUCT.finditer(text)]
    for start in starts:
        end = text.find(END, start)
        if end < 0:
            continue
        structs += 1
        block = text[start:end]
        # dynamic tunnels: only those before the first nested eventStruct
        nested = block.find('class="eventStruct"', 10)
        own = block if nested < 0 else block[:nested]
        n_dyn = len(re.findall(r'class="eventDynDCO"', own))
        dyn_tunnels[n_dyn] += 1
        line0 = text.count("\n", 0, start) + 1
        dyn_examples.setdefault(n_dyn, f"{bd}:{line0}")
        # the EventNodeEvents list is the LAST one before END that belongs here
        ev_start = block.rfind("<EventNodeEvents")
        if ev_start < 0:
            continue
        ev_block = block[ev_start:]
        max_dyn = 0
        for sm in SPEC.finditer(ev_block):
            f: dict[str, str] = {}
            for fm in FIELD.finditer(sm.group(1)):
                name = fm.group(1) or fm.group(3)
                f[name] = fm.group(2) if fm.group(1) else ""
                field_names[name] += 1
            src = f.get("source", "absent")
            ddo = f.get("ddoUID", "0") or "0"
            dyn = f.get("dynIndex", "0") or "0"
            t = int(f.get("type", "0") or 0) & 0xFFFFFFFF
            th = f"0x{t:08X}"
            line = text.count("\n", 0, start + ev_start + sm.start()) + 1
            at = f"{bd}:{line}"
            ddo_class = "-"
            if ddo != "0":
                cm = re.search(r'<(\w+) class="(\w+)" uid="' + ddo + r'"', fp_text)
                ddo_class = f"{cm.group(1)}/{cm.group(2)}" if cm else "notfound"
            combo[
                (src, "ddo" if ddo != "0" else "-", "dyn" if dyn != "0" else "-")
            ] += 1
            ddo_class_by_source[src][ddo_class] += 1
            types_by_source[src][th] += 1
            type_src[th][src] += 1
            eflags_by[(src, f.get("eSource"), f.get("eFlags"), ddo_class)] += 1
            regflags[f.get("regFlags", "absent")] += 1
            if f.get("menuTag"):
                menu_tags[f["menuTag"]] += 1
                flags["menuTag set"].append(at)
            if t == 0x40000001 and src != "4":
                flags["Timeout type with source != 4"].append(at)
            if src == "1" and dyn == "0":
                flags["source 1 with dynIndex 0"].append(at)
            if src != "1" and dyn != "0":
                flags["dynIndex set with source != 1"].append(at)
            if src in ("4", "5") and ddo != "0":
                flags[f"source {src} with ddoUID"].append(at)
            if src == "3" and ddo == "0":
                flags["source 3 without ddoUID"].append(at)
            if src == "1" and ddo != "0":
                flags["source 1 with ddoUID"].append(at)
            if src not in ("1", "3", "4", "5"):
                flags[f"other source {src}"].append(at)
            if dyn != "0":
                max_dyn = max(max_dyn, int(dyn))
        if n_dyn > 1:
            flags["more than one eventDynDCO"].append(
                f"{bd}:{line0} n={n_dyn} maxdyn={max_dyn}"
            )
        if n_dyn == 0 and max_dyn:
            flags["dyn events but no eventDynDCO"].append(f"{bd}:{line0}")

print(
    f"raw files with eventStruct: {raw_files}; "
    f"unique by content: {min(uniq, cap)}; structures: {structs}"
)
print("EventSpec fields:", dict(field_names))
print("\n(source, ddo?, dyn?) counts:")
for k, n in sorted(combo.items()):
    print(f"  {n:6d} {k}")
print("\nddo front-panel element/class by source:")
for s, c in sorted(ddo_class_by_source.items()):
    print(f"  source {s}: {dict(c.most_common(40))}")
print("\ntypes by source:")
for s, c in sorted(types_by_source.items()):
    print(f"  source {s}: {dict(c.most_common(60))}")
print("\ntypes seen under more than one source:")
for th, c in sorted(type_src.items()):
    if len(c) > 1:
        print(f"  {th}: {dict(c)}")
print("\n(source, eSource, eFlags, ddo class) counts:")
for k, n in sorted(eflags_by.items(), key=lambda kv: (str(kv[0][0]), -kv[1])):
    print(f"  {n:6d} {k}")
print("\nregFlags:", dict(regflags))
print("menuTags:", dict(menu_tags.most_common(10)))
print("\neventDynDCO count per structure:", dict(dyn_tunnels))
for n, ex in sorted(dyn_examples.items()):
    print(f"  n={n}: {ex}")
print("\nflags:")
for k, v in sorted(flags.items()):
    print(f"  {k}: {len(v)}")
    for at in v[:4]:
        print(f"      {at}")
