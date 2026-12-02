"""required_unwired.py: for the given sample VIs (one at a time), list every subVI call
input that is unwired while the callee's connector pane (the `uses :` entry's interface)
marks it Required. Also counts unwired inputs whose callee requirement is unknown.

Usage: required_unwired.py <samples root> <picks file>
       <comma list of 1-based pick numbers>
"""

import gc
import sys
from pathlib import Path

from lvkit.graph.netlist import build_netlist_from_graph
from lvkit.graph.netlist_models import (
    NetlistInstance,
    NetlistInstanceKind,
    NetlistScope,
    WiringRequirement,
)
from tests.corpus_graphs import load_corpus_vi

root = Path(sys.argv[1])
picks = Path(sys.argv[2]).read_text().splitlines()
wanted = [int(x) for x in sys.argv[3].split(",")]


def walk(items, out):
    for item in items:
        if isinstance(item, NetlistInstance):
            out.append(item)
        elif isinstance(item, NetlistScope):
            for frame in item.frames:
                walk(frame.body, out)


for n in wanted:
    path = root / picks[n - 1]
    graph, vi = load_corpus_vi(path)
    module = build_netlist_from_graph(graph, vi)
    panes = {d.qualified: d for d in module.dependencies}
    by_leaf = {}
    for d in module.dependencies:
        by_leaf.setdefault(d.qualified.rsplit(":", 1)[-1], d)
    instances: list[NetlistInstance] = []
    walk(module.body, instances)
    calls = [i for i in instances if i.kind == NetlistInstanceKind.SUBVI]
    hits = 0
    unwired = 0
    for inst in calls:
        qualified = getattr(inst, "qualified_name", None) or inst.name
        dep = panes.get(qualified) or by_leaf.get(inst.name)
        reqs = {}
        if dep is not None:
            reqs = {
                t.name: t.wiring_requirement
                for t in dep.interface
                if t.direction == "input"
            }
        for b in inst.inputs:
            if b.net is not None:
                continue
            unwired += 1
            req = reqs.get(b.terminal)
            if req == WiringRequirement.REQUIRED:
                hits += 1
                print(
                    f"  {n}: REQUIRED UNWIRED {inst.name}#{inst.uid} "
                    f"in '{b.terminal}' : {b.type}"
                )
    print(
        f"{n}: {path.name}: {len(calls)} subVI calls, {unwired} unwired inputs, "
        f"{hits} required-unwired"
    )
    load_corpus_vi.cache_clear()
    del graph, module
    gc.collect()
