"""A VI's own connector-pane terminals keep their Dynamic Dispatch mark (Flags
bit 15): the rule, the lvnet word on its front-panel lines and on a caller's
``uses:`` lines, the JSON requirement, and the round trip through lvnet."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from lvkit.graph.core import InMemoryVIGraph
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import (
    build_netlist_from_graph,
    netlist_to_dict,
    render_lvnet,
)
from lvkit.load_mode import LoadMode
from lvkit.parser.flags import get_wiring_rule
from lvkit.parser.front_panel import parse_connector_pane_types
from lvkit.parser.models import (
    ParsedConnectorPane,
    ParsedConnectorPaneSlot,
    ParsedWiringRule,
)
from lvkit.render.connector_pane import PaneTerminal, render_connector_pane
from tests.helpers import vi_key
from tests.samples import SAMPLES_ROOT

R = ParsedWiringRule
_CLASSES = SAMPLES_ROOT.joinpath("JKI-VI-Tester/source/Classes/TestCase")


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        (0x9000, R.DYNAMIC_DISPATCH),  # required + Dynamic Dispatch, input
        (0x9200, R.DYNAMIC_DISPATCH),
        (0x8900, R.DYNAMIC_DISPATCH),  # recommended + Dynamic Dispatch, output
        (0x8D0B, R.DYNAMIC_DISPATCH),
        (0x1000, R.REQUIRED),
        (0x0800, R.RECOMMENDED),
        (0x0000, R.OPTIONAL),
    ],
)
def test_flags_decode_to_the_wiring_rule(flags: int, expected: R) -> None:
    assert get_wiring_rule(flags) == expected


def test_a_connector_pane_slot_with_bit_15_is_dynamic_dispatch(
    tmp_path: Path,
) -> None:
    main_xml = tmp_path / "vi.xml"
    main_xml.write_text(
        """\
<LVSR>
 <VCTP><Section>
  <TypeDesc Type="Function" Flags="0x0000">
   <TypeDesc TypeID="9" Flags="0x9000"/>
   <TypeDesc TypeID="9" Flags="0x1000"/>
   <TypeDesc TypeID="9" Flags="0x0800"/>
   <TypeDesc TypeID="9" Flags="0x0000"/>
   <TypeDesc TypeID="9" Flags="0x8900"/>
  </TypeDesc>
  <TopLevel><TypeDesc Index="0" FlatTypeID="0"/></TopLevel>
 </Section></VCTP>
 <CONP><Section><TypeDesc TypeID="0"/></Section></CONP>
</LVSR>
""",
        encoding="utf-8",
    )
    pane = ParsedConnectorPane(
        pattern_id=0,
        slots=[
            ParsedConnectorPaneSlot(index=i, fp_dco_uid=str(i)) for i in range(5)
        ],
    )
    assert parse_connector_pane_types(main_xml, pane) == {
        0: R.DYNAMIC_DISPATCH,
        1: R.REQUIRED,
        2: R.RECOMMENDED,
        3: R.OPTIONAL,
        4: R.DYNAMIC_DISPATCH,
    }
    ET.parse(main_xml)


def _lvnet(vi: Path, *, verbose: bool) -> tuple[str, dict[str, Any]]:
    graph = InMemoryVIGraph()
    graph.load_vi(str(vi), LoadMode.MINIMAL, layout=False)
    name = vi_key(graph, vi.name)
    module = build_netlist_from_graph(graph, name)
    text = render_lvnet(
        module, display_name=graph.vi_display_name(name), verbose=verbose
    )
    return text, netlist_to_dict(module, verbose=True)


def _front_panel(text: str) -> list[str]:
    lines = text.splitlines()
    start = lines.index("  front-panel:") + 1
    end = next(i for i in range(start, len(lines)) if not lines[i].startswith("    "))
    return lines[start:end]


@pytest.mark.needs_samples
def test_id_vi_front_panel_lines_and_json() -> None:
    text, data = _lvnet(_CLASSES / "id.vi", verbose=False)
    assert _front_panel(text)[:6] == [
        "    in 'TestCase in'@11 : Class{'TestCase.lvclass'} dynamic-dispatch",
        "    in 'error in (no error)'@8 : Error",
        "    out 'TestCase out'@3 : Class{'TestCase.lvclass'} dynamic-dispatch",
        "    out 'id'@2 : String",
        "    out 'GUID'@1 : String",
        "    out 'error out'@0 : Error",
    ]
    terminals = data["connector_pane"]["terminals"]
    assert [
        (t["name"], t["direction"], t["required"], t["wiring_rule"])
        for t in terminals
    ] == [
        ("TestCase in", "input", True, "dynamic-dispatch"),
        ("error in (no error)", "input", False, "recommended"),
        ("TestCase out", "output", False, "dynamic-dispatch"),
        ("id", "output", False, "recommended"),
        ("GUID", "output", False, "recommended"),
        ("error out", "output", False, "recommended"),
    ]


@pytest.mark.needs_samples
def test_a_callers_uses_lines_show_dynamic_dispatch() -> None:
    text, _ = _lvnet(_CLASSES / "run.vi", verbose=True)
    lines = text.splitlines()
    at = next(i for i, x in enumerate(lines) if "defaultTestResult.vi'" in x)
    assert lines[at + 1 : at + 7] == [
        "      in 'TestCase in'@11 : Class{'TestCase.lvclass'} dynamic-dispatch",
        "      in 'resultStatusChangedEventRef'@10 : 'UserEventRefnum 1'",
        "      in 'error in (no error)'@8 : Error",
        "      out 'TestCase out'@3 : Class{'TestCase.lvclass'} dynamic-dispatch",
        "      out 'TestResult'@2 : Class{'TestResult.lvclass'}",
        "      out 'error out'@0 : Error",
    ]


@pytest.mark.needs_samples
@pytest.mark.parametrize(
    ("vi", "verbose"),
    [("id.vi", False), ("id.vi", True), ("run.vi", True)],
)
def test_dynamic_dispatch_round_trips_through_lvnet(vi: str, verbose: bool) -> None:
    text, _ = _lvnet(_CLASSES / vi, verbose=verbose)
    assert "dynamic-dispatch" in text
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert render_lvnet(rebuilt, display_name=_display(text), verbose=verbose) == text


def _display(text: str) -> str:
    first = text.splitlines()[0]
    return first.split("'")[1]


@pytest.mark.needs_samples
def test_a_vi_without_dynamic_dispatch_is_unchanged() -> None:
    text, data = _lvnet(_CLASSES / "run.vi", verbose=False)
    assert _front_panel(text)[:8] == [
        "    in 'TestCase in'@11 : Class{'TestCase.lvclass'} required",
        "    in 'TestResult in (None: Create New)'@10 : Class{'TestResult.lvclass'}",
        "    in 'RunGlobalSetup'@7 : Boolean",
        "    in 'RunGlobalTearDown'@5 : Boolean",
        "    in 'error in (no error)'@8 : Error",
        "    out 'TestCase out'@3 : Class{'TestCase.lvclass'}",
        "    out 'TestResult out'@2 : Class{'TestResult.lvclass'}",
        "    out 'error out'@0 : Error",
    ]
    assert data["connector_pane"]["terminals"][0]["required"] is True


def test_the_pane_drawing_weights_a_dynamic_dispatch_terminal_by_direction() -> None:
    """NI: Dynamic Dispatch Input (Required), Output (Recommended): the input's
    border is the required width, the output's the recommended width."""
    terminals = [
        PaneTerminal(0, "obj in", None, False, ParsedWiringRule.DYNAMIC_DISPATCH),
        PaneTerminal(1, "obj out", None, True, ParsedWiringRule.DYNAMIC_DISPATCH),
    ]
    svg = render_connector_pane(4801, terminals)
    widths = re.findall(
        r'stroke-width="([\d.]+)">\s*<title>obj (in|out)', svg
    )
    assert sorted((d, w) for w, d in widths) == [("in", "2.6"), ("out", "1.5")]
