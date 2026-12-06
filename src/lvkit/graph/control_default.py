"""A front-panel control's saved default: what the file stores for it, and the typed
value it is.

``default_for`` reads the control's stored default (a default holding a class
instance is read again with the class's private-data fields, known only once the
class is loaded). ``saved_default`` is that default as a typed value of the
control's type: the decoded parts of a cluster or array (``keeps_default_bytes``),
else the typed scalar. A connector-pane control and a ``.ctl``'s own control hold
the same value.
"""

from __future__ import annotations

from ..models import (
    LVType,
    ScalarValue,
    StructuredValue,
    keeps_default_bytes,
    undecoded_parts_as_values,
)
from ..parser.models import ParsedFPControl
from ..parser.vi import _decode_element
from .lvnet_scalar import lvnet_typed_scalar, string_text_of_literal


def default_for(
    ctrl: ParsedFPControl | None, lv_type: LVType | None
) -> tuple[str | None, object]:
    """A control's default value and, for a cluster or array, its decoded parts
    (``Terminal.default_structured``). A default holding a class instance is read
    again with the class's private-data fields, which are known only once the class
    is loaded (``lv_type`` carries them); every other default is as the parse read
    it."""
    if ctrl is None:
        return None, None
    if ctrl.default_raw is not None and lv_type is not None:
        value, _, structured = _decode_element(ctrl.default_raw, lv_type)
        if value is not None:
            return value, structured
    return ctrl.default_value, None


def saved_default(
    lv_type: LVType | None,
    default_value: ScalarValue,
    default_structured: object,
) -> ScalarValue | StructuredValue:
    """The saved default of a control of ``lv_type`` as a typed value: each part of a
    cluster's or array's decoded default lvkit did not decode an ``UndecodedValue``
    of the reason (None for a control that keeps no decoded default), else the typed
    scalar. None only when the file records no default."""
    if keeps_default_bytes(lv_type):
        if default_structured is None:
            return None
        return undecoded_parts_as_values(default_structured)  # type: ignore[return-value]
    return lvnet_typed_scalar(string_text_of_literal(default_value, lv_type), lv_type)
