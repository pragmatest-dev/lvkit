"""A front panel's key bindings, from the heap root's ``keyMappingList``.

Each ``KeyMappingBinding`` has the key (``VKey``), its ``Action`` and the uid of
the object it is bound to (``Obj``): a control's ``ddo``, a cluster field's
element, or the control a ``typeDef`` wraps. ``CharCode`` and ``Mods`` are 0 in
every binding of the sample corpus and are not read. See
``labview-binary-format.md``, "Front-panel key bindings".
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from ..key_binding import KeyBinding
from .fp_heap_type import _wrapped_control
from .models import ParsedFPControl
from .utils import int_or_none

_BINDINGS = "root/keyMappingList/bindings/SL__arrayElement"


def attach_key_bindings(root: ET.Element, controls: list[ParsedFPControl]) -> list[str]:
    """Set ``key_bindings`` on each control the panel's bindings name, in file
    order. Returns a phrase for each binding that names no control (for
    ``ParsedFrontPanel.unread_objects``)."""
    bindings = root.findall(_BINDINGS)
    if not bindings:
        return []
    by_uid = _controls_by_uid(controls)
    for typedef in root.iter():
        if typedef.get("class") == "typeDef":
            inner = _wrapped_control(typedef)
            control = by_uid.get(typedef.get("uid", ""))
            if inner is not None and control is not None:
                by_uid.setdefault(inner.get("uid", ""), control)
    found: dict[int, list[KeyBinding]] = {}
    unread: list[str] = []
    for binding in bindings:
        obj = binding.find("Obj")
        uid = obj.get("uid", "") if obj is not None else ""
        action = int_or_none(binding.findtext("Action"))
        key = int_or_none(binding.findtext("VKey"))
        control = by_uid.get(uid)
        if control is None or action is None or key is None:
            unread.append(f"a key binding (object uid {uid or 'none'})")
            continue
        found.setdefault(id(control), []).append(KeyBinding(action=action, key=key))
    for control in _walk(controls):
        if id(control) in found:
            control.key_bindings = tuple(found[id(control)])
    return unread


def _walk(controls: list[ParsedFPControl]) -> list[ParsedFPControl]:
    """``controls`` and, inside them, every cluster field control."""
    out: list[ParsedFPControl] = []
    for control in controls:
        out.append(control)
        out.extend(_walk(control.children))
    return out


def _controls_by_uid(controls: list[ParsedFPControl]) -> dict[str, ParsedFPControl]:
    """Each control by the uid of its object: a top-level control's ``ddo``, a
    cluster field's element."""
    by_uid: dict[str, ParsedFPControl] = {}
    for control in controls:
        if control.ddo_uid:
            by_uid[control.ddo_uid] = control
        for child in _walk(control.children):
            by_uid[child.uid] = child
    return by_uid
