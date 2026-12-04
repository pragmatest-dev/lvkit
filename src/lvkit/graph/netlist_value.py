"""The decoded value a constant holds in the netlist model.

Every view writes a constant's value from this one value and the constant's type
(``lvnet_value_write.value_text``); no view keeps a text of its own.
"""

from __future__ import annotations

from ..models import (
    LVType,
    LVTypeKind,
    ScalarValue,
    StructuredValue,
    Terminal,
    UndecodedValue,
    keeps_default_bytes,
    undecoded_parts_as_values,
)
from ..terminal_default import DefaultBehavior
from .lvnet_named_types import lvnet_named_stem
from .lvnet_scalar import lvnet_typed_scalar, string_text_of_literal
from .lvnet_value_kind import ValueKind, value_kind
from .lvnet_value_write import value_text
from .models import Constant, ConstantNode
from .netlist_models import DefaultValue, UnknownDefault
from .type_default_value import (
    default_structured_value,
    holds_default_value,
    unstored_default,
)
from .typed_default import is_empty_default
from .unwired_default import pane_default


def default_type_label(value: StructuredValue, lv_type: LVType | None) -> str | None:
    """The type label of a constant of a NAMED cluster type that holds that type's
    default value, else ``None``: terse lvnet writes ``<label>()`` for it instead of
    every field's value."""
    if (
        lv_type is None
        or lv_type.kind not in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF)
        or lvnet_named_stem(lv_type) is None
        or not holds_default_value(value, lv_type)
    ):
        return None
    return lv_type.type_descriptor(expand_named=False)


def constant_model_value(const: Constant | ConstantNode) -> StructuredValue:
    """The decoded value of ``const``: its decoded parts with each part lvkit did not
    decode an ``UndecodedValue`` of the reason; a class object is the class it is an
    object of; a value the file does not store is an ``UndecodedValue``."""
    lv_type = const.lv_type
    if lv_type is not None and value_kind(lv_type) is ValueKind.CLASS_OBJECT:
        return lv_type.classname or ""
    decoded = const.structured_value
    if decoded is None:
        if const.unwritable is not None:
            return UndecodedValue(const.unwritable.reason())
        return const.value if isinstance(const.value, str) else None
    value = undecoded_parts_as_values(decoded)
    assert not isinstance(value, (int, float, bool, bytes))
    return value  # type: ignore[return-value]


def pane_structured_default(terminal: Terminal) -> StructuredValue:
    """The decoded saved default of a cluster or array control, each part lvkit did
    not decode an ``UndecodedValue``; None for a control that keeps no decoded
    default."""
    if terminal.default_structured is None:
        return None
    return undecoded_parts_as_values(terminal.default_structured)  # type: ignore[return-value]


def pane_saved_default(terminal: Terminal) -> ScalarValue | StructuredValue:
    """The saved default of a connector-pane control as
    ``ConnectorPaneTerminal.default`` holds it: the decoded value for a type that
    keeps its default as decoded parts (``keeps_default_bytes``), else the typed
    scalar. None only when the file records no default."""
    saved = (
        pane_structured_default(terminal)
        if keeps_default_bytes(terminal.lv_type)
        else pane_default(terminal)
    )
    if saved is None and terminal.default_value is None:
        return unstored_default(terminal.lv_type)
    return saved


def pane_type_default(lv_type: LVType | None) -> ScalarValue | StructuredValue:
    """The default a connector-pane control of ``lv_type`` holds when its line writes
    none, in the form ``pane_saved_default`` gives; None for a type whose default is
    not read."""
    default = default_structured_value(lv_type)
    if default is None or keeps_default_bytes(lv_type):
        return default
    assert isinstance(default, str)
    return lvnet_typed_scalar(string_text_of_literal(default, lv_type), lv_type)


def pane_holds_type_default(
    value: ScalarValue | StructuredValue, lv_type: LVType | None
) -> bool:
    """Whether ``value`` is the default of ``lv_type``, which a line does not write."""
    if value is None:
        return False
    if keeps_default_bytes(lv_type):
        return holds_default_value(value, lv_type)
    return is_empty_default(value, lv_type)  # type: ignore[arg-type]


def default_value_text(default: DefaultValue) -> str:
    """The text of what an unwired input or tunnel holds: the value written from the
    terminal's type, ``(<behaviour>)`` for a documented behaviour, ``?`` for none."""
    content = default.value
    if isinstance(content, UnknownDefault):
        return content.value
    if isinstance(content, DefaultBehavior):
        return f"({content.value})"
    return value_text(content, default.lv_type)
