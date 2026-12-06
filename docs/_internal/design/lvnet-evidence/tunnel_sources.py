"""tunnel_sources.py: for one structure, print each terminal (index, direction, id) and,
for an input, the name of the node terminal that feeds it.

Usage: tunnel_sources.py <vi path> <structure uid>
"""

import sys
from pathlib import Path

from lvkit.graph import load_vi_by_path
from lvkit.load_mode import LoadMode

vi_path, uid = Path(sys.argv[1]), sys.argv[2]
graph, vi = load_vi_by_path(vi_path, LoadMode.MINIMAL, layout=False)
g = graph._graph
node_id = f"{vi_path}::{uid}"
if node_id not in g:
    node_id = f"{vi}::{uid}"
node = graph.get_graph_node(node_id)
names: dict[str, str] = {}
for nid in g.nodes:
    gn = graph.get_graph_node(nid)
    for t in getattr(gn, "terminals", []) or []:
        names[t.id] = f"{nid.rsplit('::', 1)[-1]}::{t.name}"
for t in node.terminals:
    feeders = []
    for _s, _d, data in g.edges(data=True):
        dest, source = data.get("dest"), data.get("source")
        if dest is not None and dest.terminal_id == t.id:
            feeders.append(
                f"{source.node_id.rsplit('::', 1)[-1]}::{source.name}@{source.index}"
            )
    print(
        t.index,
        t.direction,
        t.id.rsplit("::", 1)[-1],
        getattr(t, "boundary", ""),
        feeders,
    )
