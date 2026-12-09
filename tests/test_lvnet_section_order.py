"""The sections of an lvnet document come in one order, each referring only to
earlier ones (spec §2, §2.3): a VI is ``vi``, ``description``, ``types:``, ``uses:``,
``front-panel:``, ``block-diagram:``; a ``.ctl`` is ``type :``, ``types:``, ``uses:``.
Each case is a tiny document: its exact text, in both modes, and the graph read back."""

from __future__ import annotations

import pytest

from lvkit.graph.dependency_path import DependencyPath
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.lvnet_typedef import render_lvnet_typedef
from lvkit.graph.lvnet_typedef_parse import read_control_file
from lvkit.graph.models import TypedefStatus
from lvkit.graph.netlist import render_lvnet
from lvkit.graph.netlist_models import (
    ConnectorPane,
    ConnectorPaneTerminal,
    DependencyKind,
    NetlistDependency,
    NetlistModule,
    WiringRequirement,
)
from lvkit.graph.node_kinds import NodeType
from lvkit.graph.typedef import TypedefInfo, TypedefRef
from lvkit.models import ClusterField, LVType, LVTypeKind, TerminalDirection

_I32 = LVType(LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
_DBL = LVType(LVTypeKind.PRIMITIVE, underlying_type="NumFloat64")
_POINT = LVType(
    LVTypeKind.CLUSTER,
    underlying_type="Cluster",
    fields=[
        ClusterField(name="x", type=_I32, labelled=True),
        ClusterField(name="y", type=_I32, labelled=True),
    ],
)


def _terminal(index: int, lv_type: LVType) -> ConnectorPaneTerminal:
    return ConnectorPaneTerminal(
        name=f"t{index}",
        direction=TerminalDirection.INPUT,
        index=index,
        wiring_requirement=WiringRequirement.RECOMMENDED,
        default=None,
        lv_type=lv_type,
    )


def _module(*, description: str | None, types: list[LVType]) -> NetlistModule:
    dependencies = []
    if types:
        dependencies.append(
            NetlistDependency(
                kind=DependencyKind.SUBVI,
                qualified="Sub.vi",
                path="./Sub.vi",
                interface=[_terminal(0, types[0])],
            )
        )
    return NetlistModule(
        vi_name="Synthetic.vi",
        inputs=[],
        outputs=[],
        body=[],
        connector_pane=ConnectorPane(
            pattern_id=None, terminals=[_terminal(i, t) for i, t in enumerate(types)]
        ),
        dependencies=dependencies,
        description=description,
    )


def _headers(text: str) -> list[str]:
    return [
        line
        for line in text.splitlines()
        if line.startswith("  ") and not line.startswith("   ")
    ]


_POINT_ENTRY = "    type 'Cluster 1' : Cluster{'x' : I32, 'y' : I32}"


def test_a_vi_writes_types_before_uses_in_verbose_text() -> None:
    module = _module(description="Adds a point.", types=[_POINT, _POINT])
    text = render_lvnet(module, display_name="Synthetic.vi", verbose=True)
    assert text.splitlines() == [
        "vi 'Synthetic.vi':",
        '  description "Adds a point."',
        "  types:",
        _POINT_ENTRY,
        "  uses:",
        "    subvi 'Sub.vi' with (path=\"./Sub.vi\")",
        "      in 't0'@0 : 'Cluster 1' ; default ?",
        "  front-panel:",
        "    in 't0'@0 : 'Cluster 1' ; default ?",
        "    in 't1'@1 : 'Cluster 1' ; default ?",
        "  block-diagram:",
    ]
    again = reconstruct_module(parse_lvnet(text))
    assert render_lvnet(again, display_name="Synthetic.vi", verbose=True) == text


def test_a_vi_writes_types_before_uses_in_terse_text() -> None:
    module = _module(description="Adds a point.", types=[_POINT, _POINT])
    text = render_lvnet(module, display_name="Synthetic.vi")
    assert text.splitlines() == [
        "vi 'Synthetic.vi':",
        '  description "Adds a point."',
        "  types:",
        _POINT_ENTRY,
        "  uses:",
        "    subvi 'Sub.vi' with (path=\"./Sub.vi\")",
        "  front-panel:",
        "    in 't0'@0 : 'Cluster 1' ; default ?",
        "    in 't1'@1 : 'Cluster 1' ; default ?",
        "  block-diagram:",
    ]
    again = reconstruct_module(parse_lvnet(text))
    assert render_lvnet(again, display_name="Synthetic.vi") == text


@pytest.mark.parametrize("verbose", [False, True])
def test_a_vi_with_no_named_types_has_no_types_line(verbose: bool) -> None:
    module = _module(description=None, types=[_I32])
    text = render_lvnet(module, display_name="Synthetic.vi", verbose=verbose)
    assert "types:" not in text
    assert _headers(text) == ["  uses:", "  front-panel:", "  block-diagram:"]
    assert (
        render_lvnet(
            reconstruct_module(parse_lvnet(text)),
            display_name="Synthetic.vi",
            verbose=verbose,
        )
        == text
    )


def _control(root: LVType) -> TypedefInfo:
    return TypedefInfo(
        key="/p/Cfg.ctl",
        name="Cfg.ctl",
        root_type=root,
        default=None,
        fields=(),
        uses=(
            TypedefRef(
                NodeType.TYPEDEF,
                "Inner.ctl",
                None,
                stored=DependencyPath("./Inner.ctl", False),
            ),
        ),
        owned_by=(),
        used_by=(),
        status=TypedefStatus.TYPEDEF,
        saved_default=None,
    )


@pytest.mark.parametrize("verbose", [False, True])
def test_a_ctl_writes_type_then_types_then_uses(verbose: bool) -> None:
    inner = LVType(
        LVTypeKind.CLUSTER,
        typedef_name="Inner.ctl",
        typedef_path="./Inner.ctl",
        fields=[ClusterField(name="A", type=_DBL, labelled=True)],
    )
    root = LVType(
        LVTypeKind.ARRAY,
        underlying_type="Array",
        element_type=inner,
        dimensions=1,
    )
    text = render_lvnet_typedef(_control(root), verbose=verbose)
    assert text.splitlines() == [
        "control-file 'Cfg.ctl' with (status=type-def):",
        "  type : Array{TypeDef{'Inner.ctl'}} ; default ?",
        "  types:",
        "    type 'Inner.ctl' : Cluster{'A' : DBL}",
        "  uses:",
        "    type-def 'Inner.ctl' with (path=\"./Inner.ctl\")",
    ]
    back = read_control_file(text, "/p/Cfg.ctl")
    assert back.uses[0].stored == DependencyPath("./Inner.ctl", False)
    assert render_lvnet_typedef(back, verbose=verbose) == text
