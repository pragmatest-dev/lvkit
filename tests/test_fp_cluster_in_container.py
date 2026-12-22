"""A cluster on a tab page or in a group is stored relative to that tab control or
group (``parser/fp_frames.py``), and so is the frame its fields are placed by.
Hand-made panels, one per case, plus two sample VIs."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.diff.panel import diff_panels
from lvkit.parser.layout import ClusterGeom
from lvkit.parser.models import (
    ParsedFPControl,
    ParsedFPGrouper,
    ParsedFPSplitter,
    ParsedFrontPanel,
    children_in_container_space,
)
from lvkit.parser.vi import _parse_front_panel
from lvkit.render.front_panel.geometry import build_boxes

from .samples import sample
from .test_fp_cluster_frame import _cluster
from .test_fp_structure import (
    _EMPTY_BD,
    _fpdco,
    _grouper,
    _pane,
    _panel,
    _real_panel,
    _splitter,
    _tab,
    _tab_fpdco,
)

_AT_TOP_LEFT = (4.0, 4.0, 64.0, 24.0)
# ``_tab``'s own bounds: top -37, left -12.
_TAB_BOUNDS = "(-37, -12, 384, 506)"


def _ddo(field: str, bounds: str = "(100, 200, 160, 300)") -> str:
    """A cluster whose one 60x20 field "a" is stored at ``field``."""
    return _cluster(1, bounds, "(4, 4, 56, 96)", "(-4, -4)", [(10, "a", field)])


def _control(ddo: str) -> str:
    return f'<SL__arrayElement class="fPDCO" uid="5">{ddo}</SL__arrayElement>'


def _on_tab(*objects: str) -> str:
    page = "".join(objects)
    return _tab_fpdco(50, _tab(50, ["A"], [page], "A"))


def _plain(tmp_path: Path, obj: str, top: int = 0) -> ParsedFrontPanel:
    bounds = f"({top}, 0, {top + 300}, 400)"
    return _panel(tmp_path, _pane("paneHierarchy", bounds, obj))


def _cluster_control(panel: ParsedFrontPanel) -> ParsedFPControl:
    (control,) = [c for c in panel.controls if c.uid == "5"]
    return control


def _field_rect(panel: ParsedFrontPanel) -> tuple[float, ...]:
    geom = _cluster_control(panel).cluster_geom
    assert geom is not None
    (field,) = geom.fields
    return field.value_rect


def _group(bounds: str, field: str) -> str:
    return _grouper(9, bounds, _control(_ddo(field)))


@pytest.mark.parametrize(
    ("obj", "top"),
    [
        pytest.param(_control(_ddo("(-100, -200, -80, -140)")), 0, id="panel"),
        pytest.param(
            _on_tab(_control(_ddo("(-63, -188, -43, -128)"))), 0, id="tab-page"
        ),
        pytest.param(
            _group("(30, 100, 230, 400)", "(-130, -300, -110, -240)"), 0, id="group"
        ),
        # pane top 48: the group, stored at -48, is at y 0
        pytest.param(
            _group("(-48, 100, 152, 400)", "(-100, -300, -80, -240)"),
            48,
            id="group-under-pane-top",
        ),
        pytest.param(
            _on_tab(_group("(30, 100, 230, 400)", "(-93, -288, -73, -228)")),
            0,
            id="group-on-tab-page",
        ),
    ],
)
def test_a_clusters_field_is_placed_by_its_container(
    tmp_path: Path, obj: str, top: int
) -> None:
    assert _field_rect(_plain(tmp_path, obj, top)) == _AT_TOP_LEFT


def test_a_group_in_the_second_leaf_of_a_splitter(tmp_path: Path) -> None:
    group = _group("(-48, -200, 152, 100)", "(-100, -300, -80, -240)")
    panel = _panel(
        tmp_path,
        _splitter(
            "paneHierarchy",
            "(48, 0, 248, 700)",
            "3EF5C28F",
            _pane("topOrLeft", "(0, 0, 200, 300)"),
            _pane("botOrRight", "(0, 300, 200, 700)", group),
        ),
    )
    assert isinstance(panel.layout, ParsedFPSplitter)
    assert _field_rect(panel) == _AT_TOP_LEFT


@pytest.mark.parametrize(
    "obj",
    [
        pytest.param(
            _on_tab(_control(_ddo("(-100, -200, -80, -140)"))), id="tab-page"
        ),
        pytest.param(
            _group("(30, 100, 230, 400)", "(-100, -200, -80, -140)"), id="group"
        ),
    ],
)
def test_before_labview_8_6_the_container_does_not_move_the_frame(
    tmp_path: Path, obj: str
) -> None:
    _plain(tmp_path, obj)
    panel = _parse_front_panel(
        tmp_path / "vi_FPHb.xml", _EMPTY_BD, container_local=False
    )
    assert _field_rect(panel) == _AT_TOP_LEFT


def test_a_typedef_cluster_on_a_tab_page(tmp_path: Path) -> None:
    # tab (x -12, y -37) + wrapper (20, 10) + cluster (7, 5) = (15, -22)
    inner = (
        _ddo("(22, -15, 42, 45)", "(5, 7, 65, 107)")
        .replace("<ddo ", "<SL__arrayElement ")
        .replace("</ddo>", "</SL__arrayElement>")
        .replace(">", "><typeDesc>TypeID(1)</typeDesc>", 1)
    )
    wrapper = (
        '<ddo class="typeDef" uid="2"><bounds>(10, 20, 90, 140)</bounds>'
        f"<partsList>{inner}</partsList></ddo>"
    )
    assert _field_rect(_plain(tmp_path, _on_tab(_control(wrapper)))) == _AT_TOP_LEFT


def test_an_array_of_clusters_on_a_tab_page(tmp_path: Path) -> None:
    # tab (x -12, y -37) + array (30, 50) + element (8, 3) = (26, 16), and the
    # field is stored at minus that
    element = _ddo("(-16, -26, 4, 34)", "(3, 8, 63, 108)")
    array = (
        '<ddo class="indArr" uid="3"><bounds>(50, 30, 150, 230)</bounds>'
        f"{element}</ddo>"
    )
    assert _field_rect(_plain(tmp_path, _on_tab(_control(array)))) == _AT_TOP_LEFT


def test_a_nested_cluster_on_a_tab_page(tmp_path: Path) -> None:
    # outer cluster at (200, 100) + tab (-12, -37) = (188, 63); its pane's frame
    # is (192, 67). The inner cluster is stored at minus that, so its frame is
    # (4, 4), and its pane (3, 3) puts "x", stored at (-4, -4), at (3, 3).
    inner = (
        _cluster(
            20,
            "(-63, -188, -23, -88)",
            "(3, 3, 40, 80)",
            "(-3, -3)",
            [(30, "x", "(-4, -4, 16, 56)")],
        )
        .replace("<ddo ", "<SL__arrayElement ")
        .replace("</ddo>", "</SL__arrayElement>")
    )
    outer = _cluster(
        1,
        "(100, 200, 200, 400)",
        "(4, 4, 96, 196)",
        "(-4, -4)",
        [(20, "inner", "(-63, -188, -23, -88)")],
        nested={20: inner},
    )
    geom = _cluster_control(_plain(tmp_path, _on_tab(_control(outer)))).cluster_geom
    assert geom is not None
    (field,) = geom.fields
    assert field.value_rect[:2] == (4.0, 4.0)
    assert field.nested is not None
    assert field.nested.fields[0].value_rect[:2] == (3.0, 3.0)


def test_moving_only_the_tab_control_is_one_change(tmp_path: Path) -> None:
    before = _plain(tmp_path, _on_tab(_control(_ddo("(-63, -188, -43, -128)"))))
    moved = _on_tab(_control(_ddo("(-107, -198, -87, -138)"))).replace(
        _TAB_BOUNDS, "(7, -2, 428, 516)"
    )
    after = _plain(tmp_path, moved)
    (change,) = diff_panels(before, after).remaining()
    assert change.fp_uid == "50"


@pytest.mark.parametrize(
    ("version", "local"),
    [
        (None, True),
        ("8.2.1", False),
        ("8.5.0", False),
        ("8", False),
        ("8.6.0", True),
        ("9.0.0", True),
        ("10.0.1", True),
        ("25.1.0", True),
        ("x.y", True),
    ],
)
def test_container_local_from_labview_8_6(version: str | None, local: bool) -> None:
    assert children_in_container_space(version) is local


@pytest.mark.parametrize(
    ("version", "bounds"),
    [("8.6.0", (120.0, 40.0, 140.0, 60.0)), ("8.5.0", (20.0, 10.0, 40.0, 30.0))],
)
def test_a_control_in_a_group_is_drawn_by_the_saved_version(
    tmp_path: Path, version: str, bounds: tuple[float, ...]
) -> None:
    group = _grouper(9, "(30, 100, 230, 400)", _fpdco(5, "(10, 20, 30, 40)"))
    panel = _plain(tmp_path, group)
    panel.lv_version = version
    (box,) = build_boxes(panel, window_frame=False)
    assert box.bounds == bounds


# --- sample VIs ----------------------------------------------------------

_SAMPLE_VIS = [
    "DCAF-DAQModule/source/editor node/Line Configuration Dialog.vi",
    "labview_book/code/Style_and_Optimization/项目浏览器/自定义X控件/初始化.vi",
]


def _contained(objects: list, inside: bool) -> list[ParsedFPControl]:
    """The controls of ``objects`` that are on a tab page or in a group."""
    found: list[ParsedFPControl] = []
    for obj in objects:
        if isinstance(obj, ParsedFPGrouper):
            found.extend(_contained(obj.objects, True))
        elif isinstance(obj, ParsedFPControl):
            if inside:
                found.append(obj)
            for page in obj.tab_pages:
                found.extend(_contained(page.objects, True))
    return found


def _outside(geom: ClusterGeom) -> list[str]:
    """The fields, at any depth, whose centre is outside their cluster's box."""
    bad: list[str] = []
    for field in geom.fields:
        x1, y1, x2, y2 = field.value_rect
        if not (0 <= (x1 + x2) / 2 <= geom.width and 0 <= (y1 + y2) / 2 <= geom.height):
            bad.append(field.name)
        if field.nested is not None:
            bad.extend(_outside(field.nested))
    return bad


def _leaf_objects(layout) -> list:
    if isinstance(layout, ParsedFPSplitter):
        return _leaf_objects(layout.first) + _leaf_objects(layout.second)
    return layout.objects


@pytest.mark.needs_samples
@pytest.mark.parametrize("relative", _SAMPLE_VIS, ids=["line-config", "8.6.0"])
def test_sample_clusters_in_containers_hold_their_fields(relative: str) -> None:
    panel, _ = _real_panel(sample(relative))
    clusters = {
        control.name: control.cluster_geom
        for control in _contained(_leaf_objects(panel.layout), False)
        if control.cluster_geom is not None
    }
    assert clusters
    assert {name: _outside(g) for name, g in clusters.items() if _outside(g)} == {}
