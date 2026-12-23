"""The front-panel diff (``diff/panel.py``): two tiny panels per case, built
from the parser's own dataclasses, and the VI diff that merges a control's panel
facts into its terminal's change (a VI built from tiny heaps)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from lvkit.diff.panel import PanelChange, diff_panels
from lvkit.graph import InMemoryVIGraph
from lvkit.graph.diff import (
    diff_to_dict,
    diff_uid,
    format_diff,
)
from lvkit.models import LVType, LVTypeKind
from lvkit.parser.layout import ClusterFieldGeom, ClusterGeom
from lvkit.parser.models import (
    ParsedFPControl,
    ParsedFPDecoration,
    ParsedFPGrouper,
    ParsedFPLabel,
    ParsedFPPane,
    ParsedFPPart,
    ParsedFPPartState,
    ParsedFPTabPage,
    ParsedFrontPanel,
)
from lvkit.render.front_panel.controls import control_value_bounds, resolve_glyph
from lvkit.render.front_panel.geometry import (
    build_boxes,
    build_groupers,
    place_panel,
)
from lvkit.render.style import Theme
from tests.structure_diagrams import (
    I32,
    STR,
    fp_terminal,
    main_xml,
    root_diagram,
    srn,
)

# ── panels built from the parser's dataclasses ────────────────────────────


_NUM = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
_STRING = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String")


def _ctrl(uid: str, name: str, bounds=(10, 20, 30, 120), **kw) -> ParsedFPControl:
    return ParsedFPControl(
        uid=uid, name=name, control_type="stdNum", bounds=bounds, **kw
    )


def _label(uid: str, text: str, bounds=(40, 20, 60, 120), **kw) -> ParsedFPLabel:
    return ParsedFPLabel(
        uid=uid,
        bounds=bounds,
        text=text,
        fg_color=kw.get("fg_color"),
        bg_color=None,
        starts_hidden=kw.get("starts_hidden", False),
        font_runs=[],
    )


def _deco(uid: str, bounds=(0, 0, 50, 50), image: int = -412) -> ParsedFPDecoration:
    return ParsedFPDecoration(
        uid=uid, bounds=bounds, image_res_id=image, fg_color=None, bg_color=None
    )


def _tab(uid: str, pages: dict[str, list]) -> ParsedFPControl:
    return ParsedFPControl(
        uid=uid,
        name="Tabs",
        control_type="tabControl",
        bounds=(100, 100, 300, 400),
        tab_pages=[
            ParsedFPTabPage(name=n, bounds=(0, 0, 200, 300), objects=objs)
            for n, objs in pages.items()
        ],
        tab_selected=0,
    )


def _panel(*objects) -> ParsedFrontPanel:
    return ParsedFrontPanel(
        controls=[o for o in objects if isinstance(o, ParsedFPControl)],
        panel_bounds=(0, 0, 600, 800),
        layout=ParsedFPPane(
            bounds=(0, 0, 600, 800), origin=(0, 0), objects=list(objects)
        ),
    )


def _lines(a: ParsedFrontPanel, b: ParsedFrontPanel) -> list[tuple[str, ...]]:
    """What each change says: kind, change, label, detail."""
    found = diff_panels(a, b).remaining()
    return [(c.kind, c.change, c.label, c.detail or "") for c in found]


def test_an_unchanged_panel_has_no_changes() -> None:
    a = _panel(_ctrl("5", "x"), _label("6", "hi"), _deco("7"))
    assert _lines(a, _panel(_ctrl("5", "x"), _label("6", "hi"), _deco("7"))) == []


def test_a_moved_control() -> None:
    a = _panel(_ctrl("5", "x", (883, 365, 903, 465)))
    b = _panel(_ctrl("5", "x", (883, 317, 903, 417)))
    assert _lines(a, b) == [
        ("control", "modified", "x", "moved (365, 883) → (317, 883)")
    ]


def test_a_resized_control() -> None:
    a = _panel(_ctrl("5", "x", (10, 20, 30, 120)))
    b = _panel(_ctrl("5", "x", (10, 20, 50, 160)))
    assert _lines(a, b) == [
        ("control", "modified", "x", "resized (100, 20) → (140, 40)")
    ]


def test_a_recoloured_control() -> None:
    part_a = ParsedFPPart(1, "cosm", (0, 0, 5, 5), fg_color="#112233")
    part_b = ParsedFPPart(1, "cosm", (0, 0, 5, 5), fg_color="#445566")
    a = _panel(_ctrl("5", "x", parts=[part_a]))
    b = _panel(_ctrl("5", "x", parts=[part_b]))
    assert _lines(a, b) == [
        ("control", "modified", "x", "part 1 foreground colour #112233 → #445566")
    ]


def test_two_parts_of_one_control_recoloured_are_two_named_facts() -> None:
    def parts(fg_frame: str | None, fg_text: str | None):
        return [
            ParsedFPPart(9, "cosm", (0, 0, 5, 5), fg_color=fg_frame),
            ParsedFPPart(10, "numLabel", (0, 0, 5, 5), fg_color=fg_text),
        ]

    a = _panel(_ctrl("5", "x", parts=parts("#FF0000", None)))
    b = _panel(_ctrl("5", "x", parts=parts("#64FF00", "#64FF00")))
    assert _lines(a, b) == [
        (
            "control",
            "modified",
            "x",
            "frame foreground colour #FF0000 → #64FF00; "
            "readout foreground colour default → #64FF00",
        )
    ]


def test_a_states_colour_that_changes_with_its_part_is_said_once() -> None:
    def pointer(colour: str) -> ParsedFPPart:
        state = ParsedFPPartState((0, 0, 5, 5), fg_color=colour)
        return ParsedFPPart(
            23, "bigMultiCosm", (0, 0, 5, 5), fg_color=colour, states=(state, state)
        )

    a = _panel(_ctrl("5", "x", parts=[pointer("#FF0000")]))
    b = _panel(_ctrl("5", "x", parts=[pointer("#64FF00")]))
    assert _lines(a, b) == [
        ("control", "modified", "x", "slider foreground colour #FF0000 → #64FF00")
    ]


def test_a_part_colour_only_the_after_side_records_is_default_to_colour() -> None:
    part_b = ParsedFPPart(16, "label", (0, 0, 5, 5), bg_color="#010203")
    a = _panel(_ctrl("5", "x", parts=[]))
    b = _panel(_ctrl("5", "x", parts=[part_b]))
    assert _lines(a, b) == [
        ("control", "modified", "x", "label background colour default → #010203")
    ]
    assert _lines(b, a) == [
        ("control", "modified", "x", "label background colour #010203 → default")
    ]


def _offset_panel(top: int, origin: tuple[int, int], *objects) -> ParsedFrontPanel:
    return ParsedFrontPanel(
        controls=[o for o in objects if isinstance(o, ParsedFPControl)],
        panel_bounds=(top, 0, top + 600, 800),
        layout=ParsedFPPane(
            bounds=(top, 0, top + 600, 800), origin=origin, objects=list(objects)
        ),
    )


def test_a_window_that_only_moved_gives_no_change() -> None:
    """Every object is read in the pane's content frame, so the window's place
    moves only the pane's top."""
    a = _offset_panel(0, (0, 0), _ctrl("5", "x"), _deco("7", (10, 20, 60, 24)))
    b = _offset_panel(48, (0, 0), _ctrl("5", "x"), _deco("7", (10, 20, 60, 24)))
    assert _lines(a, b) == []


def test_a_pane_that_only_scrolled_gives_no_change() -> None:
    a = _offset_panel(0, (0, 0), _ctrl("5", "x"), _deco("7"))
    b = _offset_panel(0, (14, 30), _ctrl("5", "x"), _deco("7"))
    assert _lines(a, b) == []


def test_a_window_that_only_resized_gives_no_change() -> None:
    a = _panel(_ctrl("5", "x"))
    b = ParsedFrontPanel(
        controls=[_ctrl("5", "x")],
        panel_bounds=(0, 0, 700, 800),
        layout=ParsedFPPane(
            bounds=(0, 0, 700, 800), origin=(0, 0), objects=[_ctrl("5", "x")]
        ),
    )
    assert _lines(a, b) == []


def test_two_decorations_of_one_shape_also_name_their_place() -> None:
    a = _panel(_deco("7", (0, 0, 3, 37), -503), _deco("8", (0, 50, 3, 87), -503))
    b = _panel(_deco("7", (0, 0, 3, 37), -503), _deco("8", (4, 50, 7, 87), -503))
    assert _lines(a, b) == [
        ("decoration", "modified", "line at (50, 4)", "moved (50, 0) → (50, 4)")
    ]


def test_a_control_whose_hidden_bit_flips() -> None:
    a = _panel(_ctrl("5", "x"))
    b = _panel(_ctrl("5", "x", starts_hidden=True))
    assert _lines(a, b) == [("control", "modified", "x", "starts hidden")]
    assert _lines(b, a) == [("control", "modified", "x", "no longer starts hidden")]


def test_a_control_moved_to_another_tab_page() -> None:
    a = _panel(_tab("9", {"One": [_ctrl("5", "x")], "Two": []}))
    b = _panel(_tab("9", {"One": [], "Two": [_ctrl("5", "x")]}))
    changes = diff_panels(a, b).remaining()
    assert [(c.label, c.detail) for c in changes] == [("x", 'tab page "One" → "Two"')]
    (change,) = changes
    assert [(s.structure, s.frame, s.values) for s in change.location_before or ()] == [
        ("9", 0, ("One",))
    ]
    assert [(s.structure, s.frame, s.values) for s in change.location_after or ()] == [
        ("9", 1, ("Two",))
    ]


def test_a_control_recreated_with_a_new_uid_is_matched_by_its_name() -> None:
    a = _panel(_ctrl("5", "x", (10, 20, 30, 120)))
    b = _panel(_ctrl("77", "x", (10, 30, 30, 130)))
    assert _lines(a, b) == [("control", "modified", "x", "moved (20, 10) → (30, 10)")]


def test_a_renamed_and_retyped_control_without_a_terminal() -> None:
    a = _panel(_ctrl("5", "x", lv_type=_NUM))
    b = _panel(_ctrl("5", "y", lv_type=_STRING))
    assert _lines(a, b) == [("control", "modified", "y", "x : I32 → y : String")]


def test_added_and_removed_controls() -> None:
    a = _panel(_ctrl("5", "x"))
    b = _panel(_ctrl("6", "y"))
    assert _lines(a, b) == [
        ("control", "added", "y", ""),
        ("control", "removed", "x", ""),
    ]


def test_cluster_fields_added_removed_renamed_retyped() -> None:
    num, string = _NUM, _STRING

    def cluster(*fields: ParsedFPControl) -> ParsedFPControl:
        return ParsedFPControl(
            uid="3",
            name="Config",
            control_type="stdClust",
            bounds=(0, 0, 90, 90),
            children=list(fields),
        )

    a = _panel(
        cluster(
            _ctrl("11", "gain", lv_type=num),
            _ctrl("12", "mode", lv_type=num),
            _ctrl("13", "gone", lv_type=num),
        )
    )
    b = _panel(
        cluster(
            _ctrl("11", "amplitude", lv_type=num),
            _ctrl("12", "mode", lv_type=string),
            _ctrl("14", "fresh", lv_type=num),
        )
    )
    assert _lines(a, b) == [
        ("field", "added", "Config.fresh", ""),
        ("field", "removed", "Config.gone", ""),
        ("field", "modified", "Config.amplitude", "gain → amplitude"),
        ("field", "modified", "Config.mode", "I32 → String"),
    ]


def _geom_cluster(*fields: tuple[str, str, tuple[float, float, float, float]]):
    """A 100 x 100 cluster whose fields (uid, name, value rect) have heap geometry."""
    return ParsedFPControl(
        uid="3",
        name="Config",
        control_type="stdClust",
        bounds=(0, 0, 100, 100),
        children=[_ctrl(uid, name, lv_type=_NUM) for uid, name, _ in fields],
        cluster_geom=ClusterGeom(
            100,
            100,
            tuple(ClusterFieldGeom(name, rect, None) for _, name, rect in fields),
        ),
    )


def test_a_field_change_points_at_the_fields_own_box() -> None:
    a = _panel(_geom_cluster(("11", "gain", (0, 0, 40, 20))))
    b = _panel(
        _geom_cluster(
            ("11", "gain", (0, 0, 40, 20)),
            ("12", "fresh", (10, 30, 50, 50)),
        )
    )
    (change,) = diff_panels(a, b).remaining()
    assert (change.kind, change.change, change.label) == (
        "field",
        "added",
        "Config.fresh",
    )
    assert change.bounds is not None
    x1, y1, x2, y2 = change.bounds
    assert (x2 - x1, y2 - y1) == (40, 20)
    assert change.bounds_before is None


def _labelled(control: ParsedFPControl) -> ParsedFPControl:
    """``control`` 100 wide and 120 tall: a 20 px label above a 100 x 100 frame."""
    return replace(
        control,
        bounds=(100, 50, 220, 150),
        parts=[
            ParsedFPPart(16, "label", (0, 0, 20, 100)),
            ParsedFPPart(9, "cosm", (20, 0, 120, 100)),
        ],
    )


def test_a_field_box_is_placed_below_the_clusters_label() -> None:
    old = _labelled(_geom_cluster(("11", "gain", (0, 0, 40, 20))))
    new = _labelled(
        _geom_cluster(
            ("11", "gain", (0, 0, 40, 20)),
            ("12", "fresh", (10, 30, 50, 50)),
        )
    )
    (change,) = diff_panels(_panel(old), _panel(new)).remaining()
    assert change.bounds == (60.0, 150.0, 100.0, 170.0)
    drawn = control_value_bounds(
        new, resolve_glyph(new, Theme()), (50.0, 100.0, 150.0, 220.0)
    )
    assert change.bounds == (
        drawn[0] + 10,
        drawn[1] + 30,
        drawn[0] + 50,
        drawn[1] + 50,
    )


def _array_of(element: ParsedFPControl) -> ParsedFPControl:
    """A labelled array whose element is the cluster ``element``."""
    return _labelled(replace(element, control_type="indArr"))


def test_a_field_of_an_array_element_outlines_the_whole_array() -> None:
    old = _array_of(_geom_cluster(("11", "gain", (0, 0, 40, 20))))
    new = _array_of(
        _geom_cluster(
            ("11", "gain", (0, 0, 40, 20)),
            ("12", "fresh", (10, 30, 50, 50)),
        )
    )
    (change,) = diff_panels(_panel(old), _panel(new)).remaining()
    assert change.label == "Config.fresh"
    assert change.bounds == (50.0, 100.0, 150.0, 220.0)


def test_a_field_of_a_refnums_data_outlines_the_whole_refnum() -> None:
    old = _geom_cluster(("11", "gain", (0, 0, 40, 20)))
    new = _geom_cluster(
        ("11", "gain", (0, 0, 40, 20)), ("12", "fresh", (10, 30, 50, 50))
    )
    a, b = (_labelled(replace(c, control_type="stdRefNum")) for c in (old, new))
    (change,) = diff_panels(_panel(a), _panel(b)).remaining()
    assert change.bounds == (50.0, 100.0, 150.0, 220.0)


def test_a_cluster_with_a_field_of_unknown_place_outlines_the_cluster() -> None:
    """The picture draws such a cluster's fields as rows, not at stored places."""
    old = _labelled(_geom_cluster(("11", "gain", (0, 0, 40, 20))))
    new = _labelled(
        _geom_cluster(
            ("11", "gain", (0, 0, 40, 20)), ("12", "fresh", (10, 30, 50, 50))
        )
    )
    unplaced = _ctrl("13", "other", lv_type=_NUM)
    a = replace(old, children=[*old.children, unplaced])
    b = replace(new, children=[*new.children, unplaced])
    (change,) = diff_panels(_panel(a), _panel(b)).remaining()
    assert change.label == "Config.fresh"
    assert change.bounds == (50.0, 120.0, 150.0, 220.0)
    nowhere = [replace(c, cluster_geom=None) for c in (old, new)]
    (change,) = diff_panels(*(_panel(c) for c in nowhere)).remaining()
    assert change.bounds == (50.0, 120.0, 150.0, 220.0)


def _nesting(*inner: tuple[str, str, tuple[float, float, float, float]]):
    """A 100 x 100 cluster holding a 40 x 40 cluster ``inner`` at (20, 40)."""
    nested = replace(
        _geom_cluster(*inner),
        uid="20",
        name="inner",
        cluster_geom=ClusterGeom(
            40,
            40,
            tuple(ClusterFieldGeom(name, rect, None) for _, name, rect in inner),
        ),
    )
    outer = _geom_cluster(("20", "inner", (20, 40, 60, 80)))
    return replace(outer, children=[nested])


def test_a_field_of_a_cluster_in_an_array_element_outlines_the_array() -> None:
    old = _array_of(_nesting(("11", "gain", (0, 0, 10, 10))))
    new = _array_of(
        _nesting(("11", "gain", (0, 0, 10, 10)), ("12", "fresh", (5, 10, 25, 20)))
    )
    (change,) = diff_panels(_panel(old), _panel(new)).remaining()
    assert change.label == "Config.inner.fresh"
    assert change.bounds == (50.0, 100.0, 150.0, 220.0)


def test_a_field_of_a_nested_cluster_is_placed_in_that_clusters_box() -> None:
    old = _nesting(("11", "gain", (0, 0, 10, 10)))
    new = _nesting(("11", "gain", (0, 0, 10, 10)), ("12", "fresh", (5, 10, 25, 20)))
    (change,) = diff_panels(_panel(old), _panel(new)).remaining()
    assert change.label == "Config.inner.fresh"
    # inner is placed at (20, 40, 60, 80); the field is at (5, 10) in it
    assert change.bounds == (25.0, 50.0, 45.0, 60.0)


def test_a_moved_field_is_cosmetic_and_a_retyped_one_is_not() -> None:
    a = _panel(_geom_cluster(("11", "gain", (0, 0, 40, 20))))
    b = _panel(_geom_cluster(("11", "gain", (5, 0, 45, 20))))
    (moved,) = diff_panels(a, b).remaining()
    assert moved.detail == "moved (0, 0) → (5, 0)"
    assert moved.cosmetic
    assert moved.bounds != moved.bounds_before

    retyped_cluster = _geom_cluster(("11", "gain", (5, 0, 45, 20)))
    retyped_cluster.children[0] = _ctrl("11", "gain", lv_type=_STRING)
    (retyped,) = diff_panels(a, _panel(retyped_cluster)).remaining()
    assert retyped.detail == "I32 → String; moved (0, 0) → (5, 0)"
    assert not retyped.cosmetic


def test_a_control_moved_and_recoloured_is_cosmetic_but_renamed_is_not() -> None:
    part_a = ParsedFPPart(1, "cosm", (0, 0, 5, 5), fg_color="#112233")
    part_b = ParsedFPPart(1, "cosm", (0, 0, 5, 5), fg_color="#445566")
    a = _panel(_ctrl("5", "x", (10, 20, 30, 120), parts=[part_a]))
    b = _panel(_ctrl("5", "x", (50, 20, 70, 120), parts=[part_b]))
    (change,) = diff_panels(a, b).remaining()
    assert change.cosmetic
    renamed_panel = _panel(_ctrl("5", "y", (10, 20, 30, 120)))
    (renamed,) = diff_panels(a, renamed_panel).remaining()
    assert not renamed.cosmetic


def test_free_label_added_and_text_changed() -> None:
    a = _panel(_label("6", "Start"))
    b = _panel(_label("6", "Begin"), _label("8", "New"))
    assert _lines(a, b) == [
        ("free_label", "added", '"New"', ""),
        ("free_label", "modified", '"Begin"', 'text "Start" → "Begin"'),
    ]


def test_decoration_moved() -> None:
    a = _panel(_deco("7", (0, 0, 50, 50)))
    b = _panel(_deco("7", (10, 5, 60, 55)))
    assert _lines(a, b) == [
        ("decoration", "modified", "filled box", "moved (0, 0) → (5, 10)")
    ]


def test_a_moved_grouper_is_one_change_not_one_per_object() -> None:
    inner = _ctrl("5", "x", (10, 10, 30, 110))
    a = _panel(ParsedFPGrouper("20", (100, 100, 200, 300), [inner]))
    b = _panel(ParsedFPGrouper("20", (150, 100, 250, 300), [inner]))
    assert _lines(a, b) == [
        ("group", "modified", "of 1 objects", "moved (100, 100) → (100, 150)")
    ]


def test_tab_page_renamed_and_added() -> None:
    a = _panel(_tab("9", {"One": [], "Two": []}))
    b = _panel(_tab("9", {"One": [], "Second": [], "Three": []}))
    assert _lines(a, b) == [
        ("tab_page", "modified", '"Second"', 'renamed "Two" → "Second"'),
        ("tab_page", "added", '"Three"', ""),
    ]
    (renamed, added) = diff_panels(a, b).remaining()
    assert (added.uid, renamed.uid) == ("fp:9:2", "fp:9:1")


def test_a_panel_object_is_placed_in_the_panels_own_picture() -> None:
    """The rect of a change is the object's box in the panel picture."""
    a = _panel(_ctrl("5", "x", (10, 20, 30, 120)))
    b = _panel(_ctrl("5", "x", (10, 30, 30, 130)))
    (change,) = diff_panels(a, b).remaining()
    assert isinstance(change, PanelChange)
    assert change.bounds_before == (20.0, 10.0, 120.0, 30.0)
    assert change.bounds == (30.0, 10.0, 130.0, 30.0)
    assert change.fp_uid == "5"
    assert change.uid == "fp:5"


def test_a_control_with_a_terminal_leaves_its_name_to_the_terminal() -> None:
    a = _panel(_ctrl("5", "x"))
    b = _panel(replace(_ctrl("5", "y"), bounds=(10, 20, 30, 120)))
    found = diff_panels(
        a,
        b,
        preset=[("5", "5")],
        terminals_a=frozenset({"5"}),
        terminals_b=frozenset({"5"}),
    ).remaining()
    assert found == []


# ── a VI built from tiny heaps: a control's terminal and panel together ───

_BOUNDS = {"x": "(10, 20, 30, 120)", "y": "(50, 20, 70, 120)"}


def _control(
    uid: int,
    label: str,
    type_id: int,
    bounds: str,
    flags: int = 0,
    readout: str | None = None,
) -> str:
    """A control's heap; ``flags`` 1 makes it an indicator and ``readout`` is the
    foreground colour (``00RRGGBB``) of its readout part."""
    readout_part = (
        f'<SL__arrayElement class="numLabel" uid="{uid}3"><partID>10</partID>'
        f"<fgColor>{readout}</fgColor></SL__arrayElement>"
        if readout
        else ""
    )
    return (
        f'<SL__arrayElement class="fPDCO" uid="{uid}">'
        f"<objFlags>{flags}</objFlags>"
        f"<typeDesc>TypeID({type_id})</typeDesc>"
        f'<ddo class="stdNum" uid="{uid}1"><typeDesc>TypeID({type_id})</typeDesc>'
        f"<bounds>{bounds}</bounds><partsList>"
        f'<SL__arrayElement class="label" uid="{uid}2"><textRec class="textHair">'
        f'<text>"{label}"</text></textRec></SL__arrayElement>'
        f"{readout_part}"
        "</partsList></ddo></SL__arrayElement>"
    )


def _fp_xml(*controls: str) -> str:
    order = "".join(
        f'<SL__arrayElement uid="{c.split(chr(34))[3]}" />' for c in controls
    )
    return (
        '<SL__rootObject class="oHExt" uid="1"><root class="supC" uid="2">'
        f"<ddoList>{order}</ddoList>"
        '<paneHierarchy class="pane" uid="3"><bounds>(0, 0, 300, 400)</bounds>'
        f"<zPlaneList>{''.join(controls)}</zPlaneList>"
        "</paneHierarchy></root></SL__rootObject>"
    )


def _load(tmp_path: Path, name: str, *controls: tuple):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "T.xml").write_text(
        main_xml(
            [
                '<TypeDesc Type="Boolean" />',
                '<TypeDesc Type="NumInt32" />',
                '<TypeDesc Type="String" />',
            ]
        ),
        encoding="utf-8",
    )
    (folder / "T_FPHb.xml").write_text(
        _fp_xml(*(_control(*c) for c in controls)), encoding="utf-8"
    )
    terminals = [fp_terminal(5000 + c[0], c[0]) for c in controls]
    bd = folder / "T_BDHb.xml"
    bd.write_text(root_diagram([], [srn(800, terminals)], []), encoding="utf-8")
    graph = InMemoryVIGraph()
    graph.load_vi(bd)
    return graph, graph.list_vis()[0]


def _terminal_changes(graph_a, graph_b, name_a, name_b):
    return [
        c
        for c in diff_uid(graph_a, graph_b, name_a, name_b).changes
        if c.kind == "terminal"
    ]


def _diff(tmp_path: Path, before, after):
    ga, na = _load(tmp_path, "before", *before)
    gb, nb = _load(tmp_path, "after", *after)
    return ga, gb, na, nb


def test_a_moved_control_with_a_terminal_is_in_the_front_panel_only(
    tmp_path: Path,
) -> None:
    ga, gb, na, nb = _diff(
        tmp_path,
        [(30, "x", I32, _BOUNDS["x"])],
        [(30, "x", I32, "(10, 60, 30, 160)")],
    )
    cmap = diff_uid(ga, gb, na, nb)
    (change,) = cmap.changes
    assert (change.kind, change.change, change.label) == ("control", "modified", "x")
    assert [p.value for p in change.pictures] == ["front-panel"]
    assert change.detail == "moved (20, 10) → (60, 10)"
    assert change.uid == "fp:30"
    assert change.bounds is None
    assert change.fp_bounds is not None and change.fp_bounds_before is not None
    assert format_diff(ga, gb, na, nb) == (
        "  Front Panel:\n~   ▭ control x: moved (20, 10) -> (60, 10)"
    )
    (entry,) = diff_to_dict(ga, gb, na, nb)["changes"]
    assert entry["pictures"] == ["front-panel"]
    assert (entry["uid"], entry["kind"], entry["change"]) == (
        "fp:30",
        "control",
        "modified",
    )
    assert entry["detail"] == "moved (20, 10) → (60, 10)"
    assert entry["cosmetic"] is True
    assert entry["bounds"] is None and entry["fp_uid"] == "30"
    assert entry["fp_bounds"] == [60.0, 10.0, 160.0, 30.0]


def test_a_retyped_and_moved_control_is_one_change_in_both_pictures(
    tmp_path: Path,
) -> None:
    ga, gb, na, nb = _diff(
        tmp_path,
        [(30, "x", I32, _BOUNDS["x"])],
        [(30, "x", STR, "(10, 60, 30, 160)")],
    )
    (change,) = _terminal_changes(ga, gb, na, nb)
    assert [p.value for p in change.pictures] == ["block-diagram", "front-panel"]
    assert change.detail == "I32 → String; moved (20, 10) → (60, 10)"
    assert change.fp_uid == "30"
    as_json = [
        c for c in diff_to_dict(ga, gb, na, nb)["changes"] if c["kind"] == "terminal"
    ]
    assert [c["pictures"] for c in as_json] == [["block-diagram", "front-panel"]]
    assert as_json[0]["cosmetic"] is False
    assert as_json[0]["fp_uid"] == "30"
    assert as_json[0]["fp_bounds"] == [60.0, 10.0, 160.0, 30.0]
    assert as_json[0]["fp_bounds_before"] == [20.0, 10.0, 120.0, 30.0]


def test_an_unchanged_panel_leaves_the_block_diagram_diff_alone(
    tmp_path: Path,
) -> None:
    ga, gb, na, nb = _diff(
        tmp_path,
        [(30, "x", I32, _BOUNDS["x"])],
        [(30, "x", STR, _BOUNDS["x"])],
    )
    (change,) = _terminal_changes(ga, gb, na, nb)
    assert [p.value for p in change.pictures] == ["block-diagram"]
    assert change.fp_uid is None
    assert format_diff(ga, gb, na, nb) == "  Block Diagram:\n~   ▭ control x"


def test_a_control_added_with_its_terminal_is_one_change_in_both_pictures(
    tmp_path: Path,
) -> None:
    ga, gb, na, nb = _diff(
        tmp_path,
        [(30, "x", I32, _BOUNDS["x"])],
        [(30, "x", I32, _BOUNDS["x"]), (31, "y", I32, _BOUNDS["y"])],
    )
    (change,) = _terminal_changes(ga, gb, na, nb)
    assert (change.change, change.label) == ("added", "y")
    assert [p.value for p in change.pictures] == ["block-diagram", "front-panel"]
    assert change.fp_bounds == (20.0, 50.0, 120.0, 70.0)


def test_a_control_turned_into_an_indicator_is_two_changes_not_three(
    tmp_path: Path,
) -> None:
    """The terminal pass removes the input and adds the output; the panel pass
    never matches those two again, so the readout colour change is not a third
    change: it joins the added one."""
    ga, gb, na, nb = _diff(
        tmp_path,
        [(30, "x", I32, _BOUNDS["x"], 0, "00FF0000")],
        [(30, "x", I32, _BOUNDS["x"], 1, "0064FF00")],
    )
    changes = [
        c for c in diff_uid(ga, gb, na, nb).changes if c.kind != "connector_pane"
    ]
    assert sorted((c.kind, c.change, c.label) for c in changes) == [
        ("terminal", "added", "x"),
        ("terminal", "removed", "x"),
    ]
    added = next(c for c in changes if c.change == "added")
    removed = next(c for c in changes if c.change == "removed")
    assert [p.value for p in added.pictures] == ["block-diagram", "front-panel"]
    assert added.fp_uid == "30" and added.fp_bounds == (20.0, 10.0, 120.0, 30.0)
    assert [p.value for p in removed.pictures] == ["block-diagram", "front-panel"]
    assert removed.fp_bounds_before == (20.0, 10.0, 120.0, 30.0)


# ── default values ────────────────────────────────────────────────────────


def test_an_internal_controls_default_changed() -> None:
    a = _panel(_ctrl("5", "x", default_value="1"))
    b = _panel(_ctrl("5", "x", default_value="7"))
    assert _lines(a, b) == [("control", "modified", "x", "default 1 → default 7")]


def test_a_ctl_fields_default_changed() -> None:
    def cluster(default: str) -> ParsedFrontPanel:
        field = _ctrl("6", "n", default_value=default)
        return _panel(_ctrl("5", "Cluster", children=[field]))

    assert _lines(cluster("0"), cluster("3")) == [
        ("field", "modified", "Cluster.n", "default 0 → default 3")
    ]


def test_a_side_with_no_readable_default_is_written_with_a_question_mark() -> None:
    """An unread default is written ``?`` (lvnet's word), never as a value, and
    the change is not dropped; two unread defaults are no change."""
    a = _panel(_ctrl("5", "x", default_value=None))
    b = _panel(_ctrl("5", "x", default_value="7"))
    assert _lines(a, b) == [("control", "modified", "x", "default ? → default 7")]
    assert _lines(b, a) == [("control", "modified", "x", "default 7 → default ?")]
    assert _lines(a, a) == []


def test_a_control_whose_default_the_connector_pane_compares_is_not_repeated() -> None:
    a = _panel(_ctrl("5", "x", default_value="1"))
    b = _panel(_ctrl("5", "x", default_value="7"))
    found = diff_panels(a, b, default_pairs=frozenset({("5", "5")})).remaining()
    assert found == []


def test_one_placement_pass_gives_the_boxes_groupers_and_window() -> None:
    """``place_panel`` is the one pass the diff and the picture both read."""
    panel = _panel(_ctrl("5", "x"), _deco("7"))
    placement = place_panel(panel)
    assert sorted(box.obj.uid for box in placement.boxes) == ["5", "7"]
    assert placement.groupers == build_groupers(panel)
    assert placement.window is not None
    assert [box.obj for box in build_boxes(panel)][:2] == [
        box.obj for box in placement.boxes
    ]


def test_a_retyped_and_resized_control_says_resized_in_the_concise_text(
    tmp_path: Path,
) -> None:
    ga, gb, na, nb = _diff(
        tmp_path,
        [(30, "x", I32, _BOUNDS["x"])],
        [(30, "x", STR, "(10, 20, 30, 160)")],
    )
    (change,) = _terminal_changes(ga, gb, na, nb)
    assert change.detail == "I32 → String; resized (100, 20) → (140, 20)"
    assert format_diff(ga, gb, na, nb) == (
        "  Block Diagram:\n~   ▭ control x: resized (100, 20) -> (140, 20)"
    )
    assert (
        "  Block Diagram:\n"
        "~   ▭ control x: I32 -> String; resized (100, 20) -> (140, 20)"
    ) in format_diff(ga, gb, na, nb, verbose=True)
    (entry,) = [
        c for c in diff_to_dict(ga, gb, na, nb)["changes"] if c["kind"] == "terminal"
    ]
    assert entry["detail"] == "I32 → String; resized (100, 20) → (140, 20)"
