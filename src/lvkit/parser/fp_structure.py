"""The front panel's object tree: panes, splitters, tab pages, groupers, free
labels and decorations, read from the panel heap's ``paneHierarchy``.

Every object of a pane is read in the pane's content frame: a control is stored
in it, and a free label, decoration, grouper or Subpanel is stored in it minus
the pane's top-left (``ParsedFPPane.window_offset``), which is added at read. A
grouper's children (LabVIEW 9.0 and later) are stored relative to it and follow
it. Placing the content in the window is the renderer's job. The tree holds the
SAME ``ParsedFPControl`` objects the flat ``ParsedFrontPanel.controls`` list
holds (looked up by the fPDCO's uid), so one control is one object however it is
reached. Format facts:
``docs/_internal/design/labview-binary-format.md`` "Front panel structure".
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
from collections.abc import Sequence

from ..text_encoding import decode_labview_text
from .flags import starts_hidden
from .fp_fonts import font_of_run, read_font_run
from .fp_parts import parse_fp_parts_list
from .layout import cluster_shape
from .models import (
    ParsedFPControl,
    ParsedFPDecoration,
    ParsedFPFont,
    ParsedFPGrouper,
    ParsedFPLabel,
    ParsedFPObject,
    ParsedFPPane,
    ParsedFPSplitter,
    ParsedFPSubPanel,
    ParsedFPTabPage,
    children_origin,
    moved_bounds,
)
from .utils import (
    clean_labview_string,
    decode_xml_entities_to_bytes,
    heap_color,
    heap_origin,
    heap_rect,
    int_or_none,
    strip_surrounding_quotes,
)

_TAB_CONTROL_CLASS = "tabControl"

# The pane's background is the cosm of this part id whose picture is this
# built-in id.
_PANE_BACKGROUND_PART = "28"
_PANE_BACKGROUND_IMAGE = "-704"

# A Subpanel's caption and a pane's label are its part with this id.
_SUBPANEL_LABEL_PART = "16"


def read_panel_layout(
    root: ET.Element,
    controls_by_uid: dict[str, ParsedFPControl],
    fonts: Sequence[ParsedFPFont] = (),
    container_local: bool = True,
) -> tuple[ParsedFPPane | ParsedFPSplitter | None, list[str]]:
    """The panel's object tree (None when the heap has no ``paneHierarchy`` or
    one that cannot be read) and what lvkit could not read in it, each a phrase
    for a problem's reason (``ParsedFrontPanel.unread_objects``).

    ``root`` is the front-panel heap root; ``controls_by_uid`` holds the
    controls the flat parse produced, keyed by fPDCO uid. An fPDCO with no
    control there is left out. A tab control reached in an object list gets
    its ``tab_pages`` and ``tab_selected`` set. ``fonts`` is the VI's font table,
    which resolves a free label's font. ``container_local`` is whether a
    container's children are stored relative to it
    (``models.children_in_container_space``); when they are not, the pane's
    top-left is added to a non-control child as to a pane-level one.
    """
    hierarchy = root.find("root/paneHierarchy")
    if hierarchy is None:
        return None, []
    reader = _ObjectReader(controls_by_uid, fonts, container_local)
    return reader.read_node(hierarchy), reader.unread


def _pane_background(pane: ET.Element) -> str | None:
    for part in pane.findall("partsList/SL__arrayElement[@class='cosm']"):
        if (
            part.findtext("partID") == _PANE_BACKGROUND_PART
            and part.findtext("image/ImageResID") == _PANE_BACKGROUND_IMAGE
        ):
            return heap_color(part.findtext("fgColor"))
    return None


class _ObjectReader:
    def __init__(
        self,
        controls_by_uid: dict[str, ParsedFPControl],
        fonts: Sequence[ParsedFPFont],
        container_local: bool,
    ):
        self._controls = controls_by_uid
        self._fonts = fonts
        self._container_local = container_local
        self.unread: list[str] = []

    # --- panes and splitters -------------------------------------------

    def read_node(
        self,
        elem: ET.Element,
        root_top_left: Offset | None = None,
        parent_offset: Offset = (0, 0),
    ) -> ParsedFPPane | ParsedFPSplitter | None:
        """Read a pane or splitter. The root is read with no ``root_top_left``;
        a child of a splitter gets the root's top-left and its parent's offset
        down the tree, and its own ``bounds`` top-left adds to it."""
        node_class = elem.get("class")
        bounds = _bounds(elem)
        if bounds is None:
            self.unread.append(f"the panel's {node_class} with no bounds")
            return None
        if root_top_left is None:
            root_top_left = (bounds[1], bounds[0])
            offset: Offset = (0, 0)
        else:
            offset = (parent_offset[0] + bounds[1], parent_offset[1] + bounds[0])
        if node_class == "pane":
            window_offset = (root_top_left[0] + offset[0], root_top_left[1] + offset[1])
            return ParsedFPPane(
                bounds=bounds,
                origin=heap_origin(elem),
                objects=self._read_objects(elem.find("zPlaneList"), window_offset),
                doc_bounds=heap_rect(elem.find("docBounds")),
                window_offset=window_offset,
                background=_pane_background(elem),
                uid=elem.get("uid", ""),
                label=self._pane_label(elem),
            )
        if node_class == "splitter":
            return self._read_splitter(elem, bounds, root_top_left, offset)
        self.unread.append(f"the panel's {node_class} (an unknown pane kind)")
        return None

    def _pane_label(self, pane: ET.Element) -> str | None:
        """The text of the pane's label (its part with id ``_SUBPANEL_LABEL_PART``),
        None when it has none."""
        label = next(
            (
                part
                for part in pane.findall("partsList/SL__arrayElement[@class='label']")
                if part.findtext("partID") == _SUBPANEL_LABEL_PART
            ),
            None,
        )
        if label is None:
            return None
        return clean_labview_string(label.findtext("textRec/text"))

    def _read_splitter(
        self,
        elem: ET.Element,
        bounds: tuple[int, int, int, int],
        root_top_left: Offset,
        offset: Offset,
    ) -> ParsedFPSplitter | None:
        first_elem = elem.find("topOrLeft")
        second_elem = elem.find("botOrRight")
        ratio = _ratio(elem.findtext("ratio"))
        if first_elem is None or second_elem is None or ratio is None:
            self.unread.append("a splitter missing a pane or its ratio")
            return None
        first = self.read_node(first_elem, root_top_left, offset)
        second = self.read_node(second_elem, root_top_left, offset)
        if first is None or second is None:
            return None
        side_by_side = _side_by_side(first.bounds, second.bounds)
        if side_by_side is None:
            self.unread.append(
                "a splitter whose panes are neither side by side nor stacked"
            )
            return None
        return ParsedFPSplitter(
            bounds=bounds,
            ratio=ratio,
            side_by_side=side_by_side,
            first=first,
            second=second,
        )

    # --- object lists --------------------------------------------------

    def _read_objects(
        self, list_elem: ET.Element | None, shift: Offset = (0, 0)
    ) -> list[ParsedFPObject]:
        """The objects of a ``zPlaneList`` / ``partsList``, in stored order.
        ``shift`` is added to the stored position of every object that is not a
        control (the pane's top-left, see the module docstring)."""
        objects: list[ParsedFPObject] = []
        if list_elem is None:
            return objects
        for elem in list_elem.findall("SL__arrayElement"):
            obj = self._read_object(elem, shift)
            if obj is not None:
                objects.append(obj)
        return objects

    def _read_object(
        self, elem: ET.Element, shift: Offset = (0, 0)
    ) -> ParsedFPObject | None:
        object_class = elem.get("class", "")
        if object_class == "fPDCO":
            return self._read_control(elem, shift)
        readers = {
            "label": self._read_label,
            "cosm": self._read_decoration,
            "stdSubPanel": self._read_subpanel,
        }
        read = readers.get(object_class)
        if read is None and object_class != "grouper":
            self.unread.append(f"an object of kind {object_class}")
            return None
        bounds = _bounds(elem)
        if bounds is None:
            self.unread.append(f"a {object_class} with no bounds")
            return None
        if read is None:
            return self._read_grouper(elem, moved_bounds(bounds, shift), shift)
        return read(elem, moved_bounds(bounds, shift))

    def _read_control(
        self, fpdco: ET.Element, shift: Offset = (0, 0)
    ) -> ParsedFPControl | None:
        control = self._controls.get(fpdco.get("uid", ""))
        if control is None:
            return None
        ddo = fpdco.find("ddo")
        if ddo is not None and ddo.get("class") == _TAB_CONTROL_CLASS:
            self._fill_tab(control, fpdco, ddo, shift)
        self._fill_cluster(control, ddo)
        return control

    # --- clusters ------------------------------------------------------

    def _fill_cluster(self, control: ParsedFPControl, ddo: ET.Element | None) -> None:
        """Set ``cluster_objects`` of a cluster control: the objects of the
        cluster's own pane in stored order, a field being the control the flat
        parse made for it (looked up by uid), a free decoration or label read as
        on the panel. An object of another kind is left out and noted as unread."""
        shape = cluster_shape(ddo)
        zplane = shape.find("paneHierarchy/zPlaneList") if shape is not None else None
        if zplane is None:
            return
        for elem in zplane.findall("SL__arrayElement"):
            found: ParsedFPObject | None
            if elem.get("class") in ("cosm", "label"):
                found = self._read_object(elem)
            else:
                found = self._controls.get(elem.get("uid", ""))
                if found is not None:
                    self._fill_cluster(found, elem)
            if found is not None:
                control.cluster_objects.append(found)

    def _read_label(
        self, elem: ET.Element, bounds: tuple[int, int, int, int]
    ) -> ParsedFPLabel:
        runs = [
            read_font_run(run) for run in elem.findall("textRec/fr/SL__arrayElement")
        ]
        return ParsedFPLabel(
            uid=elem.get("uid", ""),
            bounds=bounds,
            text=clean_labview_string(elem.findtext("textRec/text")),
            fg_color=heap_color(elem.findtext("fgColor")),
            bg_color=heap_color(elem.findtext("bgColor")),
            starts_hidden=starts_hidden(_int(elem.findtext("objFlags"))),
            font_runs=runs,
            font=font_of_run(self._fonts, runs[0]) if runs else None,
        )

    def _read_decoration(
        self, elem: ET.Element, bounds: tuple[int, int, int, int]
    ) -> ParsedFPDecoration | None:
        image_res_id = int_or_none(elem.findtext("image/ImageResID"))
        if image_res_id is None:
            self.unread.append("a decoration with no shape (ImageResID)")
            return None
        return ParsedFPDecoration(
            uid=elem.get("uid", ""),
            bounds=bounds,
            image_res_id=image_res_id,
            fg_color=heap_color(elem.findtext("fgColor")),
            bg_color=heap_color(elem.findtext("bgColor")),
            starts_hidden=starts_hidden(_int(elem.findtext("objFlags"))),
        )

    def _read_grouper(
        self, elem: ET.Element, bounds: tuple[int, int, int, int], shift: Offset
    ) -> ParsedFPGrouper:
        return ParsedFPGrouper(
            uid=elem.get("uid", ""),
            bounds=bounds,
            objects=self._read_objects(
                elem.find("partsList"), self._children_shift(shift)
            ),
            starts_hidden=starts_hidden(_int(elem.findtext("objFlags"))),
        )

    def _read_subpanel(
        self, elem: ET.Element, bounds: tuple[int, int, int, int]
    ) -> ParsedFPSubPanel:
        label_elem = next(
            (
                part
                for part in elem.findall("partsList/SL__arrayElement[@class='label']")
                if part.findtext("partID") == _SUBPANEL_LABEL_PART
            ),
            None,
        )
        label_bounds = _bounds(label_elem) if label_elem is not None else None
        return ParsedFPSubPanel(
            uid=elem.get("uid", ""),
            bounds=bounds,
            label=(
                self._read_label(label_elem, label_bounds)
                if label_elem is not None and label_bounds is not None
                else None
            ),
            parts=parse_fp_parts_list(elem, self._fonts),
            starts_hidden=starts_hidden(_int(elem.findtext("objFlags"))),
        )

    # --- tab controls --------------------------------------------------

    def _children_shift(self, shift: Offset) -> Offset:
        """The shift of a container's children: none when they are stored
        relative to the container (which carries it), else the pane's."""
        return children_origin(self._container_local, (0, 0), shift)

    def _fill_tab(
        self,
        control: ParsedFPControl,
        fpdco: ET.Element,
        ddo: ET.Element,
        shift: Offset,
    ) -> None:
        captions = [
            _caption(caption)
            for caption in ddo.findall(
                "tabControlPageInfoArray/SL__arrayElement/caption"
            )
        ]
        pages: list[ParsedFPTabPage] = []
        page_elems = ddo.findall("pageList/SL__arrayElement")
        for index, page in enumerate(page_elems):
            page_bounds = _bounds(page)
            if page_bounds is None:
                self.unread.append("a tab page with no bounds")
                continue
            pages.append(
                ParsedFPTabPage(
                    name=captions[index] if index < len(captions) else "",
                    bounds=page_bounds,
                    objects=self._read_objects(
                        page.find("zPlaneList"), self._children_shift(shift)
                    ),
                )
            )
        control.tab_pages = pages
        control.tab_selected = _selected_page(fpdco, ddo, captions, len(page_elems))


def _selected_page(
    fpdco: ET.Element, ddo: ET.Element, captions: list[str], page_count: int
) -> int | None:
    """The page shown when the VI was saved: the stored index when the file
    records one (the fPDCO's ``DefaultData``, then the ddo's
    ``tabControlPageSelValue``), else the caption equal to the shown tab text
    in the tab array's own label."""
    stored = _stored_page_index(fpdco, ddo)
    if stored is not None and stored < page_count:
        return stored
    shown = ddo.findtext(
        "partsList/SL__arrayElement[@class='tabArray']"
        "/partsList/SL__arrayElement[@class='label']/textRec/text"
    )
    text = clean_labview_string(shown)
    return captions.index(text) if text and text in captions else None


def _stored_page_index(fpdco: ET.Element, ddo: ET.Element) -> int | None:
    default = fpdco.findtext("DefaultData")
    if default:
        raw = decode_xml_entities_to_bytes(strip_surrounding_quotes(default))
        if len(raw) == 4:
            return int.from_bytes(raw, "big")
    selected = (ddo.findtext("tabControlPageSelValue") or "").strip()
    if selected:
        try:
            return int.from_bytes(bytes.fromhex(selected), "big")
        except ValueError:
            return None
    return None


def _caption(elem: ET.Element) -> str:
    """A tab caption: hex of the VI's text bytes, in the VI's own encoding."""
    try:
        raw = bytes.fromhex((elem.text or "").strip())
    except ValueError:
        return ""
    return decode_labview_text(raw).strip("\x00")


# --- field readers -----------------------------------------------------

Offset = tuple[int, int]


def _bounds(elem: ET.Element) -> tuple[int, int, int, int] | None:
    return heap_rect(elem.find("bounds"))


def _ratio(text: str | None) -> float | None:
    try:
        return float(struct.unpack(">f", bytes.fromhex((text or "").strip()))[0])
    except (ValueError, struct.error):
        return None


def _side_by_side(
    first: tuple[int, int, int, int], second: tuple[int, int, int, int]
) -> bool | None:
    """True when the two panes share top and bottom (one left of the other),
    False when they share left and right (one above the other)."""
    if first[0] == second[0] and first[2] == second[2]:
        return True
    if first[1] == second[1] and first[3] == second[3]:
        return False
    return None


def _int(text: str | None) -> int:
    return int_or_none(text) or 0
