"""Build a one-call VI around a vi.lib SubVI and run the Python lvkit generates.

``generate_call`` takes the SubVI's connector-pane indices and types exactly as a
caller wires them: every input index becomes a front-panel control of the caller,
every output index an indicator, each wired straight to the SubVI.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Any

from lvkit.codegen.builder import build_module
from lvkit.graph import InMemoryVIGraph
from lvkit.graph.models import VIContext, VINode, Wire
from lvkit.models import FPTerminal, LVType, LVTypeKind, Terminal
from tests.helpers import build_graph


def lv_type(underlying: str, rank: int = 0) -> LVType:
    scalar = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=underlying)
    if rank:
        return LVType(kind=LVTypeKind.ARRAY, element_type=scalar, dimensions=rank)
    return scalar


@dataclass
class Call:
    """The generated module's source and its callable."""

    source: str
    function: Callable[..., Any]
    graph: InMemoryVIGraph


def generate_call(
    vi_name: str,
    inputs: dict[int, tuple[str, str]],
    outputs: dict[int, tuple[str, str]],
) -> Call:
    """``inputs`` / ``outputs`` map a connector-pane index to ``(caller control
    or indicator name, underlying type)``; an underlying type ending in ``[]`` is
    a 1D array of the scalar before it. The caller's controls keep the order of
    ``inputs``."""

    def terminal_type(spec: str) -> LVType:
        if spec.endswith("[]"):
            return lv_type(spec[:-2], rank=1)
        return lv_type(spec)

    node_terminals: list[Terminal] = []
    controls: list[FPTerminal] = []
    indicators: list[FPTerminal] = []
    wires: list[Wire] = []
    for position, (index, (name, spec)) in enumerate(inputs.items()):
        fp = FPTerminal(
            id=f"fp:in{index}",
            index=position,
            direction="input",
            name=name,
            is_public=True,
            is_indicator=False,
            lv_type=terminal_type(spec),
        )
        controls.append(fp)
        node_terminals.append(
            Terminal(
                id=f"call:in{index}",
                index=index,
                direction="input",
                lv_type=terminal_type(spec),
            )
        )
        wires.append(
            Wire.from_terminals(
                from_terminal_id=fp.id, to_terminal_id=f"call:in{index}"
            )
        )
    for position, (index, (name, spec)) in enumerate(outputs.items()):
        fp = FPTerminal(
            id=f"fp:out{index}",
            index=position,
            direction="output",
            name=name,
            is_public=True,
            is_indicator=True,
            lv_type=terminal_type(spec),
        )
        indicators.append(fp)
        node_terminals.append(
            Terminal(
                id=f"call:out{index}",
                index=index,
                direction="output",
                lv_type=terminal_type(spec),
            )
        )
        wires.append(
            Wire.from_terminals(
                from_terminal_id=f"call:out{index}", to_terminal_id=fp.id
            )
        )
    node = VINode(
        id="call",
        vi_path="Caller.vi",
        name=vi_name,
        terminals=node_terminals,
        node_type="iUse",
    )
    context = VIContext(
        name="Caller.vi", inputs=controls, outputs=indicators, data_flow=wires
    )
    graph = build_graph(context, context.name, [node])
    source = build_module(context, context.name, graph=graph)
    namespace: dict[str, Any] = {}
    exec(compile(source, "Caller.vi", "exec"), namespace)
    return Call(source=source, function=namespace["caller"], graph=graph)


def _terminal_xml(uid: int, index: int, output: bool, type_id: int) -> str:
    flags = "<objFlags>1</objFlags>" if output else ""
    return f"""
      <SL__arrayElement class="term" uid="{uid}">
        <dco class="parm" uid="{uid + 100}">
          {flags}
          <paramIdx>{index}</paramIdx>
          <typeDesc>TypeID({type_id})</typeDesc>
        </dco>
      </SL__arrayElement>"""


def call_graph(
    tmp_path: Path,
    vi_path: list[str],
    inputs: dict[int, str],
    outputs: dict[int, str],
) -> tuple[InMemoryVIGraph, str]:
    """The graph of a caller VI whose block diagram is one SubVI node (uid 20)
    from ``vi_path`` (``["<vilib>", "Utility", "x.llb", "Name.vi"]``) with the
    given ``index -> scalar underlying type`` terminals, parsed from block-diagram
    XML as a real VI file would give it."""
    type_ids: dict[str, int] = {}
    for spec in [*inputs.values(), *outputs.values()]:
        type_ids.setdefault(spec, 20 + len(type_ids))
    terminals = [
        _terminal_xml(21 + n, index, output, type_ids[spec])
        for n, (index, output, spec) in enumerate(
            [(i, False, s) for i, s in inputs.items()]
            + [(i, True, s) for i, s in outputs.items()]
        )
    ]
    bd_xml = f"""<?xml version='1.0' encoding='utf-8'?>
<SL__rootObject class="oHExt" uid="1">
  <root class="diag" uid="2">
    <zPlaneList elements="0" />
    <nodeList elements="1">
      <SL__arrayElement class="iUse" uid="20">
        <termList elements="{len(terminals)}">{"".join(terminals)}
        </termList>
      </SL__arrayElement>
    </nodeList>
  </root>
</SL__rootObject>
"""
    comments = "".join(
        f"    <!-- TypeID {type_id}: {spec} -->\n" for spec, type_id in type_ids.items()
    )
    path_xml = "".join(f"<String>{escape(part)}</String>" for part in vi_path)
    main_xml = f"""<?xml version='1.0' encoding='utf-8'?>
<LVSR>
  <TM80>
{comments}  </TM80>
  <LIbd>
    <Section>
      <BDHP>
        <IUVI LinkSaveFlag="0">
          <LinkSaveQualName><String>{vi_path[-1]}</String></LinkSaveQualName>
          <LinkSavePathRef>{path_xml}</LinkSavePathRef>
          <LinkOffsetList><Offset>0x14</Offset></LinkOffsetList>
        </IUVI>
      </BDHP>
    </Section>
  </LIbd>
</LVSR>
"""
    (tmp_path / "Caller_BDHb.xml").write_text(bd_xml)
    (tmp_path / "Caller.xml").write_text(main_xml)
    graph = InMemoryVIGraph()
    graph.load_vi(tmp_path / "Caller_BDHb.xml")
    return graph, graph.list_vis()[0]
