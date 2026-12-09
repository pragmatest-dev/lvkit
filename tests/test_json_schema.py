"""The JSON Schema of the VI and control JSON: it is checked in, it describes every
key, and what lvkit writes validates against it."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from lvkit.graph import json_descriptions
from lvkit.graph.describe_typedef import describe_ctl_file
from lvkit.graph.netlist import build_netlist_from_graph
from lvkit.graph.netlist_json import ctl_schema, netlist_to_dict, vi_schema
from tests.samples import SAMPLES_ROOT
from tests.test_lvnet_roundtrip import _ROUND_TRIP_CASES, _load

_SCHEMAS = Path(__file__).resolve().parents[1] / "docs" / "reference" / "schemas"
_CTLS = [
    SAMPLES_ROOT / "DCAF-DAQModule/source/editor node/Permissions Enum.ctl",
    SAMPLES_ROOT
    / "ni-labview-icon-editor/vi.lib/LabVIEW Icon API/API_Test Settings.ctl",
]


def _validator(schema: dict) -> jsonschema.Draft202012Validator:
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(
        schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
    )


@pytest.mark.parametrize(
    ("name", "build"), [("vi", vi_schema), ("ctl", ctl_schema)]
)
def test_the_checked_in_schema_is_the_generated_one(name: str, build) -> None:
    on_disk = json.loads((_SCHEMAS / f"{name}.schema.json").read_text("utf-8"))
    assert on_disk == build()


def test_every_definition_and_property_note_names_something_the_schema_has() -> None:
    schemas = [vi_schema(), ctl_schema()]
    defs = {name for s in schemas for name in s["$defs"]}
    assert defs == set(json_descriptions.DESCRIPTIONS)
    properties = {
        (name, key)
        for s in schemas
        for name, d in s["$defs"].items()
        for key in d.get("properties", {})
    }
    assert not [
        k
        for k in json_descriptions.PROPERTY_DESCRIPTIONS
        if tuple(k.split(".", 1)) not in properties
    ]


# The definitions whose keys are written only for some kinds of node, structure or
# border, or only when they differ from their default.
_OPTIONAL_KEYS_DESCRIBED = [
    "Frame",
    "LoopOutputTunnel",
    "Node",
    "NodeInput",
    "NodeTerminalSource",
    "Structure",
    "StructureBorder",
    "StructureTerminalSource",
    "ConstantSource",
    "ControlSource",
    "FeedbackSource",
    "UnresolvedSource",
]


def test_every_key_written_only_for_some_records_has_a_description() -> None:
    defs = vi_schema()["$defs"]
    missing = [
        f"{name}.{key}"
        for name in _OPTIONAL_KEYS_DESCRIBED
        for key, shown in defs[name]["properties"].items()
        if key not in defs[name]["required"] and "description" not in shown
    ]
    assert not missing


def test_the_schema_rejects_what_lvkit_never_writes() -> None:
    validator = _validator(vi_schema())
    good = {
        "format": 2,
        "vi": "m.vi",
        "inputs": [],
        "outputs": [],
        "components": [],
        "body": [],
    }
    unknown_kind = {**good, "body": [{"kind": "no-such-kind"}]}
    wrong_type = {**good, "inputs": [{"name": 3, "type": {"kind": "I32"}}]}
    missing = {k: v for k, v in good.items() if k != "vi"}
    for bad in (unknown_kind, wrong_type, missing):
        assert list(validator.iter_errors(bad))


@pytest.mark.needs_samples
@pytest.mark.parametrize("vi_path", _ROUND_TRIP_CASES)
def test_the_json_of_a_vi_validates_against_the_schema(vi_path: Path) -> None:
    loaded = _load(vi_path)
    if loaded is None:
        pytest.skip(f"sample corpus VI not present: {vi_path}")
    graph, vi_name = loaded
    module = build_netlist_from_graph(graph, vi_name)
    validator = _validator(vi_schema())
    for verbose in (False, True):
        errors = list(validator.iter_errors(netlist_to_dict(module, verbose=verbose)))
        assert not errors, errors[0].message[:300]


@pytest.mark.needs_samples
@pytest.mark.parametrize("ctl", _CTLS)
def test_the_json_of_a_control_validates_against_the_schema(ctl: Path) -> None:
    if not ctl.exists():
        pytest.skip(f"sample corpus control not present: {ctl}")
    validator = _validator(ctl_schema())
    for verbose in (False, True):
        document = describe_ctl_file(ctl, fmt="json", verbose=verbose)
        errors = list(validator.iter_errors(document))
        assert not errors, errors[0].message[:300]
