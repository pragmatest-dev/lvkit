"""Which structure's diagram a wire end belongs to, for a tunnel's two faces.

A tunnel's outer face sits in the diagram around the structure; only its inner
face sits inside a frame. A wire from a VI's own terminal (error in, error out,
an output cluster) to the outer face therefore belongs to the diagram around the
structure, not to the structure: a Case or Disable structure draws only the nets
of its shown frame, so a net filed under it with no frame is never drawn, and a
loop clips what it draws to its inside, so a net filed under it loses the part
of the wire that runs outside the loop.

The diagrams are tiny block-diagram XML built from ``structure_diagrams.py``.
"""

from __future__ import annotations

from pathlib import Path

from lvkit.graph.models import Wire
from lvkit.render.scene import _containment_of, _innermost_common_container
from tests.structure_diagrams import (
    I32,
    Views,
    constant,
    disable_structure,
    face,
    frame_diagram,
    increment,
    load,
    root_diagram,
    srn,
    tunnel,
    wire,
)
from tests.structure_xml_cases import loop_xml

STRUCTURE = "3000"
IN_OUTER, OUT_OUTER = 3010, 3020
IN_FACE, OUT_FACE = 3011, 3021
READER = 810


def _xml(extra_wires: list[str] | None = None) -> str:
    """A Diagram Disable Structure with an input tunnel (outer 3010, wired from a
    constant) and an output tunnel (outer 3020, read by Increment_810); the
    Enabled frame drives the output with a constant."""
    border = [
        tunnel("commentTun", IN_OUTER, 3013, [IN_FACE, 3012]),
        tunnel("commentTun", OUT_OUTER, 3023, [OUT_FACE, 3022], output=True),
    ]
    enabled = frame_diagram(
        3101, 3102, [face(IN_FACE, 3013), face(OUT_FACE, 3023), constant(3030, I32, 3)]
    )
    disabled = frame_diagram(3201, 3202, [face(3012, 3013), face(3022, 3023)])
    root_srn = srn(700, [constant(701, I32, 7)])
    return root_diagram(
        [disable_structure(3000, border, [enabled, disabled]), increment(READER)],
        [root_srn],
        [
            wire(901, 701, IN_OUTER),
            wire(902, 3030, OUT_FACE),
            wire(903, OUT_OUTER, READER + 3),
            *(extra_wires or []),
        ],
    )


def _wire(views: Views, source: int, dest: int) -> Wire:
    found = [
        w
        for w in views.graph.get_wires(views.vi, include_internal=True)
        if w.source.terminal_id.endswith(f"::{source}")
        and w.dest.terminal_id.endswith(f"::{dest}")
    ]
    assert len(found) == 1, f"wire {source}->{dest}: {found}"
    return found[0]


def _by_id(views: Views) -> dict:
    return {n.id: n for n in views.graph.iter_nodes(views.vi)}


def test_an_outer_tunnel_face_is_outside_its_structure(tmp_path: Path) -> None:
    views = load(tmp_path, _xml())
    by_id = _by_id(views)
    into = _wire(views, 701, IN_OUTER)
    out_of = _wire(views, OUT_OUTER, READER + 3)
    assert _containment_of(into.dest, views.graph, by_id, views.vi) == []
    assert _containment_of(out_of.source, views.graph, by_id, views.vi) == []
    assert _innermost_common_container(into, views.graph, by_id, views.vi) is None
    assert _innermost_common_container(out_of, views.graph, by_id, views.vi) is None


def test_an_inner_tunnel_face_is_inside_its_structure(tmp_path: Path) -> None:
    views = load(tmp_path, _xml())
    by_id = _by_id(views)
    drive = _wire(views, 3030, OUT_FACE)
    assert _containment_of(drive.dest, views.graph, by_id, views.vi) == [STRUCTURE]
    assert _innermost_common_container(drive, views.graph, by_id, views.vi) == STRUCTURE


def test_a_wire_between_two_outer_faces_is_outside_the_structure(
    tmp_path: Path,
) -> None:
    views = load(tmp_path, _xml([wire(904, OUT_OUTER, IN_OUTER)]))
    by_id = _by_id(views)
    loop_back = _wire(views, OUT_OUTER, IN_OUTER)
    assert _innermost_common_container(loop_back, views.graph, by_id, views.vi) is None


def test_a_structure_border_is_not_an_outer_tunnel_face(tmp_path: Path) -> None:
    views = load(tmp_path, _xml())
    by_id = _by_id(views)
    # The structure's own node is not a tunnel: containment of its interior
    # nodes is unchanged (the frame's constant lives inside the structure).
    interior = _wire(views, 3030, OUT_FACE)
    assert _containment_of(interior.source, views.graph, by_id, views.vi) == [STRUCTURE]


def test_a_loop_count_and_tunnel_outer_faces_are_outside_the_loop(
    tmp_path: Path,
) -> None:
    """A For Loop's count N (outer 410, wired from 5) and input tunnel (outer 420,
    wired from 7): a wire to either belongs to the diagram around the loop."""
    views = load(tmp_path, loop_xml("forLoop"))
    by_id = _by_id(views)
    for source, dest in ((701, 410), (703, 420)):
        into = _wire(views, source, dest)
        assert _containment_of(into.dest, views.graph, by_id, views.vi) == []
        assert _innermost_common_container(into, views.graph, by_id, views.vi) is None
