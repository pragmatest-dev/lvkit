"""What describe, terse and verbose lvnet and JSON print for three nodes, each from
a tiny VI built as the heap XML the parser reads (spec §7): an Event Filter Node, a
border node of a class lvkit does not map, and an Express VI call with its
configuration, and the round trip of the text."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit import embedded_instances
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from tests.error_diagrams import (
    BOOL,
    I32,
    REQUIRED,
    ErrorViews,
    Project,
    Vi,
    project,  # noqa: F401  (the fixture)
)
from tests.event_diagrams import event_loop_vi
from tests.lvnet_lossless import assert_lossless
from tests.lvnet_names import inline_named_types
from tests.structure_diagrams import (
    I32 as STRUCTURE_I32,
)
from tests.structure_diagrams import (
    constant,
    fp_terminal,
    front_panel_xml,
    increment,
    load,
    root_diagram,
    srn,
    term,
    wire,
)
from tests.test_embedded_instances import _names_bin


def _instance_json(body: object, uid: str) -> dict:
    """The JSON entry of the node ``uid``, wherever it sits in the body."""
    if isinstance(body, dict):
        if body.get("uid") == uid and body.get("kind") == "instance":
            return body
        for item in body.values():
            found = _instance_json(item, uid)
            if found:
                return found
    elif isinstance(body, list):
        for item in body:
            found = _instance_json(item, uid)
            if found:
                return found
    return {}


def _assert_round_trips(views: ErrorViews, name: str) -> None:
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    assert_lossless(views.module, rebuilt, name)
    assert render_lvnet(rebuilt, display_name=name, verbose=True) == views.lvnet


# ---------------------------------------------------------------------------
# Event Filter Node
# ---------------------------------------------------------------------------

_FILTER_CLUSTER = (
    "Cluster{'Source' : U32, 'Type' : U32, 'Time' : U32, 'VIRef' : U32, "
    "'Discard?' : Boolean}"
)


def test_an_event_filter_node_is_its_own_kind_with_its_cluster_hidden(
    project: Project,  # noqa: F811
) -> None:
    project.add(event_loop_vi())
    views = project.views("Events.vi")
    assert inline_named_types(views.diagram, views.lvnet).splitlines()[19:26] == [
        "        case this-vi 'Panel Close?':",
        "          event-data-node#150:",
        f"            in @0 : {_FILTER_CLUSTER} unwired ; default ?",
        "          event-filter-node#153 with (object=[@0, @1], rows=[@2]):",
        f"            out @0 : {_FILTER_CLUSTER} with (hidden=True)",
        f"            in @1 : {_FILTER_CLUSTER} with (hidden=True)",
        "            in 'Discard?'@2 : Boolean with (constant=#180) = False",
    ]
    assert views.terse.splitlines()[33:36] == [
        "          event-filter-node#153:",
        "            in 'Discard?' : Boolean = False",
        "          front-panel::'Closed' = True",
    ]
    _assert_round_trips(views, "Events.vi")


def test_an_event_filter_node_in_json_and_describe(
    project: Project,  # noqa: F811
) -> None:
    project.add(event_loop_vi())
    views = project.views("Events.vi")
    node = _instance_json(views.json["body"], "153")
    assert node["settings"] == {
        "object": [0, 1],
        "rows": [2],
        "label": None,
        "label-visible": None,
        "caption": None,
    }
    assert [i["terminal"] for i in node["inputs"]] == ["Discard?"]
    assert [o["terminal"] for o in node["outputs"]] == ["0"]
    assert views.describe.split("    Frame [2] Panel Close?:\n")[1].splitlines()[
        :5
    ] == [
        "      Event Data Node",
        "      Event Data Node",
        "      (unnamed): TF = True",
        "      (unnamed): TF = True",
        "      (unnamed): TF = False",
    ]


# ---------------------------------------------------------------------------
# A border node of a class lvkit does not map
# ---------------------------------------------------------------------------


def _unmapped_border_node(tmp_path: Path):  # noqa: ANN202
    """An In Place Element Structure holding one node the file stores with a pair
    object (``<poser>``) whose class is no border node class lvkit maps: an
    Increment node (class ``prim``) with a constant on its input."""
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml({30: "x"}, {31: "y"}, pane={0: 30, 1: 31}), encoding="utf-8"
    )
    node = increment(150)
    node = (
        node[: -len("</SL__arrayElement>")] + '<poser uid="119" /></SL__arrayElement>'
    )
    joins = (
        '<SL__arrayElement class="signal" uid="140"><termList elements="2">'
        '<SL__arrayElement uid="161" /><SL__arrayElement uid="153" />'
        "</termList></SL__arrayElement>"
    )
    structure = (
        '<SL__arrayElement class="decomposeRecomposeStructure" uid="100">'
        '<termList elements="2">'
        + term(101, '<dco uid="102" />')
        + term(103, '<dco uid="204" />')
        + "</termList>"
        '<diagramList elements="1"><SL__arrayElement class="diag" uid="110">'
        '<zPlaneList elements="0" />'
        f'<nodeList elements="2">{node}'
        f"{srn(160, [constant(161, STRUCTURE_I32, 3)])}</nodeList>"
        f'<signalList elements="1">{joins}</signalList>'
        "</SL__arrayElement></diagramList></SL__arrayElement>"
    )
    xml = root_diagram(
        [structure],
        [
            srn(800, [fp_terminal(5030, 30), fp_terminal(5031, 31)]),
            '<SL__arrayElement uid="100" />',
        ],
        [wire(901, 5030, 101), wire(902, 103, 5031)],
    )
    return load(tmp_path, xml)


def test_a_border_node_of_an_unmapped_class_is_named_by_a_question_mark(
    tmp_path: Path,
) -> None:
    views = _unmapped_border_node(tmp_path)
    assert views.diagram == (
        "    in-place-element#100:\n"
        "      tunnel out0 : I32\n"
        "      border-node ?#150 with (side=?, pair=#119, stored-class='prim'):\n"
        "        out 'x+1'@0 : I32\n"
        "        in 'x'@1 : I32 with (constant=#161) = 3\n"
        "    front-panel::'y' = in-place-element#100::out0"
    )
    assert views.terse.split("  block-diagram:\n")[1] == (
        "    in-place-element#100:\n"
        "      tunnel out0 : I32\n"
        "      border-node ?#150 with (side=?, pair=#119, stored-class='prim'):\n"
        "        out 'x+1' : I32\n"
        "        in 'x' : I32 = 3\n"
        "    front-panel::'y' = in-place-element#100::out0"
    )


def test_an_unmapped_border_node_in_json_and_round_trip(tmp_path: Path) -> None:
    views = _unmapped_border_node(tmp_path)
    node = _instance_json(views.json["body"], "150")
    assert node["name"] == "?"
    assert node["settings"] == {
        "side": None,
        "pair": "119",
        "stored-class": "prim",
        "label": None,
        "label-visible": None,
        "caption": None,
    }
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    assert_lossless(module, rebuilt, "T.vi")
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == views.lvnet


# ---------------------------------------------------------------------------
# An Express VI call
# ---------------------------------------------------------------------------


def _bytes(*values: int) -> str:
    """Stored default bytes as the XML holds them."""
    return "".join(f"&amp;#x{value:02x};" for value in values)


def _original_path(original: str) -> str:
    """The ``VITS`` block of an embedded copy: the ``_OriginalInstancePath`` tag
    names the VI the copy was made from."""
    return (
        '<VITS><Section Index="0" Format="inline">'
        '<LVVariant Name="_OriginalInstancePath"><DataFill>'
        '<Path Ident="PTH0" TpVal="0"><String>&lt;vilib&gt;</String>'
        "<String>express</String>"
        f"<String>{original}</String></Path></DataFill></LVVariant>"
        "</Section></VITS>"
    )


def _express_views(
    project: Project,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    original: str = "subElapsed.vi",
    auto_reset: int = 1,
    time_target: int = 5,
) -> ErrorViews:
    """A caller whose one call is an embedded copy of the VI ``original`` (name
    ``0`` in the caller's ``VINS`` block), saved with the control values
    ``time_target`` and ``auto_reset`` (Reset keeps its saved value False)."""
    copy = Vi("copy.vi")
    copy.control(
        "Time Target (s)", I32, REQUIRED, default_data=_bytes(0, 0, 0, time_target)
    )
    copy.control(
        "Auto Reset",
        BOOL,
        REQUIRED,
        ddo_class="stdBool",
        default_data=_bytes(auto_reset),
    )
    copy.control("Reset", BOOL, REQUIRED, ddo_class="stdBool", default_data=_bytes(0))
    copy.indicator("Time has Elapsed", BOOL, ddo_class="stdBool")
    bd, fp, main = copy.files()
    saved = tmp_path / "copy"
    saved.mkdir()
    (saved / "vi_BDHb.xml").write_text(bd, encoding="utf-8")
    (saved / "vi_FPHb.xml").write_text(fp, encoding="utf-8")
    (saved / "vi.xml").write_text(
        main.replace("</RSRC>", _original_path(original) + "</RSRC>"),
        encoding="utf-8",
    )
    caller = Vi("Caller.vi")
    caller.call(
        "0",
        [
            ("Time Target (s)", 0, I32, False),
            ("Auto Reset", 1, BOOL, False),
            ("Reset", 2, BOOL, False),
            ("Time has Elapsed", 3, BOOL, True),
        ],
    )
    project.add(caller)
    slot = tmp_path / "_xml" / "Caller_vi"
    vins = (
        '<VINS><Section Index="0" Format="bin" File="vi_VINS0.bin" />'
        '<Section Index="1" Format="bin" File="vi_VINS1.bin" /></VINS>'
    )
    main_xml = slot / "vi.xml"
    main_xml.write_text(
        main_xml.read_text(encoding="utf-8").replace("</RSRC>", vins + "</RSRC>"),
        encoding="utf-8",
    )
    (slot / "vi_VINS0.bin").write_bytes(_names_bin(["0"]))
    (slot / "vi_VINS1.bin").write_bytes(b"embedded")
    monkeypatch.setattr(
        "lvkit.embedded_instances.extract_vi_xml",
        lambda _path, roots=None: (
            saved / "vi_BDHb.xml",
            saved / "vi_FPHb.xml",
            saved / "vi.xml",
        ),
    )
    return project.views("Caller.vi")


_USES = (
    "    subvi 'subElapsed.vi' "
    'with (path="<vilib>/express/subElapsed.vi", missing=True)'
)


def test_an_express_vi_call_writes_the_values_its_copy_saves(
    project: Project,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    views = _express_views(project, tmp_path, monkeypatch)
    call = (
        "    express-vi 'subElapsed.vi'#108 "
        "with (configuration=Cluster('Time Target (s)'=5, 'Auto Reset'=True)):\n"
        "      in 'Time Target (s)' : I32 unwired ; default 5\n"
        "      in 'Auto Reset' : Boolean unwired ; default True\n"
        "      in 'Reset' : Boolean unwired\n"
        "      out 'Time has Elapsed' : Boolean"
    )
    verbose_call = (
        "    express-vi 'subElapsed.vi'#108 "
        "with (configuration=Cluster('Time Target (s)'=5, 'Auto Reset'=True)):\n"
        "      in 'Time Target (s)'@0 : I32 unwired ; default 5\n"
        "      in 'Auto Reset'@1 : Boolean unwired ; default True\n"
        "      in 'Reset'@2 : Boolean unwired\n"
        "      out 'Time has Elapsed'@3 : Boolean"
    )
    assert views.diagram == verbose_call
    assert views.terse.split("  uses:\n")[1] == f"{_USES}\n  block-diagram:\n{call}"
    _assert_round_trips(views, "Caller.vi")


def test_an_express_vi_call_in_json_and_describe(
    project: Project,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    views = _express_views(project, tmp_path, monkeypatch)
    node = _instance_json(views.json["body"], "108")
    assert node["settings"] == {
        "configuration": "Cluster('Time Target (s)'=5, 'Auto Reset'=True)",
        "label": None,
        "label-visible": None,
        "caption": None,
        "pattern": None,
    }
    assert views.describe.split("## Operations\n")[1] == (
        "subElapsed.vi(Time Target (s), Auto Reset, Reset) -> Time has Elapsed"
    )


def test_an_express_vi_call_with_every_control_at_its_default_has_no_setting(
    project: Project,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    views = _express_views(project, tmp_path, monkeypatch, auto_reset=0, time_target=0)
    assert views.diagram.splitlines()[0] == "    express-vi 'subElapsed.vi'#108:"
    _assert_round_trips(views, "Caller.vi")
    node = _instance_json(views.json["body"], "108")
    assert node["settings"]["configuration"] is None


@pytest.mark.parametrize(
    "original",
    ["subElapsed.vi", "subElapsedTime.vi"],
    ids=["no catalog Python", "catalog Python"],
)
def test_an_express_vi_copy_that_cannot_be_read_is_a_problem_and_a_gap(
    project: Project,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    original: str,
) -> None:
    """The settings are in the copy, so the catalog's Python (Elapsed Time) can't run
    without it either: its defaults are not what the dialog was set to."""
    parse_vi = embedded_instances.parse_vi

    def failing(*args: object, **kwargs: object):
        if Path(str(kwargs.get("source_override"))).name == "0":
            raise ValueError("block diagram heap is damaged")
        return parse_vi(*args, **kwargs)

    monkeypatch.setattr(embedded_instances, "parse_vi", failing)
    views = _express_views(project, tmp_path, monkeypatch, original=original)

    reason = (
        "the copy of the VI saved in this VI's own file for this call "
        f"(instance 0 of {original}) could not be read: "
        "ValueError: block diagram heap is damaged"
    )
    assert [p.reason for p in views.graph.problems()] == [reason]
    assert views.diagram.splitlines()[0] == (
        f"    express-vi '{original}'#108 "
        'with (configuration=?(reason="block diagram heap is damaged")):'
    )
    package = project.generate("Caller.vi")
    assert [gap.reason for gap in package.gaps] == [reason]
    with pytest.raises(NotImplementedError, match="heap is damaged"):
        package.function()


def test_a_call_of_a_malleable_vi_copy_stays_a_subvi(
    project: Project,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    views = _express_views(project, tmp_path, monkeypatch, original="Adapt.vim")
    assert views.diagram.splitlines()[0].startswith("    subvi 'Adapt.vim'#108")
    assert "express-vi" not in views.lvnet
    assert "configuration" not in views.lvnet
