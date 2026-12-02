"""node_terms.py: print one node's class, selected attributes and its terminals
(index, direction, name, field_path, type kind) plus each terminal's feeders/readers.

Usage: node_terms.py <vi path> <node uid> [attr ...]
"""

import sys
from pathlib import Path

from lvkit.graph import load_vi_by_path
from lvkit.load_mode import LoadMode

vi_path, uid = Path(sys.argv[1]), sys.argv[2]
attrs = sys.argv[3:]
graph, vi = load_vi_by_path(vi_path, LoadMode.MINIMAL, layout=False)
g = graph._graph
cands = [n for n in g.nodes if str(n).rsplit("::", 1)[-1] == uid]
node_id = next((n for n in cands if str(n).startswith(str(vi_path))), cands[0])
node = graph.get_graph_node(node_id)
print("node", uid, type(node).__name__)
for a in attrs:
    print("  ", a, "=", repr(getattr(node, a, "<no attr>"))[:600])
if "--dump" in attrs:
    for k, v in vars(node).items():
        if k != "terminals":
            print("  .", k, "=", repr(v)[:300])
for t in node.terminals:
    feeders, readers = [], []
    for _s, _d, data in g.edges(data=True):
        dest, source = data.get("dest"), data.get("source")
        if dest is not None and dest.terminal_id == t.id:
            feeders.append(
                f"{source.node_id.rsplit('::', 1)[-1]}::{source.name}@{source.index}"
            )
        if source is not None and source.terminal_id == t.id:
            readers.append(
                f"{dest.node_id.rsplit('::', 1)[-1]}::{dest.name}@{dest.index}"
            )
    lt = t.lv_type
    print(
        f"  [{t.index}] {t.direction} id={t.id.rsplit('::', 1)[-1]} name={t.name!r} "
        f"field_path={getattr(t, 'field_path', None)!r} "
        f"kind={getattr(lt, 'kind', None)} "
        f"typedef={getattr(lt, 'typedef_name', None)!r} "
        f"<- {feeders} -> {readers}"
    )
