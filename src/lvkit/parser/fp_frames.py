"""Where each front-panel control's stored position starts.

LabVIEW stores a control directly on a pane in the pane's content frame, and a
control on a tab page or in a group relative to that tab control or group
(``models.children_in_container_space``). This module reads the panel heap's
``paneHierarchy`` for that container position. Format facts:
``docs/_internal/design/labview-binary-format.md`` "Front panel structure".
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from .models import children_origin, moved_bounds
from .utils import heap_rect

Offset = tuple[int, int]

TAB_CONTROL_CLASS = "tabControl"


def pane_offset(
    bounds: tuple[int, int, int, int],
    root_top_left: Offset | None,
    parent_offset: Offset,
) -> tuple[Offset, Offset]:
    """``(root_top_left, offset)`` of a pane or splitter with ``bounds``.

    The root is given no ``root_top_left``: it is its own top-left, at offset
    (0, 0). A child of a splitter is at its parent's offset plus its own
    top-left. A leaf pane's window offset is the sum of the two.
    """
    if root_top_left is None:
        return (bounds[1], bounds[0]), (0, 0)
    return root_top_left, (
        parent_offset[0] + bounds[1],
        parent_offset[1] + bounds[0],
    )


def control_frames(
    root: ET.Element, container_local: bool
) -> dict[str, tuple[float, float]]:
    """fPDCO uid -> ``(x, y)``, the position in the pane's content frame that the
    control's stored bounds are relative to.

    ``root`` is the front-panel heap root. Empty when it has no
    ``paneHierarchy``. A container with no bounds is skipped, with its children
    (``fp_structure.read_panel_layout`` reports it).
    """
    frames: dict[str, tuple[float, float]] = {}
    hierarchy = root.find("root/paneHierarchy")
    if hierarchy is not None:
        _FrameReader(frames, container_local).read_node(hierarchy)
    return frames


class _FrameReader:
    def __init__(
        self, frames: dict[str, tuple[float, float]], container_local: bool
    ):
        self._frames = frames
        self._container_local = container_local

    def read_node(
        self,
        elem: ET.Element,
        root_top_left: Offset | None = None,
        parent_offset: Offset = (0, 0),
    ) -> None:
        bounds = heap_rect(elem.find("bounds"))
        if bounds is None:
            return
        root_top_left, offset = pane_offset(bounds, root_top_left, parent_offset)
        if elem.get("class") == "splitter":
            for tag in ("topOrLeft", "botOrRight"):
                child = elem.find(tag)
                if child is not None:
                    self.read_node(child, root_top_left, offset)
        elif elem.get("class") == "pane":
            window_offset = (
                root_top_left[0] + offset[0],
                root_top_left[1] + offset[1],
            )
            self._read_objects(elem.find("zPlaneList"), (0, 0), window_offset)

    def _read_objects(
        self, list_elem: ET.Element | None, origin: Offset, shift: Offset
    ) -> None:
        """``origin`` is where the list's controls are stored from, ``shift``
        what is added to the stored position of its non-controls."""
        if list_elem is None:
            return
        for elem in list_elem.findall("SL__arrayElement"):
            if elem.get("class") == "fPDCO":
                self._read_control(elem, origin, shift)
            elif elem.get("class") == "grouper":
                bounds = heap_rect(elem.find("bounds"))
                if bounds is not None:
                    self._read_container(
                        elem.find("partsList"),
                        moved_bounds(bounds, shift),
                        origin,
                        shift,
                    )

    def _read_control(self, fpdco: ET.Element, origin: Offset, shift: Offset) -> None:
        self._frames[fpdco.get("uid", "")] = origin
        ddo = fpdco.find("ddo")
        if ddo is None or ddo.get("class") != TAB_CONTROL_CLASS:
            return
        bounds = heap_rect(ddo.find("bounds"))
        if bounds is None:
            return
        for page in ddo.findall("pageList/SL__arrayElement"):
            if heap_rect(page.find("bounds")) is not None:
                self._read_container(page.find("zPlaneList"), bounds, origin, shift)

    def _read_container(
        self,
        list_elem: ET.Element | None,
        bounds: tuple[int, int, int, int],
        origin: Offset,
        shift: Offset,
    ) -> None:
        """The children of a container at ``bounds`` in the list whose
        ``origin`` and ``shift`` are given."""
        self._read_objects(
            list_elem,
            children_origin(
                self._container_local,
                (origin[0] + bounds[1], origin[1] + bounds[0]),
                origin,
            ),
            children_origin(self._container_local, (0, 0), shift),
        )
