"""term_type.py: print the stored type of one node's terminals (kind, underlying
representation, typedef name, enum items) from the graph.

Usage: term_type.py <vi path> <node uid> [terminal name]
"""

import sys
from pathlib import Path

from lvkit.graph import load_vi_by_path
from lvkit.load_mode import LoadMode

vi_path, uid = Path(sys.argv[1]), sys.argv[2]
want = sys.argv[3] if len(sys.argv) > 3 else None
graph, vi = load_vi_by_path(vi_path, LoadMode.MINIMAL, layout=False)
node_id = next(
    n
    for n in graph._graph.nodes
    if str(n) == f"{vi_path}::{uid}" or str(n) == f"{vi}::{uid}"
)
print("node", node_id, type(graph.get_graph_node(node_id)).__name__)
node = graph.get_graph_node(node_id)
for t in node.terminals:
    if want and t.name != want:
        continue
    lt = t.lv_type
    print(
        repr(t.name),
        t.direction,
        "kind=",
        getattr(lt, "kind", None),
        "underlying=",
        getattr(lt, "underlying_type", None),
        "typedef=",
        getattr(lt, "typedef_name", None),
        "values=",
        list(getattr(lt, "values", None) or [])[:6] if lt else None,
        "dims=",
        getattr(lt, "dimensions", None),
    )
