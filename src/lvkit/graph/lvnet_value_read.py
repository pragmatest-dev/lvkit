"""The value an lvnet value text writes: the inverse of ``lvnet_value_write``.

``read_value`` builds the decoded value (``StructuredValue``) the parser makes for a
constant of the type: the text of a scalar, a ``dict`` by field name for a cluster
(a field the text leaves out takes its type's default), nested ``list`` for an
array, ``ComplexValue``, ``hightime.datetime``. A token is told by its form
(spec §2.2); the type gives a number its leaf text and a string its quotes.
"""

from __future__ import annotations

from collections.abc import Callable
from fractions import Fraction

from ..lv_type_codes import INTEGER_TYPE_NAMES, REAL_FLOAT_TYPE_NAMES, plain_number_name
from ..measure_data import measure_data_value_type
from ..models import (
    ClusterField,
    ComplexValue,
    EmptyArray,
    LVType,
    LVTypeKind,
    ScalarValue,
    StructuredValue,
    UndecodedValue,
    UntypedValue,
    unique_names,
)
from ..parser.refnum_value import NULL_REFNUM, holds_handle
from ..path_value import is_path_text
from .lvnet_lex import find_top_level, keyword_part, read_name, split_top_level
from .lvnet_number import read_number
from .lvnet_quoted import LvnetParseError, scan_quoted_literal, unescape_lvnet_string
from .lvnet_scalar import is_string_value_type
from .lvnet_timestamp_text import read_timestamp_iso
from .lvnet_type_write import (
    ARRAY_WORD,
    CLASS_WORD,
    CLUSTER_WORD,
    DIMENSION_SIZES_KEY,
    ERROR_WORD,
    MAP_WORD,
    SCALAR_WORDS,
    SET_WORD,
    UNKNOWN,
    type_text,
)
from .lvnet_value_kind import ValueKind, value_kind
from .lvnet_value_picture import read_picture
from .lvnet_value_special import read_variant
from .lvnet_value_write import (
    COMPONENT_TYPE_NAMES,
    IMAGINARY_KEY,
    KEY_ASSIGN,
    NOT_A_REFNUM,
    POSITION_MARK,
    REAL_KEY,
    REASON_KEY,
    TIMESTAMP_WORD,
)
from .type_default_value import default_structured_value

_NUMBER_WORDS = ("Inf", "-Inf", "NaN")
_NEGATIVE = "-"
_ITEM_QUOTES = "'\""
_STRING_QUOTE = '"'


def is_scalar_value_text(text: str) -> bool:
    """Whether ``text`` reads as a scalar value in a value position: a quoted string,
    a Boolean, a number (with its enum or ring item), a Path or Not a Refnum."""
    try:
        read_scalar(text, None)
    except ValueError:
        return False
    return True


def read_scalar(text: str, lv_type: LVType | None) -> ScalarValue:
    """The value ``text`` writes, of ``lv_type`` (None when the type is not known),
    as the Python value the type holds. Raises ``ValueError`` for text that is none
    of the scalar forms or no value of the type."""
    token = text.strip()
    if token == NOT_A_REFNUM:
        if lv_type is not None and not holds_handle(lv_type):
            raise LvnetParseError(f"{token} is not a value of {lv_type}")
        return NULL_REFNUM
    if is_path_text(token):
        return token
    if token.startswith('"'):
        if scan_quoted_literal(token, 0) != len(token):
            raise LvnetParseError(f"trailing text after quoted literal: {token!r}")
        return unescape_lvnet_string(token)
    if token == "True":
        return True
    if token == "False":
        return False
    return _number_value(_number_token(token), lv_type)


def _number_token(token: str) -> str:
    """The number of ``token``, a number and the item an enum or ring value names."""
    number, _, item = token.partition(" ")
    if not _is_number_token(number):
        raise LvnetParseError(f"cannot read {token!r} as a value")
    if item:
        _check_item(item)
    return number


def read_leaf(text: str, lv_type: LVType | None) -> str:
    """The text the parser holds for the scalar ``text`` writes, of ``lv_type``: the
    digits of a number, ``True`` / ``False``, the ``repr`` of a string's text, a
    Path's text."""
    token = text.strip()
    value = read_scalar(token, lv_type)
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, str):
        quoted = token.startswith(_STRING_QUOTE)
        return repr(value) if quoted and is_string_value_type(lv_type) else value
    return _number_leaf(_number_token(token), lv_type)


def _is_number_token(token: str) -> bool:
    """A number is a digit or ``-`` then a digit, or a word of ``_NUMBER_WORDS``."""
    if token in _NUMBER_WORDS:
        return True
    digits = token[1:] if token.startswith(_NEGATIVE) else token
    return digits[:1].isascii() and digits[:1].isdigit()


def _check_item(text: str) -> None:
    """``text`` is exactly one item name, ``'<item>'``."""
    name = text.lstrip()
    _, end = read_name(name)
    if end != len(name):
        raise LvnetParseError(f"text after the item name: {text!r}")


def _number_leaf(token: str, lv_type: LVType | None) -> str:
    """``token`` as the leaf text its type holds: the digits of an integer, enum or
    ring, the float text of a real; with no type, the digits when it is an integer,
    else a double."""
    underlying = (lv_type.underlying_type or "") if lv_type is not None else ""
    if lv_type is not None and (
        lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING)
        or lv_type.values
        or underlying in INTEGER_TYPE_NAMES
    ):
        return str(int(token))
    if underlying in REAL_FLOAT_TYPE_NAMES:
        return read_number(token, underlying)
    try:
        return str(int(token))
    except ValueError:
        return read_number(token, "NumFloat64")


def _number_value(token: str, lv_type: LVType | None) -> ScalarValue:
    """``token`` as the Python number its type holds: an int for an integer, enum or
    ring, a float for a real; with no type, an int when it is one, else a float."""
    leaf = _number_leaf(token, lv_type)
    try:
        return int(leaf)
    except ValueError:
        return float(leaf)


def read_value(text: str, lv_type: LVType | None) -> StructuredValue:
    """The decoded value ``text`` writes, of ``lv_type`` (None when the type is not
    known: the text then decides a part's shape alone)."""
    token = text.strip()
    if token == UNKNOWN:
        return None
    if token.startswith(f"{UNKNOWN}("):
        return _read_undecoded(token)
    if lv_type is None:
        return UntypedValue(token)
    return _READERS[value_kind(lv_type)](token, lv_type)


def _read_undecoded(token: str) -> UndecodedValue:
    prefix = f"{UNKNOWN}({REASON_KEY}{KEY_ASSIGN}"
    reason = token[len(prefix) : -1]
    if not token.startswith(prefix) or not token.endswith(")"):
        raise LvnetParseError(f"not a value: {token!r}")
    if scan_quoted_literal(reason, 0) != len(reason):
        raise LvnetParseError(f"a reason is one quoted string: {token!r}")
    return UndecodedValue(unescape_lvnet_string(reason))


def _arguments(token: str, head: str) -> list[str]:
    """The items of the constructor ``head(...)``."""
    if not (token.startswith(f"{head}(") and token.endswith(")")):
        raise LvnetParseError(f"expected {head}(...), found {token!r}")
    return split_top_level(token[len(head) + 1 : -1], ",", quotes=_ITEM_QUOTES)


def _split_item(item: str) -> tuple[str, str]:
    """``(label, value text)`` of ``<label>=<value>``."""
    at = find_top_level(item, KEY_ASSIGN, quotes=_ITEM_QUOTES)
    if at == -1:
        raise LvnetParseError(f"expected <label>={KEY_ASSIGN}<value>: {item!r}")
    return item[:at].strip(), item[at + 1 :].strip()


def _read_leaf_value(token: str, lv_type: LVType) -> StructuredValue:
    return read_leaf(token, lv_type)


def _read_fixed_point(token: str, lv_type: LVType) -> StructuredValue:
    try:
        Fraction(token)
    except ValueError:
        raise LvnetParseError(f"{token!r} is not a decimal number") from None
    return token


def _bracketed(token: str) -> str:
    if not (token.startswith("[") and token.endswith("]")):
        raise LvnetParseError(f"expected [...], found {token!r}")
    return token[1:-1]


def _read_empty_sizes(token: str) -> tuple[int, ...]:
    """The sizes of ``Array(dimension-sizes=[0, 3])``."""
    items = [keyword_part(item) for item in _arguments(token, ARRAY_WORD)]
    if len(items) != 1 or items[0] is None or items[0][0] != DIMENSION_SIZES_KEY:
        raise LvnetParseError(f"expected Array(dimension-sizes=[...]): {token!r}")
    sizes = _bracketed(items[0][1])
    return tuple(int(size) for size in split_top_level(sizes, ","))


def _read_array(token: str, lv_type: LVType) -> StructuredValue:
    if token.startswith(f"{ARRAY_WORD}("):
        return EmptyArray(_read_empty_sizes(token))
    return _read_dimension(
        _bracketed(token), lv_type.element_type, lv_type.dimensions or 1
    )


def _read_dimension(
    inner: str, element: LVType | None, depth: int
) -> list[StructuredValue]:
    parts = split_top_level(inner, ",", quotes=_ITEM_QUOTES)
    if depth > 1:
        return [_read_dimension(_bracketed(p), element, depth - 1) for p in parts]
    return [read_value(p, element) for p in parts]


def _field_position(label: str, mark: str, fields: list[ClusterField]) -> int:
    """The position ``@<k>`` (``mark``) names, a field of ``fields``."""
    digits = mark[len(POSITION_MARK) :]
    if not digits.isdigit() or int(digits) >= len(fields):
        raise LvnetParseError(f"{label} is no field of the cluster")
    return int(digits)


def _label_position(label: str, lv_type: LVType) -> int:
    """The position in the cluster of the field ``label`` names: ``@<k>``,
    ``'<name>'@<k>`` (a repeated name) or the name of the one field with that
    name."""
    fields = lv_type.fields or []
    if label.startswith(POSITION_MARK):
        return _field_position(label, label, fields)
    name, end = read_name(label)
    if label[end:].startswith(POSITION_MARK):
        position = _field_position(label, label[end:], fields)
        if not (fields[position].labelled and fields[position].name == name):
            raise LvnetParseError(f"{label} is not the field of that name")
        return position
    if end != len(label):
        raise LvnetParseError(f"text after the field name: {label!r}")
    matches = [i for i, f in enumerate(fields) if f.labelled and f.name == name]
    if len(matches) != 1:
        raise LvnetParseError(f"{label} names {len(matches)} fields of the cluster")
    return matches[0]


def _read_fields(items: list[str], fields_type: LVType) -> dict[str, StructuredValue]:
    fields = fields_type.fields or []
    given: dict[int, str] = {}
    for item in items:
        label, value = _split_item(item)
        given[_label_position(label, fields_type)] = value
    held: dict[str, StructuredValue] = {}
    for position, (field, key) in enumerate(
        zip(fields, unique_names(f.name for f in fields), strict=True)
    ):
        if position in given:
            held[key] = read_value(given[position], field.type)
            continue
        default = default_structured_value(field.type)
        if default is None:
            raise LvnetParseError(f"field {field.name!r} has no value and no default")
        held[key] = default
    return held


def _read_cluster(token: str, lv_type: LVType) -> StructuredValue:
    head = ERROR_WORD if value_kind(lv_type) is ValueKind.ERROR else CLUSTER_WORD
    return _read_fields(_arguments(token, head), lv_type)


def _read_waveform(token: str, lv_type: LVType) -> StructuredValue:
    parts = measure_data_value_type(lv_type.measure_flavor)
    assert parts is not None
    return _read_fields(_arguments(token, type_text(lv_type)), parts)


def _read_class(token: str, lv_type: LVType) -> StructuredValue:
    prefix = f"{CLASS_WORD}{{"
    if not (token.startswith(prefix) and token.endswith("}()")):
        raise LvnetParseError(f"expected {CLASS_WORD}{{'<class>'}}(), found {token!r}")
    inner = token[len(prefix) : -len("}()")]
    name, end = read_name(inner)
    if end != len(inner):
        raise LvnetParseError(f"text after the class name: {token!r}")
    return name


def _read_timestamp(token: str, lv_type: LVType) -> StructuredValue:
    (iso,) = _arguments(token, TIMESTAMP_WORD)
    if scan_quoted_literal(iso, 0) != len(iso):
        raise LvnetParseError(f"a time is one quoted string: {token!r}")
    return read_timestamp_iso(unescape_lvnet_string(iso))


def _read_complex_parts(token: str, word: str, underlying: str) -> ComplexValue:
    items = [keyword_part(item) for item in _arguments(token, word)]
    if len(items) != 2 or None in items:
        raise LvnetParseError(f"expected {word}(x=<number>, y=<number>): {token!r}")
    (real_key, real), (imag_key, imag) = items  # type: ignore[misc]
    if (real_key, imag_key) != (REAL_KEY, IMAGINARY_KEY):
        raise LvnetParseError(f"expected {word}(x=<number>, y=<number>): {token!r}")
    component = COMPONENT_TYPE_NAMES[underlying]
    return ComplexValue(read_number(real, component), read_number(imag, component))


def _read_complex(token: str, lv_type: LVType) -> StructuredValue:
    underlying = plain_number_name(lv_type.underlying_type or "")
    return _read_complex_parts(token, SCALAR_WORDS[underlying], underlying)


def _read_variant(token: str, lv_type: LVType) -> StructuredValue:
    return read_variant(token, read_value)


def _read_picture(token: str, lv_type: LVType) -> StructuredValue:
    return read_picture(token)


def _read_collection(token: str, lv_type: LVType) -> StructuredValue:
    if lv_type.underlying_type == "Set":
        return [
            read_value(item, lv_type.element_type)
            for item in _arguments(token, SET_WORD)
        ]
    entries: list[StructuredValue] = []
    for item in _arguments(token, MAP_WORD):
        key, value = _split_item(item)
        entries.append(
            [
                read_value(key, lv_type.element_type),
                read_value(value, lv_type.value_type),
            ]
        )
    return entries


_READERS: dict[ValueKind, Callable[[str, LVType], StructuredValue]] = {
    ValueKind.CLASS_OBJECT: _read_class,
    ValueKind.PICTURE: _read_picture,
    ValueKind.VARIANT: _read_variant,
    ValueKind.TIMESTAMP: _read_timestamp,
    ValueKind.WAVEFORM: _read_waveform,
    ValueKind.ERROR: _read_cluster,
    ValueKind.CLUSTER: _read_cluster,
    ValueKind.ARRAY: _read_array,
    ValueKind.SET: _read_collection,
    ValueKind.MAP: _read_collection,
    ValueKind.FIXED_POINT: _read_fixed_point,
    ValueKind.COMPLEX: _read_complex,
    ValueKind.ENUM: _read_leaf_value,
    ValueKind.SCALAR: _read_leaf_value,
}
