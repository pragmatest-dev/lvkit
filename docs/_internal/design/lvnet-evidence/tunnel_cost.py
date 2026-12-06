"""tunnel_cost.py: for one VI, count its structures and their outer input terminals
(by terminal name: selector / other), to size v7's "declare every input tunnel" rule
against today's terse text (lines, and input tunnels today already declares).

Usage: tunnel_cost.py <vi path> <today terse txt>
"""

import re
import sys
from collections import Counter
from pathlib import Path

from lvkit.graph import load_vi_by_path
from lvkit.load_mode import LoadMode

vi_path, terse = Path(sys.argv[1]), Path(sys.argv[2])
graph, vi = load_vi_by_path(vi_path, LoadMode.MINIMAL, layout=False)
g = graph._graph
counts: Counter[str] = Counter()
for nid in g.nodes:
    if not str(nid).startswith(str(vi_path)):
        continue
    node = graph.get_graph_node(nid)
    if getattr(node, "kind", None) != "structure":
        continue
    counts["structures:" + str(getattr(node, "node_type", "?"))] += 1
    for t in node.terminals:
        if str(t.direction).endswith("input") and getattr(t, "boundary", "") == "outer":
            counts["outer inputs named " + repr(t.name)] += 1
lines = terse.read_text().splitlines()
declared = sum(1 for ln in lines if re.match(r"\s+in\s+in\d+\s+:", ln))
print(vi_path.name)
print("  today terse lines:", len(lines), " input tunnels today declares:", declared)
for k, v in sorted(counts.items()):
    print("  ", k, v)
