"""The ``Variant(...)`` value of lvnet (spec §10.3): ``Variant()`` for the empty
Variant; ``Variant(value : <type> = <value>)`` for one that holds a value, the type
written as a type (every named type by its structure) and the value by that type; then
``'<attribute>'=<Variant>`` for each attribute in stored order, an attribute's value
being a Variant written the same way. A Variant with attributes and no value is
LabVIEW's lookup table: ``Variant('a'=Variant(value : DBL = 1.5))``.

The writer and the reader of a value call these with the recursive value writer or
reader of their module, so this module imports neither.
"""

from __future__ import annotations

from collections.abc import Callable

from ..models import LVType, StructuredValue, VariantData
from ..string_literal import quote_name
from .lvnet_lex import find_top_level, read_name, split_top_level
from .lvnet_quoted import LvnetParseError
from .lvnet_repeated_types import plain_types
from .lvnet_type_read import TypeTable
from .lvnet_type_write import expand_all, type_text

VARIANT_WORD = "Variant"
_ITEM_QUOTES = "'\""
_ASSIGN = "="
_NAME_QUOTE = "'"
_VALUE_LABEL = "value : "


def variant_text(
    value: VariantData, write: Callable[[object, LVType | None], str]
) -> str:
    """``Variant(...)``: the value item when it holds a value, then each attribute."""
    items: list[str] = []
    if value.value_type is not None:
        with plain_types():
            held = type_text(value.value_type, expand=expand_all)
        items.append(
            f"{_VALUE_LABEL}{held} {_ASSIGN} {write(value.value, value.value_type)}"
        )
    items.extend(
        f"{quote_name(name)}{_ASSIGN}{variant_text(attribute, write)}"
        for name, attribute in value.attributes
    )
    return f"{VARIANT_WORD}({', '.join(items)})"


def read_variant(
    token: str, read: Callable[[str, LVType | None], StructuredValue]
) -> VariantData:
    """The Variant ``token`` (``Variant(...)``) writes."""
    prefix = f"{VARIANT_WORD}("
    if not (token.startswith(prefix) and token.endswith(")")):
        raise LvnetParseError(f"expected {VARIANT_WORD}(...), found {token!r}")
    value_type: LVType | None = None
    held: StructuredValue = None
    attributes: list[tuple[str, VariantData]] = []
    items = split_top_level(token[len(prefix) : -1], ",", quotes=_ITEM_QUOTES)
    for position, item in enumerate(items):
        at = find_top_level(item, _ASSIGN, quotes=_ITEM_QUOTES)
        if at == -1:
            raise LvnetParseError(f"expected <label>=<value>: {item!r}")
        label, text = item[:at].strip(), item[at + 1 :].strip()
        if label.startswith(_NAME_QUOTE):
            name, end = read_name(label)
            if end != len(label):
                raise LvnetParseError(f"text after the attribute name: {label!r}")
            attributes.append((name, read_variant(text, read)))
            continue
        if position != 0 or not label.startswith(_VALUE_LABEL):
            raise LvnetParseError(
                f"the value comes first in a Variant, as 'value : <type> = <value>': "
                f"{token!r}"
            )
        value_type = TypeTable(read_value=read).read(label[len(_VALUE_LABEL) :])
        if value_type is None:
            raise LvnetParseError(f"a Variant's value needs a type: {item!r}")
        held = read(text, value_type)
    return VariantData(value_type, held, tuple(attributes))
