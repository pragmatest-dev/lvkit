"""regflags_tally.py: de-duplicated tally of EventSpec regFlags and eSource against the
event's source, type code and eFlags, to see which bits follow what.

Usage: regflags_tally.py <cache root>
"""

import hashlib
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

root = Path(sys.argv[1]).expanduser()
SPEC = re.compile(r'<SL__arrayElement class="EventSpec">(.*?)</SL__arrayElement>', re.S)
FIELD = re.compile(r"<(\w+)>([^<]*)</\1>|<(\w+) />")

seen: set[str] = set()
by_reg: dict[str, Counter[str]] = defaultdict(Counter)
by_reg_type: dict[str, Counter[str]] = defaultdict(Counter)
esource: Counter[tuple] = Counter()
examples: dict[str, list[str]] = defaultdict(list)
for bd in root.rglob("*_BDHb.xml"):
    try:
        data = bd.read_bytes()
    except OSError:
        continue
    if b"EventSpec" not in data:
        continue
    digest = hashlib.sha1(data).hexdigest()
    if digest in seen:
        continue
    seen.add(digest)
    text = data.decode("utf-8", errors="replace")
    for sm in SPEC.finditer(text):
        f: dict[str, str] = {}
        for fm in FIELD.finditer(sm.group(1)):
            name = fm.group(1) or fm.group(3)
            f[name] = fm.group(2) if fm.group(1) else ""
        reg = int(f.get("regFlags", "0") or 0) & 0xFFFFFFFF
        rh = f"0x{reg:08X}"
        src = f.get("source", "?")
        t = int(f.get("type", "0") or 0) & 0xFFFFFFFF
        key = f"src={src} eSource={f.get('eSource')} eFlags={f.get('eFlags')}"
        by_reg[rh][key] += 1
        by_reg_type[rh][f"0x{t:08X}"] += 1
        esource[(src, f.get("eSource"), f"0x{t:08X}")] += 1
        if len(examples[rh]) < 3:
            line = text.count("\n", 0, sm.start()) + 1
            examples[rh].append(f"{bd}:{line}")
print("unique BDs with EventSpec:", len(seen))
for rh in sorted(by_reg):
    print(f"\nregFlags {rh}: total {sum(by_reg[rh].values())}")
    print("   by source:", dict(by_reg[rh].most_common()))
    print("   by type:", dict(by_reg_type[rh].most_common(12)))
    for ex in examples[rh]:
        print("   e.g.", ex)
print("\n(source, eSource, type) where eSource != 0:")
for k, n in sorted(esource.items()):
    if k[1] not in ("0", None):
        print(f"  {n:5d} {k}")
