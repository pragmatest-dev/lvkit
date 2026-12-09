"""The lvnet ``(<settings>)`` group of a node or structure header (§3).

ONE writer and ONE reader for every header kind. A kind's settings are a frozen
dataclass (``netlist_models``); each field is one setting. The writer walks the
dataclass's fields; the reader looks the kind's dataclass up in
``lvnet_grammar.LVNET_SETTINGS_BY_KEYWORD`` and builds it. Whether a trailing
``(...)`` is the settings group is decided by its SHAPE alone (every item is
``name=value``), never by what the names or values say.
"""

from __future__ import annotations

import dataclasses
import re
import typing
from collections.abc import Callable
from enum import Enum
from typing import Any, TypeVar

from ..string_literal import quote_name
from .lvnet_express_configuration import configuration_text, read_configuration
from .lvnet_grammar import (
    _LVNET_DRIVER_OP,
    _LVNET_SETTING_ASSIGN,
    _LVNET_SETTING_ITEM_SEP,
    _LVNET_SETTINGS_PREFIX,
    _LVNET_UNWIRED,
    LVNET_SETTINGS_BY_KEYWORD,
)
from .lvnet_lex import (
    find_top_level,
    scan_name,
    scan_uid,
    split_top_level,
    unescape_name,
)
from .lvnet_positions import positions_text, read_positions
from .lvnet_quoted import (
    LvnetParseError,
    scan_quoted_literal,
    unescape_lvnet_string,
)
from .lvnet_scalar import lvnet_literal_token
from .netlist_models import (
    NodeLabelSettings,
    NodeSettings,
    RoleNodeSettings,
    SettingForm,
    TerminalSettings,
)

_S = TypeVar("_S", bound=NodeSettings)
_L = TypeVar("_L", bound=NodeLabelSettings)
_LABEL_FIELDS = frozenset(f.name for f in dataclasses.fields(NodeLabelSettings))
# The fields a ``RoleNodeSettings`` adds to the label settings.
_ROLE_FIELDS = frozenset(f.name for f in dataclasses.fields(RoleNodeSettings)) - (
    _LABEL_FIELDS
)
# The facts a node stores that verbose text adds after its label: a Property or
# Invoke Node's method code and object-model id.
_STORED_FACT_FIELDS = frozenset({"method_code", "object_method_id"})

# A setting item's name: a lowercase hyphenated word, directly followed by ``=``
# (no spaces around it, so ``name = value`` is never a setting).
_SETTING_ITEM_RE = re.compile(
    rf"^([a-z]+(?:-[a-z]+)*){_LVNET_SETTING_ASSIGN}(.*)$", re.S
)
_INT_RE = re.compile(r"^-?\d+$")


def setting_name(field_name: str) -> str:
    """A settings field's name as lvnet and JSON spell it."""
    return field_name.rstrip("_").replace("_", "-")


def _setting_fields(
    settings: NodeSettings,
) -> list[tuple[dataclasses.Field[Any], Any]]:
    """The fields of ``settings`` with their values, in the order they are written:
    a kind's own settings, then the ``object=`` and ``rows=`` of a node that has
    them, then the label settings every node kind shares, then the stored facts
    (``_STORED_FACT_FIELDS``)."""
    fields = [(f, getattr(settings, f.name)) for f in dataclasses.fields(settings)]
    if isinstance(settings, NodeLabelSettings):
        fields.sort(
            key=lambda pair: (
                (pair[0].name in _ROLE_FIELDS)
                + 2 * (pair[0].name in _LABEL_FIELDS)
                + 4 * (pair[0].name in _STORED_FACT_FIELDS)
            )
        )
    return fields


def label_settings_as_written(settings: _L, *, verbose: bool) -> _L:
    """``settings`` with its label as one mode writes it: verbose text says every
    stored label and whether it is shown; terse text writes a label only when it
    is shown, and never says so."""
    if settings.label is None:
        return dataclasses.replace(settings, label_visible=None)
    if verbose:
        return settings
    shown = settings.label_visible is None or settings.label_visible
    return dataclasses.replace(
        settings, label=settings.label if shown else None, label_visible=None
    )


def _has_default(field: dataclasses.Field[Any]) -> bool:
    return (
        field.default is not dataclasses.MISSING
        or field.default_factory is not dataclasses.MISSING
    )


def _form_of(field: dataclasses.Field[Any]) -> SettingForm | None:
    """How ``field`` is written, when it declares a form."""
    return field.metadata.get("lvnet")


def _value_token(value: object, field: dataclasses.Field[Any]) -> str:
    """A setting's value as a §2.2 literal: ``True``/``False``, a number, a quoted
    string, a bare enum item, the form the field declares, or ``?`` for a value the
    file did not give."""
    if value is None:
        return _LVNET_UNWIRED
    form = _form_of(field)
    if form is SettingForm.POSITIONS:
        assert isinstance(value, tuple)
        return positions_text(value)
    if form is SettingForm.NAME:
        return quote_name(str(value))
    if form is SettingForm.UID:
        return f"#{value}"
    if form is SettingForm.CONFIGURATION:
        text = configuration_text(value)  # type: ignore[arg-type]
        return _LVNET_UNWIRED if text is None else text
    if form is not None:
        return str(value)
    return _plain_token(value)


def _plain_token(value: object) -> str:
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, tuple):
        return "[" + ", ".join(_plain_token(item) for item in value) + "]"
    if isinstance(value, bool | int | str):
        return lvnet_literal_token(value)
    raise TypeError(f"not a setting value: {value!r}")


def settings_items(settings: NodeSettings | None) -> list[tuple[str, str]]:
    """The ``(name, value token)`` of each setting that is not at its default, in
    field order."""
    if settings is None:
        return []
    return [
        (setting_name(f.name), _value_token(value, f))
        for f, value in _setting_fields(settings)
        if not (_has_default(f) and value == f.default)
    ]


def settings_group_text(items: list[str]) -> str:
    """`` with (a=x, b=y)`` for the ``name=value`` ``items``, or the empty string
    when there are none."""
    if not items:
        return ""
    return f"{_LVNET_SETTINGS_PREFIX}({_LVNET_SETTING_ITEM_SEP.join(items)})"


def lvnet_settings_group(settings: NodeSettings | None) -> str:
    """`` with (a=x, b=y)`` for the settings that are not at their default, in
    field order, or the empty string when there are none."""
    return settings_group_text(
        [
            f"{name}{_LVNET_SETTING_ASSIGN}{token}"
            for name, token in settings_items(settings)
        ]
    )


def settings_changes(
    before: NodeSettings | None, after: NodeSettings | None
) -> list[str]:
    """``name: old -> new`` for each setting whose value differs between two
    settings of one kind (a setting at its default shows as its value)."""
    old = dict(_all_tokens(before))
    return [
        f"{name}: {old[name]} -> {token}"
        for name, token in _all_tokens(after)
        if name in old and old[name] != token
    ]


def _all_tokens(settings: NodeSettings | None) -> list[tuple[str, str]]:
    if settings is None:
        return []
    return [
        (setting_name(f.name), _value_token(value, f))
        for f, value in _setting_fields(settings)
    ]


def _json_value(value: object, field: dataclasses.Field[Any]) -> object:
    """A setting's value as JSON holds it: an enum item as its text, a position list
    as a list of positions, an Express VI's configuration as its lvnet text."""
    form = _form_of(field)
    if form is SettingForm.CONFIGURATION:
        return None if value is None else _value_token(value, field)
    if isinstance(value, Enum):
        return value.value
    if form is SettingForm.POSITIONS and value is not None:
        return list(value)  # type: ignore[call-overload]
    return value


def settings_to_json(settings: NodeSettings | None) -> dict[str, Any]:
    """Every setting by its lvnet name, defaults included (``{}`` for a node
    with no settings); an enum item as its text."""
    if settings is None:
        return {}
    return {
        setting_name(f.name): _json_value(value, f)
        for f, value in _setting_fields(settings)
    }


def _trailing_group_start(text: str) -> int | None:
    """Index of the ``(`` that opens the parenthesised group ending ``text``
    (outside quotes, balanced, and preceded by `` with ``), or ``None``."""
    if not text.endswith(")"):
        return None
    depth = 0
    quote = ""
    i = len(text) - 1
    while i >= 0:
        ch = text[i]
        if ch in "\"'" and (not quote or ch == quote):
            backslashes = 0
            while i - 1 - backslashes >= 0 and text[i - 1 - backslashes] == "\\":
                backslashes += 1
            if backslashes % 2 == 0:
                quote = "" if quote else ch
        elif not quote:
            if ch == ")":
                depth += 1
            elif ch == "(":
                depth -= 1
                if depth == 0:
                    return i if text[:i].endswith(_LVNET_SETTINGS_PREFIX) else None
        i -= 1
    return None


def split_trailing_group(text: str) -> tuple[str, str] | None:
    """``text`` as ``(head, group text)`` when it ends in a parenthesised group
    after `` with ``, else ``None``. The group text excludes the parentheses."""
    start = _trailing_group_start(text)
    if start is None:
        return None
    return text[: start - len(_LVNET_SETTINGS_PREFIX)], text[start + 1 : -1]


def _group_items(group: str) -> list[tuple[str, str]] | None:
    """The ``(name, value text)`` items of a group when EVERY item has the
    ``name=value`` shape, else ``None``: only then is the group a settings slot."""
    parts = split_top_level(group, _LVNET_SETTING_ITEM_SEP)
    if not parts:
        return None
    items: list[tuple[str, str]] = []
    for part in parts:
        m = _SETTING_ITEM_RE.match(part)
        if m is None:
            return None
        items.append((m.group(1), m.group(2)))
    return items


def _leading_group_end(text: str, start: int) -> int | None:
    """Index of the ``)`` that closes the parenthesised group opening ``text`` at
    index ``start`` (outside quotes, balanced), or ``None``."""
    depth = 0
    quote = ""
    for i in range(start, len(text)):
        ch = text[i]
        if ch in "\"'" and (not quote or ch == quote):
            backslashes = 0
            while text[i - 1 - backslashes] == "\\" and i - 1 - backslashes > 0:
                backslashes += 1
            if backslashes % 2 == 0:
                quote = "" if quote else ch
        elif not quote:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return i
    return None


def read_leading_settings(
    cls: type[_S], text: str, where: str
) -> tuple[_S | None, str]:
    """``(settings, rest)`` of a text that opens `` with (<settings>)`` (a settings-
    shaped group after `` with ``), or ``(None, text)`` when it does not."""
    open_at = len(_LVNET_SETTINGS_PREFIX)
    if not text.startswith(f"{_LVNET_SETTINGS_PREFIX}("):
        return None, text
    end = _leading_group_end(text, open_at)
    if end is None:
        return None, text
    items = _group_items(text[open_at + 1 : end])
    if items is None:
        return None, text
    return read_settings(cls, items, where), text[end + 1 :]


def split_settings(text: str) -> tuple[str, list[tuple[str, str]] | None]:
    """A header text as ``(head, items)``: the text before its trailing settings
    slot and the slot's ``(name, value text)`` items, or ``(text, None)`` when it
    does not end in one."""
    split = split_trailing_group(text)
    if split is None:
        return text, None
    items = _group_items(split[1])
    if items is None:
        return text, None
    return split[0], items


def ends_in_settings_group(name: str) -> bool:
    """Whether ``name`` spelled bare would END in a settings-shaped group, so a
    reader would take that group for the header's settings; such a name is
    quoted."""
    return split_settings(name)[1] is not None


def _field_types(cls: type[Any]) -> dict[str, Any]:
    return typing.get_type_hints(cls)


def _bare_type(annotation: Any) -> Any:
    """``annotation`` without a ``| None`` part."""
    args = [a for a in typing.get_args(annotation) if a is not type(None)]
    return args[0] if len(args) == 1 else annotation


def _read_value(annotation: Any, field: dataclasses.Field[Any], text: str) -> Any:
    kind = _bare_type(annotation)
    nullable = type(None) in typing.get_args(annotation)
    if text == _LVNET_UNWIRED and nullable and field.default is not None:
        return None
    form = _form_of(field)
    if form is SettingForm.POSITIONS:
        try:
            return tuple(read_positions(text))
        except LvnetParseError:
            pass
    elif form is SettingForm.TYPE or form is SettingForm.HANDLE:
        if text:
            return text
    elif form is SettingForm.CONFIGURATION:
        if text:
            return read_configuration(text)
    elif form is SettingForm.NAME:
        if text.startswith("'") and scan_name(text, 0) == len(text):
            return unescape_name(text)
    elif form is SettingForm.UID:
        if scan_uid(text, 0) == len(text):
            return text[1:]
    elif typing.get_origin(kind) is tuple:
        if text.startswith("[") and text.endswith("]"):
            parts = split_top_level(text[1:-1], _LVNET_SETTING_ITEM_SEP)
            if all(_INT_RE.match(part) for part in parts):
                return tuple(int(part) for part in parts)
    elif kind is bool:
        if text in ("True", "False"):
            return text == "True"
    elif kind is int:
        if _INT_RE.match(text):
            return int(text)
    elif kind is str:
        if text.startswith('"') and scan_quoted_literal(text, 0) == len(text):
            return unescape_lvnet_string(text)
    elif isinstance(kind, type) and issubclass(kind, Enum):
        try:
            return kind(text)
        except ValueError:
            pass
    raise ValueError(text)


def read_settings(cls: type[_S], items: list[tuple[str, str]], where: str) -> _S:
    """Build a kind's settings dataclass from a header's ``(name, value text)``
    items. An unknown name, a repeated name, a value of the wrong type or a
    missing setting that has no default is an error naming the kind's allowed
    settings; ``where`` is the header line, for the message."""
    fields = {setting_name(f.name): f for f in dataclasses.fields(cls)}
    types = _field_types(cls)
    allowed = ", ".join(fields)
    values: dict[str, Any] = {}
    for name, text in items:
        field = fields.get(name)
        if field is None:
            raise LvnetParseError(
                f"{where}: unknown setting {name!r}; this header allows: {allowed}"
            )
        if field.name in values:
            raise LvnetParseError(
                f"{where}: setting {name!r} given twice; this header allows: {allowed}"
            )
        try:
            values[field.name] = _read_value(types[field.name], field, text)
        except ValueError:
            raise LvnetParseError(
                f"{where}: setting {name!r} cannot be {text!r}; this header allows: "
                f"{allowed}"
            ) from None
    try:
        return cls(**values)
    except TypeError:
        raise LvnetParseError(
            f"{where}: a required setting is missing; this header allows: {allowed}"
        ) from None


def settings_absent(cls: type[_S]) -> _S | None:
    """The settings of a header with no group: every setting at its default, or
    ``None`` when the kind has a setting without one."""
    try:
        return typing.cast(Callable[[], _S], cls)()
    except TypeError:
        return None


def read_header_settings(
    keyword: str, text: str, where: str
) -> tuple[str, NodeSettings | None]:
    """A header's text split into ``(head, settings)`` for the kind ``keyword``
    names: the text before the trailing ``(<settings>)`` group and the settings
    it holds, or ``(text, None)`` when the text ends in no such group."""
    head, items = split_settings(text)
    if items is None:
        return text, None
    return head, read_settings(LVNET_SETTINGS_BY_KEYWORD[keyword], items, where)


def read_trailing_settings(
    cls: type[_S], text: str, where: str
) -> tuple[str, _S | None]:
    """``text`` split into ``(head, settings)`` for the settings class ``cls``: the
    text before its trailing ``(<settings>)`` group and the settings it holds, or
    ``(text, None)`` when the text ends in no such group."""
    head, items = split_settings(text)
    if items is None:
        return text, None
    return head, read_settings(cls, items, where)


# ``hidden`` is left out: a hidden terminal has no source, so its group never
# follows a value, and a structure's terminal line has a ``hidden`` setting of its own.
_INLINE_CONSTANT_SETTING_NAMES = frozenset(
    setting_name(f.name)
    for f in dataclasses.fields(TerminalSettings)
    if f.name != "hidden"
)


def _inline_constant_group(text: str) -> tuple[str, str] | None:
    """``(head, group text)`` when ``text`` ends in a settings group of an inline
    constant (every item one of its settings), else ``None``."""
    split = split_trailing_group(text)
    if split is None:
        return None
    items = _group_items(split[1])
    if items is None or not all(n in _INLINE_CONSTANT_SETTING_NAMES for n, _ in items):
        return None
    return split


_INVERTED_ITEM = f"inverted{_LVNET_SETTING_ASSIGN}True"


def with_inverted(source: str) -> str:
    """``source`` marked as wired through the "Not" bubble: ``inverted=True`` is
    the first setting of the group it ends in, or a group of its own."""
    found = _inline_constant_group(source)
    if found is None:
        return f"{source}{settings_group_text([_INVERTED_ITEM])}"
    head, group = found
    return f"{head}{settings_group_text([_INVERTED_ITEM, group])}"


def settings_after_value(line: str) -> str:
    """A line written ``<left> with (<settings>) = <source>`` with the settings of the
    inline constant it holds, as ``<left> = <source> with (<settings>)``, the form the
    reader of a source takes; the other settings of the group stay in front of the
    `` = ``. Any other line as it is."""
    body = line
    at = find_top_level(body, _LVNET_DRIVER_OP, quotes="'\"")
    if at == -1:
        return line
    split = split_trailing_group(body[:at])
    items = _group_items(split[1]) if split is not None else None
    if split is None or items is None:
        return line
    moved = [
        f"{name}{_LVNET_SETTING_ASSIGN}{value}"
        for name, value in items
        if name in _INLINE_CONSTANT_SETTING_NAMES
    ]
    if not moved:
        return line
    kept = [
        f"{name}{_LVNET_SETTING_ASSIGN}{value}"
        for name, value in items
        if name not in _INLINE_CONSTANT_SETTING_NAMES
    ]
    value = body[at + len(_LVNET_DRIVER_OP) :]
    return (
        f"{split[0]}{settings_group_text(kept)}{_LVNET_DRIVER_OP}{value}"
        f"{settings_group_text(moved)}"
    )


def settings_before_operator(line: str) -> str:
    """The inverse of ``settings_after_value``: the settings of the inline constant a
    line ends with move in front of its `` = ``, where the spec puts a position's
    settings."""
    body = line
    at = find_top_level(body, _LVNET_DRIVER_OP, quotes="'\"")
    if at == -1:
        return line
    found = _inline_constant_group(body[at + len(_LVNET_DRIVER_OP) :])
    if found is None:
        return line
    value, group = found
    own = split_trailing_group(body[:at])
    if own is not None and _group_items(own[1]) is not None:
        merged = settings_group_text([own[1], group])
        return f"{own[0]}{merged}{_LVNET_DRIVER_OP}{value}"
    return f"{body[:at]}{settings_group_text([group])}{_LVNET_DRIVER_OP}{value}"


def validate_if_quoted(value: str, line_no: int) -> None:
    """A driver/default/constant VALUE token that (now, md §2.2/§10.3) looks
    like a quoted lvnet string literal must actually BE one, end to end --
    catches a truncated or malformed escape at parse time (loudly) instead
    of it silently surviving as opaque text into the rebuilt model.
    Every OTHER token shape (a net identifier, ``True``/``False``, a bare
    number) is untouched -- this only fires when the value's own first
    character is a literal-string open quote.
    """
    if not value.startswith('"'):
        return
    value = split_settings(value)[0] if value.endswith(")") else value
    end = scan_quoted_literal(value, 0)
    if end != len(value):
        raise LvnetParseError(
            f"line {line_no}: trailing text after closing quote in value "
            f"token: {value!r}"
        )
    unescape_lvnet_string(value)  # raises LvnetParseError if malformed
