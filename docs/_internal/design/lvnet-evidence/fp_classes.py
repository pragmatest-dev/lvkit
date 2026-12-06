"""fp_classes.py: print each front-panel terminal's stored control class, element class,
connector-pane slot and requirement for one VI, from the graph lvnet is built from.

Usage: fp_classes.py <vi path> [label ...]
"""

import sys
from pathlib import Path

from lvkit.graph import load_vi_by_path
from lvkit.load_mode import LoadMode

vi_path = Path(sys.argv[1])
want = set(sys.argv[2:])
graph, vi = load_vi_by_path(vi_path, LoadMode.MINIMAL, layout=False)
ctx = graph.get_vi_context(vi)
every = (
    list(ctx.inputs)
    + list(ctx.outputs)
    + list(ctx.off_pane_inputs)
    + list(ctx.off_pane_outputs)
)
print("terminals:", len(every))
for t in every:
    name = getattr(t, "name", None)
    if want and name not in want:
        continue
    fields = {
        k: getattr(t, k)
        for k in (
            "control_type",
            "element_control_type",
            "slot_index",
            "wiring_rule",
            "mechanical_action",
            "starts_hidden",
            "enable_state",
            "default_value",
            "fp_dco_uid",
            "id",
        )
        if hasattr(t, k)
    }
    print(repr(name), fields)
