"""Two versions of a handmade VI with a front panel, for driving the diff
viewer's Front Panel tab.

The panel holds a numeric control ``x`` (uid 30) with a terminal on the block
diagram, a tab control (uid 100) with pages ``Page 0`` and ``Page 1``, and a
control ``a`` (uid 40) on page 0 and ``b`` (uid 50) on page 1. The after
version retypes ``x`` and moves it (one change in both pictures), and moves
``b`` (a panel change on the tab page that is not shown). With ``hidden_b``,
``b`` starts hidden in both versions."""

from __future__ import annotations

from pathlib import Path

from tests.structure_diagrams import I32, STR, main_xml, root_diagram, srn

X_BEFORE = (30, "x", I32, "(10, 20, 30, 120)")
X_AFTER = (30, "x", STR, "(10, 160, 30, 260)")
B_BEFORE = "(60, 40, 80, 140)"
B_AFTER = "(100, 40, 120, 140)"


def _control(
    uid: int, label: str, type_id: int, bounds: str, hidden: bool = False
) -> str:
    # objFlags 0x8 on the ddo: the control starts hidden.
    flags = f"<objFlags>{0x8 if hidden else 0}</objFlags>"
    return (
        f'<SL__arrayElement class="fPDCO" uid="{uid}">'
        "<objFlags>0</objFlags>"
        f"<typeDesc>TypeID({type_id})</typeDesc>"
        f'<ddo class="stdNum" uid="{uid}1">{flags}'
        f"<typeDesc>TypeID({type_id})</typeDesc>"
        f"<bounds>{bounds}</bounds><partsList>"
        f'<SL__arrayElement class="label" uid="{uid}2"><textRec class="textHair">'
        f'<text>"{label}"</text></textRec></SL__arrayElement>'
        "</partsList></ddo></SL__arrayElement>"
    )


def _tab(uid: int, pages: list[str]) -> str:
    infos = "".join(
        f'<SL__arrayElement class="PageInfoItem"><caption>{f"Page {i}".encode().hex()}'
        "</caption></SL__arrayElement>"
        for i in range(len(pages))
    )
    page_xml = "".join(
        f'<SL__arrayElement class="page" uid="{uid + 10 + i}">'
        "<bounds>(52, 26, 397, 400)</bounds>"
        f'<zPlaneList elements="1">{page}</zPlaneList></SL__arrayElement>'
        for i, page in enumerate(pages)
    )
    return (
        f'<SL__arrayElement class="fPDCO" uid="{uid}">'
        f'<ddo class="tabControl" uid="{uid + 1000}">'
        "<bounds>(120, 20, 400, 420)</bounds>"
        '<partsList><SL__arrayElement class="tabArray"><partID>8018</partID>'
        "<bounds>(-25, 0, 4, 400)</bounds><partsList>"
        '<SL__arrayElement class="cosm"><partID>93</partID>'
        "<bounds>(-25, 0, 4, 400)</bounds></SL__arrayElement>"
        '<SL__arrayElement class="label"><textRec class="textHair">'
        '<text>"Page 0"</text></textRec></SL__arrayElement>'
        "</partsList></SL__arrayElement></partsList>"
        f"<pageList>{page_xml}</pageList>"
        f"<tabControlPageInfoArray>{infos}</tabControlPageInfoArray></ddo>"
        "</SL__arrayElement>"
    )


def _panel_xml(
    x: tuple[int, str, int, str], b_bounds: str, hidden_b: bool = False
) -> str:
    objects = [
        _control(*x),
        _tab(
            100,
            [
                _control(40, "a", I32, "(10, 10, 30, 110)"),
                _control(50, "b", I32, b_bounds, hidden_b),
            ],
        ),
    ]
    order = "".join(f'<SL__arrayElement uid="{u}" />' for u in (30, 100, 40, 50))
    return (
        '<SL__rootObject class="oHExt" uid="1"><root class="supC" uid="2">'
        f"<ddoList>{order}</ddoList>"
        '<paneHierarchy class="pane" uid="3"><bounds>(0, 0, 500, 500)</bounds>'
        f'<zPlaneList elements="{len(objects)}">{"".join(objects)}</zPlaneList>'
        "</paneHierarchy></root></SL__rootObject>"
    )


def _terminal(uid: int, fp_uid: int, left: int) -> str:
    """A front-panel terminal on the diagram, with the bounds the renderer needs."""
    return (
        f'<SL__arrayElement class="fPTerm" uid="{uid}">'
        f'<dco uid="{fp_uid}"/>'
        f"<bounds>(40, {left}, 72, {left + 32})</bounds></SL__arrayElement>"
    )


def write_panel_versions(
    folder: Path, hidden_b: bool = False
) -> tuple[Path, Path]:
    """Write the before and after VIs (block diagram, front panel and types);
    returns the two block-diagram paths."""
    paths = []
    for side, x, b in (
        ("before", X_BEFORE, B_BEFORE),
        ("after", X_AFTER, B_AFTER),
    ):
        root = folder / side
        root.mkdir(parents=True, exist_ok=True)
        (root / "Panel.xml").write_text(
            main_xml(
                [
                    '<TypeDesc Type="Boolean" />',
                    '<TypeDesc Type="NumInt32" />',
                    '<TypeDesc Type="String" />',
                ]
            ),
            encoding="utf-8",
        )
        (root / "Panel_FPHb.xml").write_text(
            _panel_xml(x, b, hidden_b), encoding="utf-8"
        )
        bd = root / "Panel_BDHb.xml"
        bd.write_text(
            root_diagram(
                [],
                [
                    srn(
                        800,
                        [
                            _terminal(5000 + u, u, 40 + 50 * i)
                            for i, u in enumerate((30, 100, 40, 50))
                        ],
                    ).replace(
                        "</SL__arrayElement>",
                        "<bounds>(0, 0, 1, 1)</bounds></SL__arrayElement>",
                    )
                ],
                [],
            ),
            encoding="utf-8",
        )
        paths.append(bd)
    return paths[0], paths[1]
