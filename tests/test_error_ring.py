"""An Error Ring's error out is the error it is configured with, decoded from its
``<StateData>`` (``parser/error_ring.py``; the field layout and its receipts are
in ``docs/_internal/design/labview-binary-format.md``, "Error Ring"). NI's page
(labview-api-ref, vi-lib/errorring/error-ring-xnode.html) names its parts: the
error or warning, the call chain, the code and a description that may take
Format Into String specifiers, one ring input each.

Each test builds a tiny diagram (the ring wired to the VI's error out), checks
every view and runs the generated Python.
"""

from __future__ import annotations

import re

import pytest

from lvkit.graph import load_vi_by_path
from lvkit.graph.models import PrimitiveNode
from lvkit.load_mode import LoadMode
from lvkit.parser.error_ring import (
    ERROR_RING_PATH,
    ErrorRing,
    ErrorRingFormatInput,
    decode_error_ring,
)
from lvkit.parser.td_pool import RawTD
from lvkit.render import render_vi
from tests.error_diagrams import (
    I32,
    REQUIRED,
    STR,
    ErrorViews,
    Project,
    Vi,
    json_body,
    project,  # noqa: F401  (the fixture)
)
from tests.samples import SAMPLES_ROOT

NAME = "Ring.vi"


def _string(text: str) -> bytes:
    data = text.encode()
    return len(data).to_bytes(4, "big") + data


def _state(
    code: int,
    description: str,
    *,
    category: str = "Custom",
    error: bool = True,
    call_chain: bool = True,
    inputs: int = 0,
) -> str:
    """The ``<StateData>`` of a ring; each format input gets the record of the
    one input of ``_FORMAT_RING``."""
    label = f"{code}: {description}"
    blob = (
        _string(label)
        + _string(label)
        + code.to_bytes(4, "big", signed=True)
        + _string(category)
        + _string(description)
        + bytes([error])
        + inputs.to_bytes(4, "big")
        + _input_record() * inputs
        + bytes([call_chain, 1])
    )
    return blob.hex().upper()


def _input_record() -> bytes:
    """The bytes of ``_FORMAT_RING``'s one format input: after its four strings,
    code, error byte and input count, before its two closing bytes."""
    data = bytes.fromhex(_FORMAT_RING)
    pos = 0
    for field in ("string", "string", "code", "string", "string"):
        size = 4 if field == "code" else 4 + int.from_bytes(data[pos : pos + 4], "big")
        pos += size
    return data[pos + 5 : -2]


# Real rings. configurable-dqmh-example ConfigurableQMH/Main.vi: code 5002,
# "%s Module was unable to synchronize events.", one format input.
_FORMAT_RING = (
    "00000027353030323A202573204D6F64756C652077617320756E61626C6520746"
    "F2073796E6368722E2E2E00000031353030323A202573204D6F64756C652077617320756E616"
    "26C6520746F2073796E6368726F6E697A65206576656E74732E0000138A00000006437573746"
    "F6D0000002B2573204D6F64756C652077617320756E61626C6520746F2073796E6368726F6E6"
    "97A65206576656E74732E0100000001140080000000000100080030FFFFFFFF0001000000000"
    "000000000000101"
)
# actor-framework _Message Maker/_support/Wire FP Controls to Accessor
# UnBundler.vi: code 6005, a warning.
_WARNING_RING = (
    "0000002A363030353A204174747269627574657320646F6E2774206D617463682056492070"
    "726F746F74792E2E2E0000002A363030353A204174747269627574657320646F6E2774206D"
    "617463682056492070726F746F747970652E0000177500000006437573746F6D0000002441"
    "74747269627574657320646F6E2774206D617463682056492070726F746F747970652E0000"
    "0000000101"
)


def _views_and_run(
    project: Project,  # noqa: F811
    state: str,
    *args: str,
) -> tuple[ErrorViews, object, str]:
    """Build the ring diagram, return its views, the error its function returns
    for the string inputs ``args``, and the generated source."""
    vi = Vi(NAME)
    out = vi.error_out()
    controls = [vi.control(f"name {i}", STR, REQUIRED) for i in range(len(args))]
    ring = vi.error_ring(state, len(args))
    for i, control in enumerate(controls):
        vi.wire(control, ring[f"parameter {i}"])
    vi.wire(ring["error out"], out)
    project.add(vi)
    views = project.views(NAME)
    package = project.generate(NAME)
    return views, package.function(*args).error_out, package.source


def test_the_views_show_the_ring_as_one_node(project: Project) -> None:  # noqa: F811
    views, _, _ = _views_and_run(project, _FORMAT_RING, "Mod")
    assert views.diagram == (
        "    function 'Error Ring'#110:\n"
        "      out 'error out'@0 : Error\n"
        "      in 'parameter 0'@1 : String = front-panel::'name 0'\n"
        "    front-panel::'error out' = 'Error Ring'#110::'error out'"
    )
    assert views.describe_body() == (
        "\n  ring(name 0: String) -> error out: Error\n\n"
        "## Properties\n  lock_state: unlocked\n\n"
        "## Inputs\n  name 0: String (required)\n\n"
        "## Outputs\n  error out: Error\n\n"
        "## Operations\nError Ring"
    )
    assert views.terse.endswith(
        "  block-diagram:\n"
        "    function 'Error Ring'#110:\n"
        "      out 'error out' : Error\n"
        "      in 'parameter 0' : String = front-panel::'name 0'\n"
        "    front-panel::'error out' = 'Error Ring'#110::'error out'"
    )
    assert json_body(views) == (
        '[{"inputs":[{"index":1,"name":"parameter 0","net":{"control"'
        ':"name 0","description":"","terminal_uid":"104"},"type":"Str'
        'ing"}],"kind":"function","name":"Error Ring","outputs":[{"ne'
        't":{"description":"","node":"110","terminal":"error out"},"r'
        'ead":true,"type":"Error"}],"qualified_name":"Error Ring","ui'
        'd":"110"}]'
    )


def _statement(source: str) -> str:
    """The one statement of the generated function that sets the ring's error."""
    [line] = [
        text.strip() for text in source.splitlines() if text.startswith("    error = ")
    ]
    return line


_TWO_INPUTS = _state(5000, "%s and %s", inputs=2)


@pytest.mark.parametrize(
    ("state", "args", "statement", "expected"),
    [
        (
            _FORMAT_RING,
            ("Mod",),
            "error = LabVIEWError(code=5002, message='%s Module was unable to "
            "synchronize events.' % (name_0,), status=True)",
            (True, 5002, "", "Mod Module was unable to synchronize events."),
        ),
        (
            _TWO_INPUTS,
            ("a", "b"),
            "error = LabVIEWError(code=5000, message='%s and %s' % (name_0, name_1),"
            " status=True)",
            (True, 5000, "", "a and b"),
        ),
        (
            _WARNING_RING,
            (),
            "error = LabVIEWError(code=6005, message=\"Attributes don't match VI "
            'prototype.", status=False)',
            (False, 6005, "", "Attributes don't match VI prototype."),
        ),
        (
            _state(6007, "No class.", call_chain=False),
            (),
            "error = LabVIEWError(code=6007, source='<err>No class.', status=True)",
            (True, 6007, "<err>No class.", ""),
        ),
    ],
    ids=["one-input", "two-inputs", "warning", "call-chain-excluded"],
)
def test_the_ring_is_its_error(
    project: Project,  # noqa: F811
    state: str,
    args: tuple[str, ...],
    statement: str,
    expected: tuple[bool, int, str, str],
) -> None:
    _, error, source = _views_and_run(project, state, *args)
    assert _statement(source) == statement
    assert (error.status, error.code, error.source, error.message) == expected  # type: ignore[attr-defined]


def test_an_ni_code_takes_nis_text(project: Project) -> None:  # noqa: F811
    _, error, source = _views_and_run(project, _state(7, "", category="LabVIEW"))
    assert _statement(source).startswith(
        "error = LabVIEWError(code=7, message='File not found."
    )
    assert (error.status, error.code) == (True, 7)  # type: ignore[attr-defined]
    assert error.message.startswith("File not found.")  # type: ignore[attr-defined]


def test_code_zero_is_no_error(project: Project) -> None:  # noqa: F811
    _, error, source = _views_and_run(project, _state(0, "", category="No Error"))
    assert _statement(source) == "error = None"
    assert error is None


@pytest.mark.parametrize(
    ("state", "inputs", "input_type", "reason"),
    [
        (
            "0000",
            0,
            STR,
            "Error Ring whose configuration (its StateData) does not decode",
        ),
        (
            _state(5000, "At %T", inputs=1),
            1,
            STR,
            "Error Ring description uses format specifier %T; only %s is converted",
        ),
        (
            _state(5000, "count %s", inputs=1),
            1,
            I32,
            "Error Ring input 1 is not a string",
        ),
        (
            _state(5000, "%s and %s", inputs=1),
            1,
            STR,
            "Error Ring has 1 inputs for 2 %s specifiers and 1 recorded format inputs",
        ),
        (
            _state(5000, "%s", inputs=1, call_chain=False),
            1,
            STR,
            "Error Ring with format inputs and the call chain excluded",
        ),
    ],
    ids=[
        "undecodable",
        "timestamp-specifier",
        "number-input",
        "input-count",
        "inputs-without-call-chain",
    ],
)
def test_a_ring_that_cannot_be_converted_is_a_gap(
    project: Project,  # noqa: F811
    state: str,
    inputs: int,
    input_type: int,
    reason: str,
) -> None:
    """Warned at generation, raised where the ring runs (its inputs unwired)."""
    vi = Vi(NAME)
    out = vi.error_out()
    ring = vi.error_ring(state, inputs, input_type)
    vi.wire(ring["error out"], out)
    project.add(vi)
    package = project.generate(NAME)
    assert reason in package.source
    with pytest.raises(NotImplementedError, match=re.escape(reason)):
        package.function()


_RECORDS_1639 = (
    "200080000000000100144030FFFFFFFF0A636C617373206E616D65000001000000000000"
    "00000001000000057769726564200080000000000100144030FFFFFFFF0A636C61737320"
    "6E616D65000001000000000000000000002000800000000001001A4030FFFFFFFF104465"
    "62756720416C696173202822222900000100000000000000000001000000057769726564"
    "2000800000000001001A4030FFFFFFFF10446562756720416C6961732028222229000001"
    "00000000000000000000"
)


def _ring_with_records(records: str, count: int, *, shows: bool = True) -> str:
    """A custom ring (code 1639) whose format-input region is ``records``."""
    blob = (
        _string("1639: x")
        + _string("1639: x")
        + (1639).to_bytes(4, "big")
        + _string("Custom")
        + _string("%s %s")
        + bytes([1])
        + count.to_bytes(4, "big")
        + bytes.fromhex(records)
        + bytes([1, shows])
    )
    return blob.hex().upper()


def test_the_format_records_decode() -> None:
    plain = ErrorRingFormatInput(
        head=0x14008000,
        descriptor=RawTD(0x30, 0, bytes.fromhex("FFFFFFFF")),
        unsettled=bytes.fromhex("0001") + bytes(9),
        string=None,
    )
    assert decode_error_ring(_FORMAT_RING) == ErrorRing(
        code=5002,
        description="%s Module was unable to synchronize events.",
        is_warning=False,
        include_call_chain=True,
        format_inputs=1,
        label="5002: %s Module was unable to synchr...",
        full_label="5002: %s Module was unable to synchronize events.",
        code_range="Custom",
        format_input_records=(plain,),
        shows_explanation=True,
    )
    assert decode_error_ring(_WARNING_RING) == ErrorRing(
        code=6005,
        description="Attributes don't match VI prototype.",
        is_warning=True,
        include_call_chain=True,
        format_inputs=0,
        label="6005: Attributes don't match VI prototy...",
        full_label="6005: Attributes don't match VI prototype.",
        code_range="Custom",
        shows_explanation=True,
    )
    # Bytes left over after the fields do not decode.
    assert decode_error_ring(_state(1, "x") + "00") is None
    assert decode_error_ring(None) is None


def test_the_records_of_a_ring_with_a_wired_string_decode() -> None:
    """Code 1639 (actor-framework ``Test Launch For Nested Actor Without
    Caller.vi``): two inputs stored as four records, a ``wired`` string after a
    set flag."""
    ring = decode_error_ring(_ring_with_records(_RECORDS_1639, 2))
    assert ring is not None
    assert ring.format_inputs == 2
    assert [
        (r.head, r.name, r.string) for r in ring.format_input_records
    ] == [
        (0x20008000, "class name", "wired"),
        (0x20008000, "class name", None),
        (0x20008000, 'Debug Alias ("")', "wired"),
        (0x20008000, 'Debug Alias ("")', None),
    ]
    assert ring.format_input_records[0].descriptor.type_code == 0x30
    assert ring.format_input_records[0].unsettled == bytes.fromhex("0001") + bytes(9)


def test_a_hidden_explanation_is_the_last_flag() -> None:
    """Rings stored with a bare-code label ("20") have the flag clear."""
    shown = decode_error_ring(_state(20, "x", category="LabVIEW"))
    assert shown is not None and shown.shows_explanation is True
    hidden = decode_error_ring(_ring_with_records("", 0, shows=False))
    assert hidden is not None and hidden.shows_explanation is False
    assert hidden.format_input_records == ()


def test_records_that_do_not_read_are_no_configuration() -> None:
    # Fewer records than the stored count.
    assert decode_error_ring(_ring_with_records(_RECORDS_1639[:64], 2)) is None
    # Records with a count of zero.
    assert decode_error_ring(_ring_with_records(_RECORDS_1639, 0)) is None


_MAKE_VI = SAMPLES_ROOT.joinpath(
    "actor-framework/Providers/MessageMakerProvider/"
    "_Message Maker/_Maker Classes/Concrete Message Scripter/Make.vi"
)


@pytest.mark.needs_samples
def test_a_ring_whose_link_record_is_in_the_raw_link_table() -> None:
    """Make.vi's XNXI record stays in the raw ``_LIbd.bin`` sidecar; both of its
    rings are named by it."""
    if not _MAKE_VI.exists():
        pytest.skip(f"sample corpus VI not present: {_MAKE_VI}")
    graph, vi_name = load_vi_by_path(_MAKE_VI, LoadMode.MINIMAL, layout=False)
    rings = sorted(
        (node.error_ring.code, node.xnode_library_path)
        for node in graph.iter_nodes(vi_name)
        if isinstance(node, PrimitiveNode) and node.error_ring is not None
    )
    assert rings == [(6001, ERROR_RING_PATH), (6002, ERROR_RING_PATH)]


_SAMPLES = SAMPLES_ROOT


@pytest.mark.needs_samples
@pytest.mark.parametrize(
    ("vi", "texts"),
    [
        (
            "actor-framework/Providers/MessageRescripter/Support/Find Target Actor.vi",
            ["#b4ab00", ">6007: Rescripting failed"],
        ),
        (
            "measurement-plugin-labview/Source/Runtime/Measurements/"
            "Measurement Plugin Service/Get User Interface Details.vi",
            [">Match Regular Expression<", ">regular expression<", ">whole match<"],
        ),
    ],
    ids=["error-ring", "match-regular-expression"],
)
def test_the_render_names_an_xnode_by_its_library(vi: str, texts: list[str]) -> None:
    """The render draws an Error Ring as the ring LabVIEW shows (its border and
    its stored label, ``test_error_ring_render.py``), and any other XNode with
    its displayName and its terminals' recorded names; never ``xNode``."""
    path = _SAMPLES / vi
    if not path.exists():
        pytest.skip(f"sample corpus VI not present: {path}")
    graph, vi_name = load_vi_by_path(path, LoadMode.MINIMAL, layout=True)
    svg = render_vi(graph, vi_name, interactive=False)
    assert svg is not None
    for text in texts:
        assert text in svg
    assert ">xNode<" not in svg
