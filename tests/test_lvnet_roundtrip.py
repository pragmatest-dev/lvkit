"""Losslessness round trip of the lvnet text.

``reconstruct_module(parse_lvnet(render_lvnet(module, verbose=True)))`` must equal
``module`` field by field (``assert_lossless``), on corpus VIs covering every
structure family (case, loops, shift registers, tunnels, sequences, disable
structures, event structures) and on synthetic constants whose strings hold
control characters, which must stay on one physical line
(``lvnet_literal_token`` escapes them).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph.core import InMemoryVIGraph
from lvkit.graph.lvnet_named_types import lvnet_ambiguous_named_types
from lvkit.graph.lvnet_parse import (
    LvnetParseError,
    parse_lvnet,
)
from lvkit.graph.lvnet_quoted import scan_quoted_literal, unescape_lvnet_string
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.models import Constant
from lvkit.graph.netlist import (
    NetlistConstant,
    NetlistModule,
    build_netlist_from_graph,
)
from lvkit.graph.netlist_models import (
    ConnectorPane,
    ConnectorPaneTerminal,
    NetlistBoundaryInput,
    WiringRequirement,
)
from lvkit.graph.render_lvnet import (
    _lvnet_const_value_str,
    lvnet_literal_token,
    render_lvnet,
)
from lvkit.models import ClusterField, LVType, LVTypeKind
from tests.corpus_graphs import load_corpus_vi
from tests.helpers import error_cluster_type
from tests.lvnet_lossless import assert_lossless

_JKI_SOURCE_ROOT = Path(".lvkit/cache/samples/JKI-VI-Tester/source")
_FLEX_ROOT = Path(".lvkit/cache/samples/lv-flex-channel-examples")
_AF_ROOT = Path(".lvkit/cache/samples/actor-framework")
_ICON_EDITOR_ROOT = Path(".lvkit/cache/samples/ni-labview-icon-editor")
_DCAF_ROOT = Path(".lvkit/cache/samples/DCAF-DAQModule")
_MEASUREMENT_PLUGIN_ROOT = Path(".lvkit/cache/samples/measurement-plugin-labview")

# A VI whose rendered lvnet text is expected to round-trip CLEANLY end to
# end -- node declarations/terminals/nets, case/for-loop/while-loop/shift-
# register/tunnel (increment 2), and flat-sequence/stacked-sequence/
# diagram-disable/conditional-disable/type-specialization/event-structure
# (increment 3, this pass). Same load recipe as
# tests/test_netlist_from_graph_parity.py's `_load`.
_ROUND_TRIP_CASES = [
    pytest.param(
        _JKI_SOURCE_ROOT / "Classes" / "TestLoader" / "loadTestsFromTestCase.vi",
        id="loadTestsFromTestCase",
    ),
    pytest.param(
        _JKI_SOURCE_ROOT / "Classes" / "TestCase" / "run.vi",
        id="TestCase_run",
    ),
    pytest.param(
        _JKI_SOURCE_ROOT / "Classes" / "TestSuite" / "run.vi",
        id="TestSuite_run",
    ),
    pytest.param(
        _JKI_SOURCE_ROOT / "Classes" / "TextTestRunner" / "run.vi",
        id="TextTestRunner_run",
    ),
    pytest.param(
        _FLEX_ROOT / "WaveGen" / "WaveGen.vi",
        id="WaveGen_diagram_disable_nested_case_feedback_node",
    ),
    pytest.param(
        _JKI_SOURCE_ROOT / "Menu Launch" / "VI Tester Menu Launch.vi",
        id="VI_Tester_Menu_Launch_flat_sequence",
    ),
    pytest.param(
        _JKI_SOURCE_ROOT
        / "User Interfaces"
        / "Graphical Test Runner"
        / "Graphical Test Runner - Main UI - .vi",
        id="Graphical_Test_Runner_Main_UI_event_structure",
    ),
    pytest.param(
        _JKI_SOURCE_ROOT / "Utilities" / "GetControlRef.vi",
        id="GetControlRef_nested_property",
    ),
    pytest.param(
        _AF_ROOT / "Tooling" / "Force Icon Editor to Unload.vi",
        id="Force_Icon_Editor_to_Unload_conditional_tunnel",
    ),
    pytest.param(
        _ICON_EDITOR_ROOT / "resource" / "plugins" / "lv_icon.vi",
        id="lv_icon_global_variables",
        marks=pytest.mark.xdist_group("lv_icon.vi"),
    ),
    pytest.param(
        _ICON_EDITOR_ROOT
        / "resource"
        / "plugins"
        / "NIIconEditor"
        / "Global Variables"
        / "Data.vi",
        id="Data_global_vi",
    ),
    pytest.param(
        _DCAF_ROOT / "source" / "module" / "execution" / "init.vi",
        id="DCAF_init_in_place_element_border_elements",
    ),
    pytest.param(
        _MEASUREMENT_PLUGIN_ROOT
        / "Source"
        / "Runtime"
        / "Clients"
        / "Session Management V1"
        / "Session Reservation"
        / "Initialize Sessions Impl.vi",
        id="Initialize_Sessions_Impl_in_place_element_border_elements",
    ),
    pytest.param(
        _DCAF_ROOT / "source" / "editor node" / "Callback Change Tag2.vi",
        id="Callback_Change_Tag2_in_place_element_array_border_nodes",
    ),
    # Case frame headers: an empty-string frame, several strings per frame, a
    # frame that matches values AND is the default, multi-value integer and
    # enum frames, open integer ranges, and control characters in a string
    # frame.
    pytest.param(
        _JKI_SOURCE_ROOT / "Utilities" / "Tree_Control_VIs" / "Item Indent.vi",
        id="Item_Indent_empty_string_frame",
    ),
    pytest.param(
        _JKI_SOURCE_ROOT / "Utilities" / "Expand Pathroot.vi",
        id="Expand_Pathroot_multi_string_frames",
    ),
    pytest.param(
        _ICON_EDITOR_ROOT
        / "resource"
        / "plugins"
        / "NIIconEditor"
        / "Miscellaneous"
        / "Key Down Up"
        / "KeyDown.vi",
        id="KeyDown_multi_value_and_control_char_frames",
    ),
    pytest.param(
        _ICON_EDITOR_ROOT
        / "resource"
        / "plugins"
        / "NIIconEditor"
        / "Miscellaneous"
        / "Write Error to File.vi",
        id="Write_Error_to_File_integer_default_frames",
    ),
    pytest.param(
        Path(".lvkit/cache/samples/JKI-EasyXML")
        / "Source"
        / "Fast Parser"
        / "Link XML Start Tags with End Tags.vi",
        id="Link_XML_Start_Tags_open_range_frames",
    ),
    pytest.param(
        _MEASUREMENT_PLUGIN_ROOT
        / "Source"
        / "Tests"
        / "Tests.Runtime"
        / "Measurement Server"
        / "Helpers"
        / "Write Environment Variable.vi",
        id="Write_Environment_Variable_call_library_function_node",
    ),
    pytest.param(
        Path(".lvkit/cache/samples/OpenG/extracted/File Group 0/user.lib/_OpenG.lib")
        / "largefile"
        / "largefile.llb"
        / "LF Write File (SGL)__ogtk.vi",
        id="LF_Write_File_SGL_call_library_function_node",
    ),
]


def _load(vi_path: Path) -> tuple[InMemoryVIGraph, str] | None:
    if not vi_path.exists():
        return None
    try:
        # load_vi_by_path returns load_vi's OWN key for vi_path -- never
        # re-derived from vi_path.name, which collides across same-named
        # VIs (e.g. TestCase.lvclass:run.vi vs TestSuite.lvclass:run.vi).
        return load_corpus_vi(vi_path)
    except Exception:
        return None


@pytest.mark.needs_samples
@pytest.mark.parametrize("vi_path", _ROUND_TRIP_CASES)
def test_netlist_round_trips_through_verbose_lvnet(vi_path: Path) -> None:
    """Build the real graph, render verbose lvnet text, parse it back, and
    compare the rebuilt model with the module's own field by field. A FAILURE
    here is the intended, informative signal of a real lvnet losslessness gap --
    not a broken test.
    """
    loaded = _load(vi_path)
    if loaded is None:
        pytest.skip(f"sample corpus VI not present: {vi_path}")
    graph, vi_name = loaded
    module: NetlistModule = build_netlist_from_graph(graph, vi_name)
    text = render_lvnet(module, display_name=vi_path.name, verbose=True)
    rebuilt = reconstruct_module(parse_lvnet(text))
    # ``assert_lossless`` compares a name that stands for two structures (§10.2,
    # e.g. a Variant-typed User Event data field, WaveGen.vi's `Event Data.ctl`)
    # by name alone.
    assert_lossless(module, rebuilt, vi_path.name)


def test_control_char_string_constant_round_trips_on_one_physical_line() -> None:
    """Focused, corpus-independent regression for the escaping fix itself
    (increment 4): a labeled ``constant`` node whose real value carries a
    CRLF, a tab, an embedded double-quote, and a literal backslash -- the
    exact shape of value that broke ``Graphical Test Runner - Main UI -
    .vi``'s round-trip (a CRLF splitting the ``constant ... = ...`` line
    across two physical lines, which then broke this line-oriented parser
    downstream) -- must render as ONE physical line and round-trip through
    ``parse_lvnet``/``reconstruct_module`` field for field.
    """
    control_char_value = 'Line one\r\nLine two\twith "quotes" and a \\backslash'
    escaped = lvnet_literal_token(control_char_value)

    const = NetlistConstant(
        uid="1",
        name="StatusText",
        occurrence=None,
        type="String",
        # render_netlist-parity text -- unused by render_lvnet.
        value=f"'{control_char_value}'",
        lvnet_value=escaped,
        lv_type=LVType(LVTypeKind.PRIMITIVE, underlying_type="String"),
    )
    module = NetlistModule(vi_name="Synthetic.vi", inputs=[], outputs=[], body=[const])

    text = render_lvnet(module, verbose=True)
    const_lines = [
        line for line in text.split("\n") if line.strip().startswith("constant ")
    ]
    # Phase 2: body items now nest under "block-diagram :" -- one level (2
    # spaces) deeper than the top level.
    assert const_lines == [f"    constant StatusText_1 : String = {escaped}"]

    assert_lossless(module, reconstruct_module(parse_lvnet(text)), "control char")


def test_an_error_constant_with_a_two_line_message_stays_on_one_line() -> None:
    """#239: an error cluster constant whose source text has a line break is
    written on one line (the break escaped) and reads back to the same text."""
    error = Constant(
        id="vi::1",
        value="{'status': True, 'code': 5300, 'source': 'first line\\nsecond line'}",
        lv_type=error_cluster_type(),
    )
    text_value = _lvnet_const_value_str(error)
    assert text_value == (
        "{'status': True, 'code': 5300, 'source': 'first line\\nsecond line'}"
    )
    const = NetlistConstant(
        uid="1",
        name="Failure",
        occurrence=None,
        type="Error",
        value=text_value,
        lvnet_value=text_value,
    )
    module = NetlistModule(vi_name="Synthetic.vi", inputs=[], outputs=[], body=[const])
    text = render_lvnet(module, verbose=True)
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert_lossless(module, rebuilt, "error constant")
    assert render_lvnet(rebuilt, verbose=True) == text


def test_an_error_constant_message_is_quoted_as_a_string_literal() -> None:
    """A real backslash in the message is escaped, so ``C:\\new`` never reads
    as a line break, and a quote in it never ends the literal."""
    error = Constant(
        id="vi::1",
        value="{'status': True, 'code': 7, 'source': 'C:\\\\new \"x\"'}",
        lv_type=error_cluster_type(),
    )
    assert _lvnet_const_value_str(error) == (
        "{'status': True, 'code': 7, 'source': 'C:\\\\new \"x\"'}"
    )


@pytest.mark.parametrize(
    "value",
    [
        "",
        "plain",
        'has "quotes" inside',
        "trailing backslash \\",
        "CRLF\r\nsplit across lines",
        "tab\there",
        "null\x00byte",
        "bell\x07and\x1fus",
    ],
)
def test_lvnet_string_literal_escape_unescape_round_trip(value: str) -> None:
    """``unescape_lvnet_string`` is the exact reverse of
    ``lvnet_literal_token`` (md §2.2/§10.3) -- the "reverse the escapes
    symmetrically" requirement -- for every control-char shape it's meant
    to cover, not just the corpus VI's own two literals."""
    token = lvnet_literal_token(value)
    assert "\n" not in token and "\r" not in token, (
        f"escaped token must stay on one physical line: {token!r}"
    )
    assert unescape_lvnet_string(token) == value


def test_scan_quoted_literal_skips_escaped_quote() -> None:
    """A value containing an escaped double-quote must not end the scan
    early at the ``\\"`` -- only a REAL (unescaped) closing quote does."""
    token = lvnet_literal_token('say "hi" please')
    assert token == '"say \\"hi\\" please"'
    end = scan_quoted_literal(token, 0)
    assert end == len(token)


def test_scan_quoted_literal_raises_on_unterminated_quote() -> None:
    with pytest.raises(LvnetParseError):
        scan_quoted_literal('"unterminated', 0)


def test_unescape_lvnet_string_rejects_malformed_escape() -> None:
    with pytest.raises(LvnetParseError):
        unescape_lvnet_string('"bad \\q escape"')


_AMBIGUOUS_TYPE_CASES = [
    pytest.param(
        _MEASUREMENT_PLUGIN_ROOT
        / "Source"
        / "Tests"
        / "Tests.Runtime"
        / "Measurement Server"
        / "Discovery"
        / "test_ResolveService_UpdateClusterId_ResolveServiceWorksWithoutError.vi",
        id="Discovery_test_names_two_structures",
    ),
    pytest.param(
        _MEASUREMENT_PLUGIN_ROOT
        / "Source"
        / "Tests"
        / "Tests.Runtime"
        / "Measurement Server"
        / "Session Management"
        / "Session Reservation"
        / "test_SessionReservationInfo_ReserveSessions_SessionReservedBooleanTrue.vi",
        id="SessionInformation_names_two_structures",
    ),
]


@pytest.mark.needs_samples
@pytest.mark.parametrize("vi_path", _AMBIGUOUS_TYPE_CASES)
def test_ambiguous_named_type_footnote_re_renders_identically(vi_path: Path) -> None:
    """A type name that stands for two structures gets one ``types :`` entry; the
    footnote lists only the types that entry spells, so the text re-renders
    byte-identically from its own parse."""
    loaded = _load(vi_path)
    if loaded is None:
        pytest.skip("sample absent")
    graph, key = loaded
    module = build_netlist_from_graph(graph, key)
    assert lvnet_ambiguous_named_types(module)
    text = render_lvnet(module, display_name=vi_path.name, verbose=True)
    again = render_lvnet(
        reconstruct_module(parse_lvnet(text)), display_name=vi_path.name, verbose=True
    )
    assert again == text


def test_a_typedef_field_named_with_a_semicolon_reads_back() -> None:
    """#239: the ``types :`` footnote's ``; <file>`` is found outside quotes, so
    a field named ``a ; b`` in a typedef is not cut there."""
    named = LVType(
        LVTypeKind.CLUSTER,
        typedef_name="Cfg.ctl",
        typedef_path="Cfg.ctl",
        fields=[ClusterField("a ; b", LVType(LVTypeKind.PRIMITIVE, "NumInt32"))],
    )
    module = NetlistModule(
        vi_name="Synthetic.vi",
        inputs=[
            NetlistBoundaryInput(name="settings", type_descriptor="Cfg", lv_type=named)
        ],
        outputs=[],
        connector_pane=ConnectorPane(
            pattern_id=None,
            terminals=[
                ConnectorPaneTerminal(
                    name="settings",
                    type="Cfg",
                    direction="input",
                    index=0,
                    wiring_requirement=WiringRequirement.UNKNOWN,
                    default=None,
                    lv_type=named,
                )
            ],
        ),
    )
    text = render_lvnet(module, verbose=True)
    assert "    type 'Cfg.ctl' : Cluster{'a ; b' : I32} ; ./Cfg.ctl" in text
    assert render_lvnet(reconstruct_module(parse_lvnet(text)), verbose=True) == text
