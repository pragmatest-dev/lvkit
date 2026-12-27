"""A NaN or infinite floating-point value in describe / MCP JSON is the string
``"NaN"``, ``"Infinity"`` or ``"-Infinity"``: JSON has no number for them, and a
bare ``NaN`` makes strict parsers (JavaScript, jq, Go) reject the whole file."""

from __future__ import annotations

import json

import pytest

from lvkit.graph import load_vi_by_path
from lvkit.graph.interface_order import WiringRequirement
from lvkit.graph.netlist import (
    ConnectorPane,
    ConnectorPaneTerminal,
    NetlistModule,
    build_netlist_from_graph,
    netlist_to_dict,
    render_lvnet,
)
from lvkit.graph.netlist_json import typedef_to_dict
from lvkit.graph.typedef import TypedefField, TypedefInfo
from lvkit.load_mode import LoadMode
from lvkit.models import LVType, LVTypeKind
from tests.samples import SAMPLES_ROOT

DBL = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumFloat64")
_GET_SGL = SAMPLES_ROOT / "JSONtext/support/Get SGL.vi"


def _strict(payload: object) -> dict:
    """The payload written as strict JSON and read back."""
    return json.loads(json.dumps(payload, allow_nan=False))


def _pane_input(name: str, index: int, default: float) -> ConnectorPaneTerminal:
    return ConnectorPaneTerminal(
        name=name,
        type="DBL",
        direction="input",
        index=index,
        wiring_requirement=WiringRequirement.RECOMMENDED,
        default=default,
        lv_type=DBL,
    )


def test_pane_defaults_that_are_not_finite_are_strings() -> None:
    module = NetlistModule(
        vi_name="m.vi",
        inputs=[],
        outputs=[],
        body=[],
        connector_pane=ConnectorPane(
            pattern_id=1,
            terminals=[
                _pane_input("nan", 0, float("nan")),
                _pane_input("inf", 1, float("inf")),
                _pane_input("-inf", 2, float("-inf")),
                _pane_input("finite", 3, 1.5),
            ],
        ),
    )
    terminals = _strict(netlist_to_dict(module, verbose=True))["connector_pane"][
        "terminals"
    ]
    assert [(t["name"], t["default"]) for t in terminals] == [
        ("nan", "NaN"),
        ("inf", "Infinity"),
        ("-inf", "-Infinity"),
        ("finite", 1.5),
    ]


def test_typedef_defaults_and_elements_that_are_not_finite_are_strings() -> None:
    info = TypedefInfo(
        key="/p/T.ctl",
        name="T.ctl",
        root_type=DBL,
        default=float("nan"),
        fields=(
            TypedefField(name="x", lv_type=DBL, default=float("-inf"), fields=()),
            TypedefField(name="y", lv_type=DBL, default=2.0, fields=()),
        ),
        uses=(),
        owned_by=(),
        used_by=(),
        elements=(float("inf"), 0.25),
    )
    payload = _strict(typedef_to_dict(info))
    assert payload["default"] == "NaN"
    assert payload["elements"] == ["Infinity", 0.25]
    assert [(f["name"], f["default"]) for f in payload["fields"]] == [
        ("x", "-Infinity"),
        ("y", 2.0),
    ]


@pytest.mark.needs_samples
def test_get_sgl_nan_default_is_strict_json_and_lvnet_is_unchanged() -> None:
    """JSONtext's Get SGL.vi: input 'Data Type (default value)' defaults to NaN."""
    if not _GET_SGL.exists():
        pytest.skip(f"sample corpus VI not present: {_GET_SGL}")
    graph, key = load_vi_by_path(_GET_SGL, LoadMode.MINIMAL, layout=False)
    module = build_netlist_from_graph(graph, key)
    for verbose in (False, True):
        terminals = _strict(netlist_to_dict(module, verbose=verbose))["connector_pane"][
            "terminals"
        ]
        default = next(
            t["default"] for t in terminals if t["name"] == "Data Type (default value)"
        )
        assert default == "NaN"
    assert "default NaN" in render_lvnet(module, display_name=_GET_SGL.name)
