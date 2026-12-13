"""ParsedConstant value parsing."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Mapping
from typing import NamedTuple

from ...models import LVType
from ...session_class import SessionClass
from ..class_default import class_default
from ..constants import CONSTANT_DCO_CLASS, OPAQUE_NODE_CLASSES, TERMINAL_CLASS
from ..data_fill import DefaultDataSpace
from ..fp_heap_type import (
    _multilabel_items,
    _wrapped_control,
    ring_disabled_items,
    ring_item_values,
    typedef_default_matches,
)
from ..label_flags import label_is_hidden
from ..models import ParsedConstant
from ..refnum_tag_reader import read_refnum_tag_node
from ..type_resolution import resolve_type_rich
from ..utils import (
    UNIT_LABEL_PART_ID,
    clean_labview_string,
    decode_xml_entities_to_bytes,
)
from ..utils import (
    strip_surrounding_quotes as _strip_quotes,
)


def _extract_const_value_hex(dco: ET.Element) -> str | None:
    """The constant's value, as a hex string (bytes.fromhex-compatible).

    Two DCO field names have been observed to carry this:
    - ``ConstValue`` — literal hex text directly (seen in unit-test
      fixtures / older exports).
    - ``DefaultData`` — the field pylabview actually emits for
      ``bDConstDCO`` in every real-world VI checked this session. It is a
      quoted string mixing literal printable bytes and ``&#xNN;``/``&#N;``
      entities for non-printable ones, which must be entity-decoded (NOT
      run through ``clean_labview_string``, which deletes those entities
      rather than decoding them) before being hex-encoded.
    """
    const_val = dco.find("ConstValue")
    if const_val is not None and const_val.text:
        return const_val.text

    default_data = dco.find("DefaultData")
    if default_data is not None and default_data.text:
        raw = _strip_quotes(default_data.text)
        return decode_xml_entities_to_bytes(raw).hex()

    return None


def _extract_display_format(dco: ET.Element) -> str | None:
    """Raw printf-style format string from the constant's own numeric-label
    part (``ddo/partsList/.../numLabel/format``), e.g. ``%.0x`` for hex.

    Scoped to the constant's OWN ``ddo`` (one level: ``ddo/partsList``) —
    NOT a recursive ``.//`` search — so a cluster constant's outer ``dco``
    never picks up a nested field's numeric format (a cluster's own ddo is
    ``stdClust`` and has no ``numLabel`` part; its fields' formats live
    several levels deeper, under ``paneHierarchy/zPlaneList``, and are not
    extracted here)."""
    fmt = dco.find("ddo/partsList/SL__arrayElement[@class='numLabel']/format")
    if fmt is not None and fmt.text:
        text = _strip_quotes(fmt.text)
        return text or None
    return None


class _ConstantLabel(NamedTuple):
    """A label of a constant: its text, whether or not it is shown, and whether it
    is shown."""

    text: str | None
    visible: bool


def _constant_label_parts(dco: ET.Element) -> list[ET.Element]:
    return dco.findall("ddo/partsList/SL__arrayElement[@class='label']")


def _label_part(part: ET.Element) -> _ConstantLabel:
    """The text of one label part and whether it is shown: ``objFlags`` bit 0x8 (set
    = hidden, ``label_is_hidden``). The text is quoted and may span multiple lines;
    ``clean_labview_string`` strips the quotes and drops binary ``&#xNN;``
    byte-entities (so a label that is nothing but a control char, e.g.
    ``"&#x00;"``, cleans to empty and has no text). A label with no text is never
    shown."""
    visible = not label_is_hidden(part.findtext("objFlags"))
    text_el = part.find("textRec/text")
    if text_el is None or not text_el.text:
        return _ConstantLabel(None, False)
    text = clean_labview_string(text_el.text).strip()
    return _ConstantLabel(text or None, visible and bool(text))


def _extract_label(dco: ET.Element) -> _ConstantLabel:
    """The constant's own label: LabVIEW keeps it in the constant's own ``ddo`` as a
    ``partsList`` part ``class="label"`` (NOT a ``<label>`` tag), other than the
    unit label (part ``UNIT_LABEL_PART_ID``).

    When you "Create Constant" from a terminal, LabVIEW labels the constant with the
    terminal's name + default (``offset (0)``, ``length (rest)``, ``Substring``, ...)
    and hides it; a caption the developer made visible (e.g. ``largeNamesDict``) is
    shown.
    """
    for part in _constant_label_parts(dco):
        if part.findtext("partID") != UNIT_LABEL_PART_ID:
            return _label_part(part)
    return _ConstantLabel(None, False)


def _extract_unit_label(dco: ET.Element) -> _ConstantLabel:
    """The unit a number with units is shown with (``mm``): its text and whether it
    is shown, from the label part ``UNIT_LABEL_PART_ID`` alone."""
    for part in _constant_label_parts(dco):
        if part.findtext("partID") == UNIT_LABEL_PART_ID:
            return _label_part(part)
    return _ConstantLabel(None, False)


def _extract_ring(
    dco: ET.Element, default_space: DefaultDataSpace | None = None
) -> tuple[list[str], list[int], list[int]]:
    """A ring constant's item labels, values and disabled item numbers, from its
    own ``stdRing`` ddo (unwrapping a ``typeDef`` ddo first, the same way the
    front panel does).

    A ring's items are not part of its type -- the VI's type map records only
    its integer representation -- so this ddo is the one place they are kept.
    Values are ``[]`` when the ring is numbered by ordinal (see
    ``fp_heap_type.ring_item_values``); all three lists are empty for any other
    constant."""
    ddo = dco.find("ddo")
    if ddo is not None and ddo.get("class") == "typeDef":
        ddo = _wrapped_control(ddo)
    if ddo is None or ddo.get("class") != "stdRing":
        return [], [], []
    return (
        _multilabel_items(ddo),
        ring_item_values(ddo, default_space),
        ring_disabled_items(ddo),
    )


_COLLAPSED_FLAG = 0x10000000  # DDO objFlags bit: "View As Icon" (collapsed)


def _extract_default_matches_typedef(dco: ET.Element) -> bool | None:
    """Whether the constant's own ``typeDef`` ddo (for an array, its element's)
    carries the flag that its default value matches the type definition's."""
    ddo = dco.find("ddo")
    if ddo is not None and ddo.get("class") == "indArr":
        ddo = ddo.find("ddo")
    if ddo is None or ddo.get("class") != "typeDef":
        return None
    return typedef_default_matches(ddo)


def _extract_collapsed(dco: ET.Element) -> bool:
    """Whether a cluster/array constant is drawn COLLAPSED (View As Icon / the
    smaller collapsed form) — its display DDO's ``objFlags`` bit ``0x10000000``.
    Verified on DCAF ``Create Test Configuration.vi``: the collapsed cluster
    constants carry the bit (``0x10601024`` for the smaller rectangular form,
    ``0x11600024`` for the square View-As-Icon form) while expanded ones (incl.
    a one-boolean cluster that renders its member fine) carry ``0x00601004``.

    A TYPEDEF'd cluster/array constant wraps its display DDO in a ``typeDef``
    ddo whose own flags never carry the bit — the ``stdClust``/``indArr`` nested
    INSIDE it does, so descend into it first (the outermost nested composite,
    document order = the cluster itself, not a member sub-cluster)."""
    ddo = dco.find("ddo")
    if ddo is None:
        return False
    if ddo.get("class") == "typeDef":
        inner = ddo.find(".//SL__arrayElement[@class='stdClust']")
        if inner is None:
            inner = ddo.find(".//SL__arrayElement[@class='indArr']")
        if inner is not None:
            ddo = inner
    if ddo.get("class") not in ("stdClust", "indArr"):
        return False
    try:
        flags = int((ddo.findtext("objFlags") or "0").strip())
    except ValueError:
        return False
    return bool(flags & _COLLAPSED_FLAG)


def extract_constants(
    root: ET.Element,
    default_space: DefaultDataSpace | None = None,
    type_map: dict[int, LVType] | None = None,
    sessions: Mapping[int, SessionClass] | None = None,
) -> list[ParsedConstant]:
    """Extract constants from the block diagram.

    A constant with no value on the diagram but a ``tdOffset`` takes its value
    from ``default_space``, the VI's default data (see
    :meth:`DefaultDataSpace.constant_value`); ``type_map`` gives its type.

    Args:
        root: XML root element
        default_space: The VI's default data, when it has been read
        type_map: The VI's types, by TypeID
        sessions: The VI's session annotations, by the index a reference's
            tag part names

    Returns:
        List of ParsedConstant values
    """
    constants = []

    inside_opaque = {
        id(inner)
        for elem in root.iter()
        if elem.get("class") in OPAQUE_NODE_CLASSES
        for inner in elem.iter()
        if inner is not elem
    }
    selector = f".//nodeList//SL__arrayElement[@class='{TERMINAL_CLASS}']"
    for term in root.findall(selector):
        if id(term) in inside_opaque:
            continue
        dco = term.find(f"dco[@class='{CONSTANT_DCO_CLASS}']")
        if dco is None:
            continue

        uid = term.get("uid")
        type_desc = dco.find("typeDesc")
        value_hex = _extract_const_value_hex(dco)
        value_gap = None
        if value_hex is None and default_space is not None:
            stored = default_space.constant_value(
                dco.findtext("tdOffset"),
                resolve_type_rich(type_desc.text, type_map)
                if type_desc is not None and type_desc.text and type_map
                else None,
            )
            value_hex, value_gap = stored.value_hex, stored.gap
        stored_class = class_default(default_space, dco.findtext("tdOffset"))
        label = _extract_label(dco)
        unit_label = _extract_unit_label(dco)
        ring_labels, ring_values, ring_disabled = _extract_ring(dco, default_space)

        constants.append(
            ParsedConstant(
                uid=uid or "",
                type_desc=(
                    (type_desc.text or "unknown")
                    if type_desc is not None
                    else "unknown"
                ),
                value=value_hex,
                value_gap=value_gap,
                label=label.text if label.visible else None,
                label_text=label.text,
                label_visible=label.visible,
                display_format=_extract_display_format(dco),
                unit_label=unit_label.text,
                unit_label_visible=unit_label.visible,
                collapsed=_extract_collapsed(dco),
                ring_labels=ring_labels,
                ring_values=ring_values,
                ring_disabled=ring_disabled,
                default_matches_typedef=_extract_default_matches_typedef(dco),
                refnum_tags=read_refnum_tag_node(dco.find("ddo"), sessions),
                value_class=stored_class.value_class if stored_class else None,
                value_class_version=stored_class.version if stored_class else None,
            )
        )

    return constants
