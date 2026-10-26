"""An Application Property Node with its reference unwired, built into a whole
VI: it generates the plain Python value and runs."""

from __future__ import annotations

import getpass

from lvkit.codegen.builder import build_module
from lvkit.graph.models import PrimitiveNode, VIContext, Wire
from lvkit.models import (
    FPTerminal,
    LVType,
    LVTypeKind,
    PropertyDef,
    PropertySegment,
    Terminal,
)
from tests.helpers import build_graph


def test_unwired_user_name_is_written_in_and_runs() -> None:
    text = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String")
    ref = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum")
    user = FPTerminal(
        id="fp:user",
        index=0,
        direction="output",
        name="user",
        is_public=True,
        is_indicator=True,
        lv_type=text,
    )
    prop = PrimitiveNode(
        id="prop",
        vi_path="User.vi",
        name="Property Node",
        node_type="propNode",
        object_name="App",
        terminals=[
            Terminal(id="prop:ref", index=0, direction="input", lv_type=ref),
            Terminal(id="prop:value", index=4, direction="output", lv_type=text),
        ],
        properties=[
            PropertyDef(segments=[PropertySegment(name="App.UserName", code=1)])
        ],
        property_value_terminal_ids=["prop:value"],
    )
    context = VIContext(
        name="User.vi",
        inputs=[],
        outputs=[user],
        data_flow=[
            Wire.from_terminals(from_terminal_id="prop:value", to_terminal_id=user.id)
        ],
    )
    graph = build_graph(context, context.name, [prop])
    source = build_module(context, context.name, graph=graph)
    assert "lvkit" not in source
    assert "import getpass" in source
    assert "appusername = getpass.getuser()" in source
    namespace: dict = {}
    exec(compile(source, context.name, "exec"), namespace)  # noqa: S102
    assert namespace["user"]().user == getpass.getuser()
