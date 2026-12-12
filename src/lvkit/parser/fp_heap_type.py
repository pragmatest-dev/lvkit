"""Reconstruct an ``LVType`` from a front-panel control's heap (DDO) subtree.

The fallback path for VIs that carry no VCTP consolidated type pool — pre-LV9
(LV8.x) VIs, whose types pylabview cannot resolve because it reads types only
from ``VCTP`` (absent) and leaves the pre-LV9 ``TRec`` blocks raw. The type is
NOT lost, though: LabVIEW stores how it *draws* each control in the FP heap
(``_FPHb.xml``), and that drawing IS the structure —

* a **ring/enum** carries its item labels inline in a ``multiLabel`` ``<buf>``;
* a **cluster** lists its fields (in cluster order) in ``<ddoList>``, with each
  field's control nested in ``paneHierarchy/zPlaneList``;
* an **array** nests its element control the same way.

So we reconstruct the ``LVType`` by walking that subtree — clean-room, no VCTP,
no binary reverse-engineering, no LabVIEW. Used only when the VCTP path yields
nothing (see ``extract_fp_terminals``); for LV9+ VIs the VCTP result wins.

A cluster field is named by its control's label (``parsed_xml`` has put an 8.x
text record's text into the heap); a field with no label is named by position
(``field_0`` …).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from ..models import ClusterField, LVType, LVTypeKind, enum_values_from_labels
from .data_fill import DefaultDataSpace
from .utils import extract_label_strict

# Leaf FP control classes → their faithful scalar type token. (Numeric
# representation — I32 vs U16 vs DBL — is a further refinement; a bare
# ``Numeric`` is already faithful as "a scalar number", unlike ``cluster``.)
_SCALAR_CLASSES = {
    "stdString": "String",
    "stdBool": "Boolean",
    "stdPath": "Path",
    "stdNum": "Numeric",
    "stdColorNum": "Numeric",
}
_RING_CLASSES = {"stdRing", "stdEnum"}
_ARRAY_CLASSES = {"indArr", "stdArray"}
# Control classes this reconstructor understands (a typedef wraps one of these).
_KNOWN_CLASSES = _SCALAR_CLASSES.keys() | _RING_CLASSES | _ARRAY_CLASSES | {"stdClust"}


def _multilabel_items(ctrl: ET.Element) -> list[str]:
    """The ordered item labels of a ring/enum, from its ``multiLabel`` ``<buf>``
    (``(4)"No Op""Major Increment"…``). Empty when none is present."""
    for ml in ctrl.iter("SL__arrayElement"):
        if ml.get("class") != "multiLabel":
            continue
        buf = ml.findtext("buf")
        if not buf:
            continue
        # Drop the leading ``(count)`` then read the concatenated quoted items.
        body = buf.split(")", 1)[1] if ")" in buf else buf
        return re.findall(r'"([^"]*)"', body)
    return []


def ring_sparse_values(ctrl: ET.Element) -> list[int]:
    """A ring's own item values, from its ``<ringSparseValues>``, in item order.

    LabVIEW records them only when they differ from the item ordinals (a ring
    whose items stand for 0, 1024 and 8192, say); a ring numbered 0, 1, 2, ...
    carries no such element, and this returns ``[]``. pylabview emits each
    element as the raw heap integer in hex -- big-endian, signed, minimal
    length (its ``HeapNodeStdInt`` encoding) -- so ``0400`` is 1024 and ``FF``
    is -1. An element that isn't hex drops the whole list (``[]``) rather than
    leave the values misaligned with the labels."""
    return _heap_integers(ctrl, "ringSparseValues")


def ring_disabled_items(ctrl: ET.Element) -> list[int]:
    """The item numbers (0-based positions in the item list) a ring, or a
    polymorphic VI's instance selector, shows disabled, from its
    ``<ringDisabledIndicies>``, in the ascending order the file lists them;
    ``[]`` for none. The elements are heap integers in hex, read as
    ``ring_sparse_values`` reads its elements (the corpus stores each as one
    byte); an element that isn't hex drops the whole list."""
    return _heap_integers(ctrl, "ringDisabledIndicies")


def _heap_integers(ctrl: ET.Element, tag: str) -> list[int]:
    """The integers of the ``SL__arrayElement`` children of ``ctrl``'s ``tag``,
    each a hex heap integer (big-endian, signed, minimal length); ``[]`` when
    any element is not hex or is empty."""
    values: list[int] = []
    for elem in ctrl.findall(f"{tag}/SL__arrayElement"):
        try:
            raw = bytes.fromhex(elem.text or "")
        except ValueError:
            return []
        if not raw:
            return []
        values.append(int.from_bytes(raw, "big", signed=True))
    return values


def ring_item_values(
    ctrl: ET.Element, default_space: DefaultDataSpace | None = None
) -> list[int]:
    """A ring's item values, in item order, from the one place its heap keeps
    them: ``<ringSparseValues>`` when present, else the slot of the VI's default
    data space that ``<ringTdOffset>`` names (``DefaultDataSpace.
    ring_item_values``). ``[]`` means the items are numbered 0, 1, 2, ..."""
    sparse = ring_sparse_values(ctrl)
    if sparse or default_space is None:
        return sparse
    return default_space.ring_item_values(ctrl.findtext("ringTdOffset"))


def typedef_default_matches(typedef: ET.Element) -> bool | None:
    """Whether a ``typeDef`` ddo's instance default value equals the type
    definition's, from its ``<kSLHDefaultValueMatchesCtlVI>`` flag: ``True``
    (``True`` text), ``False`` (an empty element, which is how a False heap
    boolean is written) or ``None`` (no element: the file stores no flag)."""
    flag = typedef.find("kSLHDefaultValueMatchesCtlVI")
    if flag is None:
        return None
    return (flag.text or "").strip() == "True"


def _wrapped_control(typedef: ET.Element) -> ET.Element | None:
    """The single control a ``typeDef`` DDO wraps: the one child of its
    ``partsList`` that holds a ``<typeDesc>``, whatever its class (the other
    children are the instance's ``label`` parts and its ``annex`` part, which
    have none). A nested typedef or reference control is the wrapped control when
    it is that child; a reference's payload is not the wrapped control, and its
    type comes from the saved descriptor. None when no child holds a
    ``<typeDesc>``. Over 2,500 cached front-panel files every one of 3,889
    typedefs with a ``partsList`` has exactly one such child
    (``labview-binary-format.md``, "A type definition instance's partsList")."""
    parts = typedef.find("partsList")
    if parts is None:
        return None
    for part in parts:
        if part.find("typeDesc") is not None:
            return part
    return None


def fpdco_ddo(fpdco: ET.Element) -> ET.Element | None:
    """The data display object a front-panel control (``fPDCO``) holds: its ``ddo``
    child, else the first child of a ``std…`` class or a ``typeDef``; None when it
    has none."""
    ddo = fpdco.find("ddo")
    if ddo is not None:
        return ddo
    for child in fpdco:
        child_class = child.get("class", "")
        if child_class.startswith("std") or child_class == "typeDef":
            return child
    return None


def wrapped_control_uids(ddo: ET.Element) -> tuple[str, ...]:
    """The uids of the controls a ``typeDef`` ddo wraps, outermost first (a typedef
    of a typedef lists both): an Event Structure's event names a typedef control by
    the uid of the control it wraps, not by the ``typeDef``'s own. Empty for a ddo
    that is not a ``typeDef``."""
    uids: list[str] = []
    current: ET.Element | None = ddo
    while current is not None and current.get("class") == "typeDef":
        current = _wrapped_control(current)
        if current is not None and (uid := current.get("uid")):
            uids.append(uid)
    return tuple(uids)


def typedef_instance_of(fp_root: ET.Element, control: ET.Element) -> ET.Element | None:
    """The ``typeDef`` element ``control`` is the wrapped control of (the inverse of
    ``_wrapped_control``), or None when the control is not wrapped. The instance's
    label (``extract_label``) is on the returned element, the control's own label
    is the type definition's."""
    for typedef in fp_root.iter():
        if typedef.get("class") == "typeDef" and _wrapped_control(typedef) is control:
            return typedef
    return None


def _direct_fields(clust: ET.Element) -> list[ET.Element]:
    """A cluster's DIRECT field controls, in CLUSTER order.

    ``<ddoList>`` lists the field DDO uids in the logical cluster order (e.g.
    status/code/source for an error cluster); the field controls themselves sit
    in this cluster's own ``paneHierarchy/zPlaneList``. Matching by uid — rather
    than walking descendants — is what keeps a nested cluster's OWN fields from
    leaking up into its parent.

    Every uid in ``ddoList`` is a real field regardless of its heap ``class``
    — unlike :func:`_array_element` (which scans an unordered subtree and needs
    ``_KNOWN_CLASSES`` to tell a real control from other XML children), this is
    a closed, already-ordered list of field uids,
    so no class filter is needed to identify one. A caller that cannot model a
    field's class on its own (:func:`reconstruct_control_lvtype`) handles that
    per field, by returning ``None`` for that field's type.
    """
    ddo_list = clust.find("ddoList")
    if ddo_list is None:
        return []
    order = [e.get("uid") for e in ddo_list.findall("SL__arrayElement")]

    zplane = clust.find("paneHierarchy/zPlaneList")
    if zplane is None:
        return []
    by_uid = {e.get("uid"): e for e in zplane.findall("SL__arrayElement")}
    return [by_uid[uid] for uid in order if uid in by_uid]


def _array_element(arr: ET.Element) -> ET.Element | None:
    """An array's element control — the first known-class control in its
    ``paneHierarchy/zPlaneList``."""
    zplane = arr.find("paneHierarchy/zPlaneList")
    if zplane is None:
        return None
    for e in zplane.findall("SL__arrayElement"):
        if e.get("class") in _KNOWN_CLASSES or e.get("class") == "typeDef":
            return e
    return None


def reconstruct_control_lvtype(
    ctrl: ET.Element,
    depth: int = 0,
) -> LVType | None:
    """Reconstruct the ``LVType`` of one FP control DDO from its heap subtree.

    Returns ``None`` for a control class this reconstructor does not model (e.g.
    ``udClassDDO`` — a class refnum whose class name is not in the FP heap), so
    the caller can fall through to another source rather than mislabel it.
    """
    if depth > 32:  # pathological nesting guard
        return None
    cls = ctrl.get("class", "")

    if cls == "typeDef":
        inner = _wrapped_control(ctrl)
        if inner is None:
            return None
        return reconstruct_control_lvtype(inner, depth + 1)

    if cls in _RING_CLASSES:
        items = _multilabel_items(ctrl)
        if not items:
            return None
        return LVType(
            kind=LVTypeKind.ENUM,
            underlying_type="Ring",
            values=enum_values_from_labels(
                items, ring_sparse_values(ctrl), ring_disabled_items(ctrl)
            ),
        )

    if cls == "stdClust":
        fields: list[ClusterField] = []
        for i, field_ctrl in enumerate(_direct_fields(ctrl)):
            label = extract_label_strict(field_ctrl)
            fields.append(
                ClusterField(
                    name=label or f"field_{i}",
                    type=reconstruct_control_lvtype(field_ctrl, depth + 1),
                    labelled=label is not None,
                )
            )
        if not fields:
            return None
        return LVType(kind=LVTypeKind.CLUSTER, underlying_type="Cluster", fields=fields)

    if cls in _ARRAY_CLASSES:
        # Unlike ring/cluster (which return None when empty), an array stays a
        # faithful ``array`` even when its element type can't be reconstructed —
        # array-ness itself is real information, and ``type_descriptor`` renders the
        # unknown element as ``[?]``.
        elem = _array_element(ctrl)
        return LVType(
            kind=LVTypeKind.ARRAY,
            underlying_type="Array",
            element_type=(
                reconstruct_control_lvtype(elem, depth + 1)
                if elem is not None
                else None
            ),
            dimensions=1,
        )

    if cls in _SCALAR_CLASSES:
        return LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=_SCALAR_CLASSES[cls])

    return None


def reconstruct_dco_lvtype(fpdco: ET.Element) -> LVType | None:
    """Reconstruct the ``LVType`` of a front-panel DCO from its control subtree.

    The DCO's control is its ``<ddo>`` child; delegate to
    :func:`reconstruct_control_lvtype`. ``None`` when the DCO has no control or
    its type isn't reconstructable from the heap.
    """
    ddo = fpdco.find("ddo")
    return reconstruct_control_lvtype(ddo) if ddo is not None else None
