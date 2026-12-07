"""lvnet text as a type (spec §10.2): ``Array{I32, dimensions=2}`` to an ``LVType``.

The reverse of ``lvnet_type_write``: every field the writer writes is filled
(kind, underlying type, reference kind, class, typedef identity and path, fields,
items with their numbers, dimensions, element, server class, measure flavor,
registration rows, Map value, event name, .NET type, unreadable reason). A named
type is read once from its ``types:`` entry and shared by every use of it.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from typing import TYPE_CHECKING

from ..dotnet_types import DotNetType
from ..lv_type_codes import unit_number_name
from ..measure_flavors import flavor_of
from ..models import (
    ClusterField,
    EnumValue,
    EventRegRow,
    FixedPointFormat,
    LVType,
    LVTypeKind,
    StructuredValue,
)
from ..parser.fixed_point import FIXED_POINT_TYPE_NAME
from ..physical_units import (
    BASE_UNITS_KEY,
    UNIT_KEY,
    read_undecoded_pairs,
    read_unit_text,
)
from ..refnum_kinds import (
    GENERIC_BINARY,
    GENERIC_TYPE_WORD,
    KIND_BY_TYPE_WORD,
    RefnumParts,
)
from ..refnum_tag import TAG_TYPE_NAME
from .construction import wire_view
from .lvnet_lex import (
    find_top_level,
    keyword_part,
    read_name,
    scan_type,
    split_top_level,
)
from .lvnet_named_types import control_view
from .lvnet_pane_type import FUNCTION_NAME, PANE_WORD, read_pane
from .lvnet_quoted import (
    LvnetParseError,
    scan_quoted_literal,
    unescape_lvnet_string,
)
from .lvnet_tag_text import (
    IO_NAME_KEY,
    IO_NAME_WORD,
    RECORD_KEYS,
    TYPE_NAME_KEY,
    read_io_name,
    read_record,
)
from .lvnet_type_write import (
    ARRAY_WORD,
    CLASS_WORD,
    CLUSTER_WORD,
    DIMENSION_SIZES_KEY,
    DIMENSIONS_KEY,
    DISABLED_ITEMS_KEY,
    ELEMENT_DEFAULT_KEY,
    ENUM_UNDERLYING_BY_REPRESENTATION,
    ENUM_WORD,
    ERROR_WORD,
    FIXED_POINT_SIGNED,
    FIXED_POINT_UNSIGNED,
    FIXED_POINT_WORD,
    INTEGER_WORD_LENGTH_KEY,
    MAP_KEY,
    MAP_VALUE,
    MAP_WORD,
    MEASURE_WORD,
    RING_WORD,
    SET_WORD,
    STRICT_PANE_KEY,
    STRICT_VALUE_KEY,
    SUB_ARRAY_NAME,
    SUB_ARRAY_WORD,
    TYPEDEF_WORD,
    UNDERLYING_BY_WORD,
    UNKNOWN,
    USER_EVENT_CODE,
    USER_EVENT_NAME,
    VARIABLE_SIZE,
    WORD_LENGTH_KEY,
)
from .lvnet_unknown import (
    CLASS_ID_KEY,
    REASON_KEY,
    read_number,
    read_unknown,
    read_unknown_event_type,
)
from .netlist_models import DependencyKind

_TYPE_QUOTES = "'\""
_POSITION_LABEL = re.compile(r"^@(\d+)$")
_TYPED_SEP = " : "


def _measure(flavor: str | None) -> LVType:
    return LVType(
        kind=LVTypeKind.PRIMITIVE,
        underlying_type=MEASURE_WORD,
        measure_flavor=flavor,
    )


def _primitive(underlying: str) -> LVType:
    return LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=underlying)


def _bare_pane() -> LVType:
    """``ConnectorPane`` with no braces: a Function type with no pane read."""
    return LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=FUNCTION_NAME)


def _split_record(parts: list[str]) -> tuple[dict[str, str], list[str]]:
    """The parts of a control's own record among ``parts`` (by keyword), and the
    other parts."""
    record: dict[str, str] = {}
    rest = []
    for part in parts:
        own = _split_pair(part)
        if own is not None and own[0] == IO_NAME_KEY:
            if IO_NAME_KEY in record:
                raise LvnetParseError(f"{IO_NAME_KEY} is written once: {parts!r}")
            record[IO_NAME_KEY] = own[1]
            continue
        pair = keyword_part(part)
        if pair is not None and pair[0] in RECORD_KEYS:
            if pair[0] in record:
                raise LvnetParseError(f"{pair[0]} is written once: {parts!r}")
            record[pair[0]] = pair[1]
        else:
            rest.append(part)
    return record, rest


def _read_item_names(text: str, part: str) -> list[str]:
    """The names of ``['<item>', …]``."""
    if not (text.startswith("[") and text.endswith("]")):
        raise LvnetParseError(f"expected [...] in {part!r}")
    return [read_name(item)[0] for item in split_top_level(text[1:-1], ",")]


def _keyword_parts(
    parts: list[str], keys: tuple[str, ...], text: str
) -> dict[str, str]:
    """The ``<keyword>=<value>`` parts of ``parts`` by keyword; each keyword of
    ``keys`` at most once, any other part refused."""
    named: dict[str, str] = {}
    for part in parts:
        pair = keyword_part(part)
        if pair is None or pair[0] not in keys or pair[0] in named:
            raise LvnetParseError(f"not a part of this type: {part!r} in {text!r}")
        named[pair[0]] = pair[1]
    return named


def _read_fixed_point(parts: list[str], text: str) -> LVType:
    """``FixedPoint{signed|unsigned, word-length=<bits>,
    integer-word-length=<bits>}``."""
    signs = {FIXED_POINT_SIGNED: True, FIXED_POINT_UNSIGNED: False}
    if not parts or parts[0].strip() not in signs:
        raise LvnetParseError(
            f"a fixed-point type is FixedPoint{{signed|unsigned, word-length=<bits>, "
            f"integer-word-length=<bits>}}: {text!r}"
        )
    named = _keyword_parts(parts[1:], (WORD_LENGTH_KEY, INTEGER_WORD_LENGTH_KEY), text)
    if len(named) != 2:
        raise LvnetParseError(
            f"a fixed-point type has word-length and integer-word-length: {text!r}"
        )
    try:
        word_bits = int(named[WORD_LENGTH_KEY])
        integer_bits = int(named[INTEGER_WORD_LENGTH_KEY])
    except ValueError:
        raise LvnetParseError(f"fixed-point bits are integers: {text!r}") from None
    return LVType(
        kind=LVTypeKind.PRIMITIVE,
        underlying_type=FIXED_POINT_TYPE_NAME,
        fixed_point=FixedPointFormat(signs[parts[0].strip()], word_bits, integer_bits),
    )


def _read_unit_number(word: str, parts: list[str], text: str) -> LVType:
    """``DBL{unit="m"}``, ``DBL{unit=?(base-units=[5^1])}`` or ``DBL{unit=?}``: a
    number with units."""
    unit_name = unit_number_name(UNDERLYING_BY_WORD[word])
    named = _keyword_parts(parts, (UNIT_KEY,), text)
    if unit_name is None or len(parts) != 1 or UNIT_KEY not in named:
        raise LvnetParseError(f"not a type: {text!r}")
    shown = named[UNIT_KEY]
    unit: tuple[tuple[int, int], ...] | None
    if shown == UNKNOWN:
        unit = None
    elif shown.startswith(UNKNOWN):
        pairs = read_unknown(shown, BASE_UNITS_KEY)
        if pairs is None:
            raise LvnetParseError(f"not a unit: {shown!r} in {text!r}")
        try:
            unit = read_undecoded_pairs(pairs)
        except ValueError as error:
            raise LvnetParseError(f"{error} in {text!r}") from None
    else:
        if not (shown.startswith('"') and scan_quoted_literal(shown, 0) == len(shown)):
            raise LvnetParseError(f"a unit is a quoted text: {text!r}")
        try:
            unit = read_unit_text(unescape_lvnet_string(shown))
        except ValueError as error:
            raise LvnetParseError(f"{error} in {text!r}") from None
    return LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=unit_name, unit=unit)


def _read_dimension_sizes(text: str, dims: int | None) -> tuple[int | None, ...]:
    """``[1024, variable]``: one length or ``variable`` per dimension."""
    if not (text.startswith("[") and text.endswith("]")) or dims is None:
        raise LvnetParseError(f"dimension-sizes need [..] and dimensions: {text!r}")
    items = split_top_level(text[1:-1], ",")
    try:
        sizes = tuple(None if i == VARIABLE_SIZE else int(i) for i in items)
    except ValueError:
        raise LvnetParseError(f"a dimension size is a number: {text!r}") from None
    if len(sizes) != dims:
        raise LvnetParseError(f"dimension-sizes need {dims} items: {text!r}")
    return sizes


def _error_cluster() -> LVType:
    fields = [
        ClusterField("status", _primitive("Boolean")),
        ClusterField("code", _primitive("NumInt32")),
        ClusterField("source", _primitive("String")),
    ]
    return LVType(kind=LVTypeKind.CLUSTER, underlying_type="Cluster", fields=fields)


def _split_pair(part: str) -> tuple[str, str] | None:
    """``(before, after)`` of a part's first top-level `` : ``, None without one."""
    at = find_top_level(part, _TYPED_SEP, quotes=_TYPE_QUOTES)
    if at == -1:
        return None
    return part[:at].strip(), part[at + len(_TYPED_SEP) :].strip()


if TYPE_CHECKING:
    from .lvnet_uses_block import ParsedDependency


def typedef_paths(uses: Iterable[ParsedDependency]) -> dict[str, str]:
    """The stored path of each typedef a ``uses:`` block lists, by identity: the
    only place a typedef's path is written."""
    return {
        d.qualified: d.path
        for d in uses
        if d.kind == DependencyKind.TYPEDEF.lvnet_word and d.path is not None
    }


class TypeTable:
    """The named types of one lvnet document, and the reader of its types.

    ``entries`` maps a typedef identity to its ``types:`` definition text;
    ``paths`` maps it to the stored path of its ``uses:`` entry (a typedef the
    file records no link for has none)."""

    def __init__(
        self,
        entries: Mapping[str, str] | None = None,
        read_value: Callable[[str, LVType | None], StructuredValue] | None = None,
        paths: Mapping[str, str] | None = None,
    ):
        self._entries = dict(entries or {})
        self._paths = dict(paths or {})
        self._read_value = read_value
        self._named: dict[str, LVType] = {}

    def read(self, text: str) -> LVType | None:
        """The type ``text`` writes; None for ``?``."""
        text = text.strip()
        end = scan_type(text)
        if end != len(text):
            raise LvnetParseError(f"text after a type: {text!r}")
        return self._read(text)

    def read_wire(self, text: str) -> LVType | None:
        """The type a wire carries at a position that ``text`` writes (spec §10.2):
        a ring is its number and a reference has no record of its control."""
        read = self.read(text)
        return None if read is None else wire_view(read)

    def control_view(self, wire: LVType | None) -> LVType | None:
        """The type of a control or constant at a position whose wire type is
        ``wire``: each typedef in it replaced by its ``types:`` entry when it is the
        entry's wire view (spec §10.2)."""
        if wire is None:
            return None
        return control_view(
            wire, lambda i: self._named_type(i) if i in self._entries else None
        )

    def _read(self, text: str) -> LVType | None:
        if text.startswith("'"):
            name, _ = read_name(text)
            definition = self._entries.get(name)
            if definition is not None:
                return self.read(definition)
            raise LvnetParseError(f"a name no types: entry defines: {text!r}")
        if text.startswith(UNKNOWN):
            return self._read_unknown(text)
        brace = text.find("{")
        word = text if brace == -1 else text[:brace]
        parts = [] if brace == -1 else split_top_level(text[brace + 1 : -1], ",")
        return self._read_word(word, parts, text)

    def _read_unknown(self, text: str) -> LVType | None:
        if text == UNKNOWN:
            return None
        reason = read_unknown(text, REASON_KEY)
        if reason is not None:
            return LVType(
                kind=LVTypeKind.PRIMITIVE, unreadable=unescape_lvnet_string(reason)
            )
        raise LvnetParseError(f"not a type: {text!r}")

    def _part(self, text: str) -> LVType | None:
        return self.read(text)

    def _read_word(self, word: str, parts: list[str], text: str) -> LVType | None:
        if word in UNDERLYING_BY_WORD and not parts:
            return _primitive(UNDERLYING_BY_WORD[word])
        if (
            word in UNDERLYING_BY_WORD
            and unit_number_name(UNDERLYING_BY_WORD[word]) is not None
        ):
            return _read_unit_number(word, parts, text)
        if word == PANE_WORD:
            made = read_pane(parts, self._part) if "{" in text else _bare_pane()
            return made
        if word == MEASURE_WORD:
            return _measure(parts[0] if parts else None)
        if word == FIXED_POINT_WORD:
            return _read_fixed_point(parts, text)
        if word == ERROR_WORD and not parts:
            return _error_cluster()
        if word in (ARRAY_WORD, SUB_ARRAY_WORD):
            array = self._read_array(parts, text)
            if word == SUB_ARRAY_WORD:
                array.underlying_type = SUB_ARRAY_NAME
            return array
        if word == CLUSTER_WORD:
            return self._read_cluster(parts)
        if word in (ENUM_WORD, RING_WORD):
            return self._read_items(word == ENUM_WORD, parts)
        if word == SET_WORD and len(parts) == 1:
            return LVType(
                kind=LVTypeKind.PRIMITIVE,
                underlying_type="Set",
                element_type=self._part(parts[0]),
            )
        if word == MAP_WORD and len(parts) == 2:
            return self._read_map(parts, text)
        if word == TYPEDEF_WORD and len(parts) == 1:
            pair = _split_pair(parts[0])
            if pair is not None:
                return self._written_named_type(*pair)
            return self._named_type(read_name(parts[0])[0])
        if word == CLASS_WORD and len(parts) == 1:
            return LVType(
                kind=LVTypeKind.PRIMITIVE,
                underlying_type="Refnum",
                ref_type="UDClassInst",
                classname=read_name(parts[0])[0],
            )
        kind = KIND_BY_TYPE_WORD.get(word)
        if word == GENERIC_TYPE_WORD or kind is not None:
            record, rest = _split_record(parts)
            made = (
                self._read_generic_refnum(rest)
                if kind is None
                else self._read_refnum(word, rest)
            )
            if (
                kind is not None
                and kind.parts == RefnumParts.EVENT_ROWS
                and not rest
                and "{" in text
            ):
                made.event_rows = ()
            if record:
                made.refnum_tag = read_record(record, made.io_name_code)
            return made
        if word == IO_NAME_WORD:
            code, ident = read_io_name(parts)
            return LVType(
                kind=LVTypeKind.PRIMITIVE,
                underlying_type=TAG_TYPE_NAME,
                tag_code=code,
                tag_ident=ident,
            )
        flavor = self._measure_flavor(word, parts)
        if flavor is not None:
            return _measure(flavor)
        raise LvnetParseError(f"not a type word: {word!r} in {text!r}")

    def _measure_flavor(self, word: str, parts: list[str]) -> str | None:
        """The flavor a type word and its sample type name (None: not a flavor)."""
        sample: str | None = None
        if parts:
            if len(parts) != 1 or parts[0] not in UNDERLYING_BY_WORD:
                return None
            sample = UNDERLYING_BY_WORD[parts[0]]
        return flavor_of(word, sample)

    def _named_type(self, identity: str) -> LVType:
        known = self._named.get(identity)
        if known is not None:
            return known
        shell = LVType(kind=LVTypeKind.PRIMITIVE, typedef_name=identity)
        self._named[identity] = shell
        definition = self._entries.get(identity)
        if definition is None:
            shell.typedef_path = self._paths.get(identity)
            return shell
        body = self.read(definition)
        if body is not None:
            shell.__dict__.update(body.__dict__)
        shell.typedef_name = identity
        shell.typedef_path = self._paths.get(identity)
        return shell

    def _written_named_type(self, label: str, definition: str) -> LVType:
        """A named type written with its own definition, which need not be the
        one the ``types:`` entry of that name holds."""
        identity = read_name(label)[0]
        body = self.read(definition)
        if body is None:
            raise LvnetParseError(f"a named type needs a definition: {definition!r}")
        written = LVType(**body.__dict__)
        written.typedef_name = identity
        written.typedef_path = self._paths.get(identity)
        return written

    def _read_array(self, parts: list[str], text: str) -> LVType:
        if not parts:
            raise LvnetParseError(f"an array has an element type: {text!r}")
        named = _keyword_parts(
            parts[1:], (DIMENSIONS_KEY, DIMENSION_SIZES_KEY, ELEMENT_DEFAULT_KEY), text
        )
        dims: int | None = 1
        if DIMENSIONS_KEY in named:
            shown = named[DIMENSIONS_KEY]
            try:
                dims = None if shown == UNKNOWN else int(shown)
            except ValueError:
                raise LvnetParseError(f"dimensions is a number: {text!r}") from None
        if DIMENSION_SIZES_KEY in named:
            sizes = _read_dimension_sizes(named[DIMENSION_SIZES_KEY], dims)
        else:
            sizes = None if dims is None else (None,) * dims
        element = self._part(parts[0])
        element_default = None
        if ELEMENT_DEFAULT_KEY in named:
            if self._read_value is None:
                raise LvnetParseError(
                    f"an array's element default needs a value reader: {text!r}"
                )
            element_default = self._read_value(named[ELEMENT_DEFAULT_KEY], element)
        return LVType(
            kind=LVTypeKind.ARRAY,
            underlying_type="Array",
            element_type=element,
            dimensions=dims,
            dimension_sizes=sizes,
            element_default=element_default,
        )

    def _read_map(self, parts: list[str], text: str) -> LVType:
        """``Map{key : <type>, value : <type>}``."""
        pairs = [_split_pair(part) for part in parts]
        key, value = pairs
        if key is None or value is None or (key[0], value[0]) != (MAP_KEY, MAP_VALUE):
            raise LvnetParseError(
                f"a map is Map{{key : <type>, value : <type>}}: {text!r}"
            )
        return LVType(
            kind=LVTypeKind.PRIMITIVE,
            underlying_type="Map",
            element_type=self._part(key[1]),
            value_type=self._part(value[1]),
        )

    def _read_cluster(self, parts: list[str]) -> LVType:
        if parts == [UNKNOWN]:
            fields = None
        else:
            fields = [self._read_field(part) for part in parts]
        return LVType(kind=LVTypeKind.CLUSTER, underlying_type="Cluster", fields=fields)

    def _read_field(self, part: str) -> ClusterField:
        pair = _split_pair(part)
        if pair is None:
            raise LvnetParseError(f"a cluster field is `<name> : <type>`: {part!r}")
        label, type_text = pair
        field_type = self._part(type_text)
        position = _POSITION_LABEL.match(label)
        if position is not None:
            return ClusterField(f"field_{position.group(1)}", field_type, False)
        return ClusterField(read_name(label)[0], field_type)

    def _read_items(self, is_enum: bool, parts: list[str]) -> LVType:
        kind = LVTypeKind.ENUM if is_enum else LVTypeKind.RING
        if parts == [UNKNOWN] or not parts:
            return LVType(kind=kind)
        rep = parts[0]
        underlying: str | None
        if rep == UNKNOWN:
            underlying = None
        elif rep.startswith("'"):
            underlying = read_name(rep)[0]
        elif is_enum:
            underlying = ENUM_UNDERLYING_BY_REPRESENTATION.get(rep)
        else:
            underlying = UNDERLYING_BY_WORD.get(rep)
        if rep != UNKNOWN and not underlying:
            raise LvnetParseError(f"not a representation: {rep!r}")
        values: dict[str, EnumValue] = {}
        disabled: set[str] = set()
        items = []
        for item in [] if parts[1:] == [UNKNOWN] else parts[1:]:
            pair = keyword_part(item)
            if pair is not None and pair[0] == DISABLED_ITEMS_KEY:
                disabled = set(_read_item_names(pair[1], item))
            else:
                items.append(item)
        for position, item in enumerate(items):
            name, end = read_name(item)
            rest = item[end:]
            number = int(rest[1:]) if rest.startswith("=") else position
            values[name] = EnumValue(value=number, disabled=name in disabled)
        known = parts[1:] != [UNKNOWN]
        return LVType(
            kind=kind, underlying_type=underlying, values=values if known else None
        )

    def _read_generic_refnum(self, parts: list[str]) -> LVType:
        ref_type = GENERIC_BINARY
        element = None
        if parts:
            ref_type = read_name(parts[0])[0]
        if len(parts) == 2:
            element = self._part(parts[1])
        elif len(parts) > 2:
            raise LvnetParseError(f"a reference is a kind and a type: {parts!r}")
        return LVType(
            kind=LVTypeKind.PRIMITIVE,
            underlying_type="Refnum",
            ref_type=ref_type,
            element_type=element,
        )

    def _read_refnum(self, word: str, parts: list[str]) -> LVType:
        kind = KIND_BY_TYPE_WORD[word]
        made = LVType(
            kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum", ref_type=kind.binary
        )
        if not parts:
            return made
        first = parts[0]
        if kind.parts == RefnumParts.DRIVER:
            self._read_driver_parts(made, parts)
        elif kind.parts == RefnumParts.CLASS:
            class_id = read_number(first, CLASS_ID_KEY)
            if class_id is not None:
                made.class_id = class_id
            elif first != UNKNOWN:
                made.server_class = first
            for part in parts[1:]:
                pair = _split_pair(part)
                if (
                    pair is None
                    or pair[0] not in (STRICT_VALUE_KEY, STRICT_PANE_KEY)
                    or made.element_type is not None
                ):
                    raise LvnetParseError(
                        f"a strict reference is `{STRICT_VALUE_KEY} : <type>` or "
                        f"`{STRICT_PANE_KEY} : <type>`: {part!r}"
                    )
                made.element_type = self._part(pair[1])
        elif kind.parts == RefnumParts.DOTNET and first.startswith("'"):
            made.dotnet_type = DotNetType.from_qualified(read_name(first)[0])
        elif kind.parts == RefnumParts.EVENT_NAME:
            pair = _split_pair(first)
            if pair is not None and pair[0].startswith("'"):
                made.user_event_name = read_name(pair[0])[0]
                made.element_type = self._part(pair[1])
            else:
                made.element_type = self._part(first)
        elif kind.parts == RefnumParts.EVENT_ROWS:
            rows = tuple(self._read_row(part) for part in parts)
            made.event_rows = rows
            if len(rows) == 1:
                made.element_type = rows[0].type
        else:
            made.element_type = self._part(first)
        return made

    def _read_driver_parts(self, made: LVType, parts: list[str]) -> None:
        """The braces of a driver reference: its stored class (a quoted name), its
        I/O name type and ``type-name=``, each at most once."""
        for part in parts:
            pair = keyword_part(part)
            if pair is not None and pair[0] == TYPE_NAME_KEY:
                found = ("library", made.ref_type_name)
                made.ref_type_name = read_name(pair[1])[0]
            elif pair is not None:
                raise LvnetParseError(f"not a part of a reference: {part!r}")
            elif part.startswith("'"):
                found = ("class", made.ref_ident)
                made.ref_ident = read_name(part)[0]
            else:
                found = ("I/O name type", made.element_type)
                made.element_type = self._part(part)
            if found[1] is not None:
                raise LvnetParseError(f"a reference has one {found[0]}: {parts!r}")

    def _read_row(self, part: str) -> EventRegRow:
        pair = _split_pair(part)
        if pair is None:
            raise LvnetParseError(
                f"a registration row is `<row> <event> : <type>`: {part!r}"
            )
        head, type_text = pair
        if head.startswith("'"):
            name, end = read_name(head)
            event = head[end:].strip()
            row_name: str | None = name
        else:
            label, _, event = head.partition(" ")
            if not _POSITION_LABEL.match(label):
                raise LvnetParseError(f"not a registration row: {part!r}")
            row_name = None
        return EventRegRow(row_name, self._event_code(event), self._part(type_text))

    @staticmethod
    def _event_code(text: str) -> int | None:
        if text == UNKNOWN:
            return None
        if text.startswith("'") and read_name(text)[0] == USER_EVENT_NAME:
            return USER_EVENT_CODE
        code = read_unknown_event_type(text)
        if code is None:
            raise LvnetParseError(f"not an event: {text!r}")
        return code
