"""An Invoke Node whose reference is the output of a placeholder primitive (a
known primitive with no Python yet) reads a defined name: that primitive's
placeholder output, which raises when the run uses it."""

from __future__ import annotations

import ast
import builtins

import pytest

from lvkit.codegen.builder import build_module
from lvkit.graph.models import PrimitiveNode, VIContext, Wire
from lvkit.models import Terminal
from lvkit.primitive_resolver import get_resolver
from lvkit.runtime import lv
from tests.helpers import build_graph


def test_invoke_on_the_output_of_a_placeholder_primitive_is_a_placeholder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(
        get_resolver()._by_id,  # noqa: SLF001
        "8012",
        {
            "name": "Open Application Reference",
            "placeholder": True,
            "python_code": "pass",
            "terminals": [
                {
                    "index": 3,
                    "direction": "out",
                    "name": "application_reference",
                    "type": "Refnum",
                }
            ],
        },
    )
    open_application = PrimitiveNode(
        id="open_app",
        vi_path="Placeholder.vi",
        name="Open Application Reference",
        node_type="prim",
        prim_id=8012,
        terminals=[
            Terminal(id="open_app:ref", index=3, direction="output"),
        ],
    )
    invoke = PrimitiveNode(
        id="invoke",
        vi_path="Placeholder.vi",
        name="Invoke Node",
        node_type="invokeNode",
        method_name="Get Date",
        terminals=[
            Terminal(id="invoke:ref", index=0, direction="input"),
            Terminal(id="invoke:ref_out", index=1, direction="output"),
        ],
    )
    context = VIContext(
        name="Placeholder.vi",
        data_flow=[
            Wire.from_terminals(
                from_terminal_id="open_app:ref", to_terminal_id="invoke:ref"
            )
        ],
    )
    graph = build_graph(context, context.name, [open_application, invoke])
    source = build_module(context, context.name, graph=graph, soft_unresolved=True)

    assert "_lv.placeholder('Open Application Reference'" in source
    tree = ast.parse(source)
    bound = set(dir(builtins))
    loaded: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            (loaded if isinstance(node.ctx, ast.Load) else bound).add(node.id)
        elif isinstance(node, ast.arg):
            bound.add(node.arg)
        elif isinstance(node, ast.FunctionDef | ast.ClassDef):
            bound.add(node.name)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            bound.update((a.asname or a.name).split(".")[0] for a in node.names)
    assert loaded - bound == set()

    namespace: dict = {}
    exec(compile(source, "placeholder.py", "exec"), namespace)  # noqa: S102
    with pytest.raises(lv.UnresolvedOutput, match="Open Application Reference"):
        namespace["placeholder"]()
