"""Shared pipeline models — used by parser, graph, and codegen layers.

Two groups of types:
- Primitive / wiring types (dataclasses): LVType, EnumValue, ClusterField
- Flow types (Pydantic BaseModel): Terminal hierarchy, Tunnel, PropertyDef,
  Frame hierarchy

The Frame hierarchy (CaseFrame/SequenceFrame/EventFrame) lives here because
the parser constructs these instances directly, so they must live in a
parser-names module — not inside graph/. Frame metadata (selector
values, ranges, …) is a pure projection out of the graph; a frame's actual
contents are read from ``InMemoryVIGraph.child_nodes``/``top_level_nodes``,
never stored on the Frame itself — graph/models.py's ``GraphNode``
subclasses are the single source of truth for node structure.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, replace
from enum import IntEnum, StrEnum
from typing import Any, Literal, TypeAlias, Union

import hightime
from pydantic import BaseModel

from .control_classes import vi_server_class
from .conversion_gap import ConversionGap
from .dotnet_types import DotNetType
from .dynamic_data import DYNAMIC_DATA_ANNOTATION, DYNAMIC_DATA_FLAVOR
from .event_source import EventSourceKind, event_source_kind
from .key_binding import KeyBinding
from .lv_type_codes import (
    BOOLEAN_TYPE_NAMES,
    COMPLEX_TYPE_NAMES,
    REAL_FLOAT_TYPE_NAMES,
    STRING_TYPE_NAMES,
    is_boolean_type_name,
    is_int32_type_name,
    is_string_type_name,
    is_unit_number_name,
    plain_number_name,
)
from .measure_flavors import flavor_type_word
from .physical_units import unit_part_text
from .picture_records import PictureData
from .refnum_kinds import (
    REFNUM_WORD,
    ServerClass,  # noqa: F401  (the two classes lvkit acts on, read by callers)
    refnum_head,
    refnum_kind_words,
)
from .refnum_tag import TAG_TYPE_NAME, RefnumTag
from .string_literal import quote_string
from .timestamp_value import TIMESTAMP_FLAVOR, timestamp_value_text
from .type_names import derive_python_name, is_enum_member_name

# Type alias for scalar constant/default values
ScalarValue = str | int | float | bool | None

# ============================================================
# Shared types (used by both graph and codegen layers)
# ============================================================


@dataclass(frozen=True)
class ValuesNotKept:
    """An array value too large to keep: it was read to its end, so its extent in
    the file is exact, but none of its elements are stored. ``element_count`` is
    the product of ``dimension_sizes`` (one size per array dimension, slowest-varying
    first)."""

    element_count: int
    dimension_sizes: tuple[int, ...]
    # The elements exactly as the VI stores them (row-major, each flattened
    # big-endian), and their type: what a data file written for the array holds.
    # Empty / None when the extent was read from a type this does not slice.
    element_bytes: bytes = field(default=b"", repr=False, compare=False)
    element_type: LVType | None = field(default=None, repr=False, compare=False)

    def __str__(self) -> str:
        return f"<{self.element_count} elements, values not kept>"

    def reason(self) -> str:
        shape = " x ".join(str(size) for size in self.dimension_sizes)
        return (
            f"an array of {self.element_count} elements ({shape}) whose values "
            "are not kept"
        )


@dataclass(frozen=True)
class ComplexValue:
    """A decoded complex number: its two components as text (``real`` first), each
    the shortest decimal that reads back to the stored number. ``str`` is the
    Python literal of the pair (``(1+2j)``), the display text every scalar value
    has."""

    real: str
    imag: str

    def __str__(self) -> str:
        return str(complex(float(self.real), float(self.imag)))


@dataclass(frozen=True)
class EmptyArray:
    """A multi-dimensional array with no elements whose dimension sizes are not
    all zero (a 0 x 3 array holds nothing but is not a 3 x 0 array):
    ``dimension_sizes`` are the sizes the value stores, slowest-varying first."""

    dimension_sizes: tuple[int, ...]

    def __str__(self) -> str:
        return "[]"


@dataclass(frozen=True)
class UndecodedPicture:
    """A Picture value whose stored drawing does not read as records (their
    lengths do not end where the Picture's stored length does). The drawing is
    read past (its length is stored) but not turned into a value."""

    byte_count: int

    def __str__(self) -> str:
        return f"<Picture, {self.byte_count} bytes of drawing not decoded>"

    def reason(self) -> str:
        return (
            f"a Picture of {self.byte_count} bytes whose records do not add up "
            "to its stored length"
        )


@dataclass(frozen=True)
class UnreadPrivateData:
    """A class object that holds private data this could not read: its class is
    not loaded, or its stored levels do not match the class's. ``class_name`` is
    the class's file name."""

    class_name: str

    def __str__(self) -> str:
        return f"{self.class_name}(private data not read)"

    def reason(self) -> str:
        return f"an object of {self.class_name} whose private data is not read"


@dataclass(frozen=True)
class ValueNotStored:
    """A constant whose value is not in the block diagram: the VI keeps it in its
    default data (DFDS), which this does not decode yet. ``detail`` says which part
    of the default data is not read, when it is known."""

    detail: str | None = None

    def __str__(self) -> str:
        return "<value stored in the VI's default data, not decoded>"

    def reason(self) -> str:
        reason = (
            "a value the VI stores in its default data (DFDS), which lvkit does "
            "not decode yet"
        )
        return f"{reason} ({self.detail})" if self.detail else reason


@dataclass(frozen=True)
class UnreadPath:
    """A saved path whose recorded path type is none of absolute, relative or Not
    a Path, so its components cannot be told apart from a path's."""

    path_type: int

    def __str__(self) -> str:
        return f"<Path of unknown type {self.path_type}>"

    def reason(self) -> str:
        return f"a path of unknown type {self.path_type}"


@dataclass(frozen=True)
class UnreadFixedPoint:
    """A fixed-point value whose stored number cannot be told apart from another
    reading of its bytes (it is outside the range its type holds), so it is read
    past but not turned into a number. ``detail`` says why."""

    detail: str

    def __str__(self) -> str:
        return f"<fixed-point value not decoded: {self.detail}>"

    def reason(self) -> str:
        return f"a fixed-point value that is not decoded ({self.detail})"


UnwritableValue = (
    ValuesNotKept
    | UndecodedPicture
    | PictureData
    | UnreadPrivateData
    | ValueNotStored
    | UnreadPath
    | UnreadFixedPoint
)


@dataclass(frozen=True)
class VariantData:
    """A decoded Variant: ``value_type`` is the type of the value it holds (None
    for the empty Variant, which holds none) and ``value`` that value's decoded
    form (see ``parser.vi._decode_element``); ``attributes`` are the attributes it
    carries, by name in stored order, each another decoded Variant. An empty
    Variant (no value) with attributes is LabVIEW's lookup table."""

    value_type: LVType | None
    value: object
    attributes: tuple[tuple[str, VariantData], ...] = ()


@dataclass(frozen=True)
class SavedTag:
    """A tag a VI, a library or a class saves with its file: its ``name`` and its
    ``value``, the Variant the Tag methods of the VI Server read and write. A value
    lvkit does not decode has no ``value``, and ``undecoded`` says why (the tag is
    still listed, and reading it at run time is an error naming it)."""

    name: str
    value: VariantData | None
    undecoded: str | None = None

    def type_text(self) -> str | None:
        """The type of the value the tag holds, None for an empty Variant or a
        value that is not decoded."""
        held = self.value.value_type if self.value is not None else None
        return held.type_descriptor() if held is not None else None

    def value_text(self) -> str | None:
        """The value as the views show it (a string as its quoted literal), None
        for a value that is not decoded."""
        if self.value is None:
            return None
        shown = plain_structured(self.value)
        return shown if isinstance(shown, str) else str(shown)


@dataclass(frozen=True)
class UndecodedValue:
    """A part of a value that is not decoded, with the reason a view shows: what
    ``reason()`` of each class of ``_UNWRITABLE_TYPES`` says."""

    reason: str



@dataclass(frozen=True)
class UntypedValue:
    """The lvnet text of a value read at a position that declares no type (a case
    selector, a loop wire, a variable write): the text is all there is to hold, and
    a view writes it back as it is."""

    text: str


# A decoded value as the model holds it: the text of a scalar (``_decode_element``;
# a class object is the text of its class), a cluster by field name, an array as
# lists nested one level per dimension, and the value classes of this module.
StructuredValue: TypeAlias = Union[  # noqa: UP007 -- a recursive alias
    str,
    None,
    ComplexValue,
    EmptyArray,
    hightime.datetime,
    VariantData,
    PictureData,
    UndecodedValue,
    UntypedValue,
    list["StructuredValue"],
    dict[str, "StructuredValue"],
]


def undecoded_parts_as_values(value: object) -> object:
    """``value`` with every part that is not decoded (an array too large to keep,
    a Picture whose records do not read, a path of unknown type, ...) replaced by an
    ``UndecodedValue`` of the reason it gives, in clusters, arrays and Variants. A
    Picture that reads as records stays ``PictureData``."""
    if isinstance(value, _UNWRITABLE_TYPES):
        return UndecodedValue(value.reason())
    if isinstance(value, dict):
        return {k: undecoded_parts_as_values(v) for k, v in value.items()}
    if isinstance(value, list):
        return [undecoded_parts_as_values(v) for v in value]
    if isinstance(value, VariantData):
        return _variant_with_values(value)
    return value


def _variant_with_values(variant: VariantData) -> VariantData:
    return replace(
        variant,
        value=undecoded_parts_as_values(variant.value),
        attributes=tuple(
            (name, _variant_with_values(attribute))
            for name, attribute in variant.attributes
        ),
    )


def plain_structured(value: object) -> object:
    """``value`` as a front-panel default shows it: a Variant with attributes is
    its lvnet text (``variant_text``), an empty one is ``Variant()`` and
    any other is the value it holds; arrays and clusters are read the same way
    inside; a timestamp is its display text."""
    if isinstance(value, hightime.datetime):
        return timestamp_value_text(value)
    if isinstance(value, VariantData):
        if value.attributes:
            # Imported here: ``graph`` imports this module.
            from .graph.lvnet_value_special import variant_text
            from .graph.lvnet_value_write import value_text

            return variant_text(value, value_text)
        if value.value_type is None:
            return "Variant()"
        return plain_structured(value.value)
    if isinstance(value, dict):
        return {key: plain_structured(item) for key, item in value.items()}
    if isinstance(value, list):
        return [plain_structured(item) for item in value]
    return value


_UNWRITABLE_TYPES = (
    ValuesNotKept,
    UndecodedPicture,
    UnreadPrivateData,
    ValueNotStored,
    UnreadPath,
    UnreadFixedPoint,
)


def find_unwritable(
    value: object, *, writes_pictures: bool = False
) -> UnwritableValue | None:
    """The first part of a decoded value (an array's elements, a cluster's fields,
    recursively) that holds no value code generation could write, else None.
    ``writes_pictures`` is true for a diagram constant, which is written as an
    image when its drawing is decoded; a control's saved default holding a
    drawn Picture is never written."""
    if isinstance(value, _UNWRITABLE_TYPES):
        return value
    if isinstance(value, PictureData):
        return None if writes_pictures and value.undecoded() is None else value
    if isinstance(value, VariantData):
        return find_unwritable(value.value, writes_pictures=writes_pictures)
    if isinstance(value, dict):
        children: Iterable[object] = value.values()
    elif isinstance(value, list):
        children = value
    else:
        return None
    for child in children:
        found = find_unwritable(child, writes_pictures=writes_pictures)
        if found is not None:
            return found
    return None


class LVTypeKind(StrEnum):
    """The family of a resolved ``LVType`` — its top-level discriminator.

    A CLOSED set: every ``LVType`` is built with one of these (an unrecognized
    LabVIEW type name collapses to ``PRIMITIVE`` in ``parser.type_mapping``); there
    is no "unknown" kind. A ``StrEnum``, so a member IS
    its string and compares equal to a raw ``"primitive"`` literal drop-in — the
    ~40 construction sites and the comparisons all keep working.
    """

    PRIMITIVE = "primitive"
    ENUM = "enum"
    CLUSTER = "cluster"
    ARRAY = "array"
    RING = "ring"
    TYPEDEF_REF = "typedef_ref"
    CLASS = "class"


class VIKind(IntEnum):
    """What kind of file a VI-format file is, from the 2-byte code in the
    ``LVSR`` Instrument record (``<Instrument Type>``).

    ``IntEnum`` so a member equals the raw code read from the binary. The stored
    numbering is NOT the numbering of NI's documented VI Type property. Each code
    below was verified on the sample corpus (4,737 files, LabVIEW 9-25) by an
    independent structural test, in both directions:

    - 2: ordinary VI (4,031 files).
    - 4: global VI (12 files) -- the VI a global variable is saved as.
    - 6: control (635 files) -- every ``.ctl``: custom control, type definition
      and strict type definition alike.
    - 11: polymorphic VI (59 files).

    Any other code is not a member; see ``vi_kind_label``.
    """

    ORDINARY = 2
    GLOBAL = 4
    CONTROL = 6
    POLYMORPHIC = 11

    @property
    def label(self) -> str:
        """The kind in LabVIEW's words."""
        return _VI_KIND_LABELS[self]


_VI_KIND_LABELS: dict[VIKind, str] = {
    VIKind.ORDINARY: "VI",
    VIKind.GLOBAL: "Global VI",
    VIKind.CONTROL: "Control",
    VIKind.POLYMORPHIC: "Polymorphic VI",
}


def vi_kind_label(code: int) -> str:
    """Display text for a stored VI-kind code: the kind's LabVIEW name, or
    ``unknown (code N)`` for a code that is not a ``VIKind`` member."""
    try:
        return VIKind(code).label
    except ValueError:
        return f"unknown (code {code})"


class SharedVariableKind(StrEnum):
    """How a Shared Variable is published, as the variable type string the VI's
    block-diagram link table records for it (``Global`` is LabVIEW's recorded name
    for a single-process variable). A ``StrEnum``, so a member equals the recorded
    string it was read from."""

    SINGLE_PROCESS = "Global"
    NETWORK = "Network"

    @property
    def label(self) -> str:
        """The kind in LabVIEW's words."""
        return _SHARED_VARIABLE_KIND_LABELS[self]


_SHARED_VARIABLE_KIND_LABELS: dict[SharedVariableKind, str] = {
    SharedVariableKind.SINGLE_PROCESS: "Single Process",
    SharedVariableKind.NETWORK: "Network-Published",
}


# The name a module spells a named type's class as -- its own, or an alias when
# two classes of one module derive the same name -- or None when the module has
# no class to import for the type.
TypeNamer = Callable[["LVType"], str | None]


@dataclass(frozen=True)
class PaneSlot:
    """One used terminal of a connector pane: its slot ``index``, whether it is an
    output, the type of the value it carries and, when its descriptor is labelled,
    the terminal's ``name``; ``dynamic_dispatch`` for a Dynamic Dispatch terminal
    (the pane is a dynamic-dispatch member VI's); ``follows`` the slot indexes of
    this pane the slot's ``ThrallSources`` lists, in file order (the type of this
    slot follows the types of those slots)."""

    index: int
    is_output: bool
    type: LVType
    name: str | None = None
    dynamic_dispatch: bool = False
    follows: tuple[int, ...] = ()
    # The slot's wiring rule as ``ParsedWiringRule`` numbers it (1 required,
    # 2 recommended, 3 optional, 4 Dynamic Dispatch), from the slot's stored
    # flags.
    wiring_rule: int = 2


@dataclass(frozen=True)
class EventRegRow:
    """One row of an Event Registration refnum type: the label of the event the
    row registers (a User Event row carries the user event refnum's label) and the
    event's type code as the file stores it (1000 for a User Event)."""

    name: str | None
    event_type: int | None
    # The row's type: a User Event refnum, an array of them, a cluster holding more
    # rows, or another kind of reference (a control). None when it was not read.
    type: LVType | None = field(default=None, compare=False, repr=False)


# The bits of a Python float's significand (an IEEE binary64).
FLOAT_SIGNIFICAND_BITS = 53

# The stored type name of a connector pane (a VI's interface).
FUNCTION_TYPE_NAME = "Function"
# NI's name for a VI reference that carries a connector pane.
STRICT_VI_REFNUM_PREFIX = "strictly typed "


@dataclass(frozen=True)
class FixedPointFormat:
    """The format of a fixed-point number: whether it is signed, its word length
    in bits and its integer word length (the bits left of the binary point; may
    exceed the word or be negative). A stored number ``n`` is ``n * 2**-(word_bits
    - integer_bits)``."""

    signed: bool
    word_bits: int
    integer_bits: int

    @property
    def fits_float(self) -> bool:
        """Whether every number of this format is exactly a Python ``float``: its
        word is no wider than a double's 53-bit significand."""
        return self.word_bits <= FLOAT_SIGNIFICAND_BITS

    @property
    def fraction_bits(self) -> int:
        """The bits right of the binary point."""
        return self.word_bits - self.integer_bits


@dataclass
class LVType:
    """LabVIEW type structure - unified representation for all types."""

    kind: LVTypeKind
    underlying_type: str | None = None
    ref_type: str | None = None
    classname: str | None = None
    # The VI Server class a generic reference (``LVObjCtl``) is of, when its type
    # says. None for any other reference.
    server_class: str | None = None
    # The stored class number of a generic reference whose number no class names
    # (``server_class`` is then None); None for any other reference.
    class_id: int | None = None
    # A User Event refnum's event name: the label of the data type wired to
    # Create User Event (for a type-definition data type, the label on the
    # constant's own instance of it, not the .ctl file name). None for every
    # other refnum and for an unlabeled data type.
    user_event_name: str | None = None
    # The tag part of a reference control that names a resource (a VISA resource
    # name, a DAQmx task, ...); None for every other type.
    refnum_tag: RefnumTag | None = None
    # A user-defined, VISA or IVI reference's stored class (``Ident``: ``Task``,
    # ``Instr``, ``niDCPower``) and the library that owns it (``TypeName``:
    # ``NIDAQ``); None when the file stores none and for every other type.
    ref_ident: str | None = None
    ref_type_name: str | None = None
    # An I/O name type (a ``Tag`` type, standalone or inside a reference): the
    # stored ``tagType`` number (``RefnumTagKind`` names the known ones) and, for
    # a user-defined one, its own ``Ident``; None for every other type.
    tag_code: int | None = None
    tag_ident: str | None = None
    # An Event Registration refnum's rows, in row order; None for every other type.
    event_rows: tuple[EventRegRow, ...] | None = None
    # The .NET type of a .NET node's terminal, as the VI records it. The VI types
    # the terminal as a DotNet refnum (or, for a .NET enum, an I32); this is the
    # type the node actually passes.
    dotnet_type: DotNetType | None = None
    # A fixed-point number's format (``FixedPoint``); None for every other type.
    fixed_point: FixedPointFormat | None = None
    # A number with units' unit: its pairs (base unit id, power) in stored order
    # (``physical_units``); None for every other type.
    unit: tuple[tuple[int, int], ...] | None = None

    values: dict[str, EnumValue] | None = None
    fields: list[ClusterField] | None = None
    element_type: LVType | None = None
    # A Function type (a VI's connector pane): its used terminals in slot order.
    # A strictly typed VI refnum holds one as its ``element_type``. None for every
    # other type.
    # ``compare=False`` -- what a VI of this type must have, not type identity.
    pane: tuple[PaneSlot, ...] | None = field(default=None, compare=False)
    # A Function type's connector-pane pattern id (4815 ...); None for every other
    # type. ``compare=False`` like ``pane``: part of what a VI of this type must
    # have, not type identity.
    pane_pattern: int | None = field(default=None, compare=False)
    # A Map's value type (``element_type`` is its key type); None for every
    # other type.
    value_type: LVType | None = None
    dimensions: int | None = None
    # An array's size in each dimension, slowest-varying first: None for a
    # dimension of variable size, the fixed size otherwise. None for every other
    # type, and for an array whose file stores no dimension.
    dimension_sizes: tuple[int | None, ...] | None = None
    # The cluster a new element of an array of clusters holds when it differs
    # from the cluster's own default (the array control's template, a control
    # file's own); None for every other type.
    element_default: object = None
    typedef_path: str | None = None
    typedef_name: str | None = None
    # The typedef's ``.ctl`` file name and the class's ``.lvclass`` file name,
    # without the library chain ``typedef_name`` / ``classname`` carry in front of
    # them. ``compare=False`` -- the same identity, kept as its own part.
    typedef_file: str | None = field(default=None, compare=False)
    class_file: str | None = field(default=None, compare=False)
    # The position of this type's descriptor in its VI's type table (the VCTP's
    # flat type id): which typedef instance of that VI it is. ``compare=False``:
    # it identifies the type within one file, not the type.
    type_id: int | None = field(default=None, compare=False)
    # The dependency key (file path) of the class (``classname``) or typedef
    # (``typedef_name``) file this type is, tied through the link records of the
    # VI or control that has the type when it loads (``graph/type_records.py``);
    # None for any other type, and for a class or typedef no record gives a file
    # for. Every lookup of a class's or typedef's fields, wire style or private
    # data reads this key, never the name.
    file_key: str | None = field(default=None, compare=False)
    # True when the typedef file ``file_key`` names is a strict type definition
    # (its ``StrictTypeDefVI``); stamped with ``file_key``. ``compare=False``: it
    # is what the file is, not type identity.
    strict_typedef: bool = field(default=False, compare=False)
    description: str | None = None
    # Why this type could not be read from the file, when the VI records a
    # descriptor that did not decode; None for a type that read cleanly.
    unreadable: str | None = None
    # The label this type's descriptor records in the VI's type pool (``path in``,
    # ``raw xml #xml``); None when it records none. A wire's type is that
    # descriptor, so this is the name Get Type Information returns for data on the
    # wire. ``compare=False`` -- a label, never type identity.
    descriptor_label: str | None = field(default=None, compare=False)
    # For a MeasureData type (waveform / digital data): its LabVIEW "flavor"
    # (e.g. "Float64Waveform", "DigitalWaveform", "Digitaldata"). These are
    # opaque built-in structures with no VCTP children, so their component names
    # come from a built-in table keyed by this flavor (see measure_data.py).
    measure_flavor: str | None = None
    # This type's OWN wire style, when it has one — read by the one wire lookup
    # (``render.style.wire_style``) so wire color/style is data-driven, not a
    # fixed per-family table. None for a type that uses the family default (every
    # built-in today); a LabVIEW class fills it from its ``.lvclass``.
    # ``compare=False`` — presentation, never type identity/coercion.
    wire_style: WireStyle | None = field(default=None, compare=False)
    # For a class instance whose ``.lvclass`` is loaded: the private-data fields
    # of each level of its hierarchy, oldest ancestor first (a flattened object
    # holds one cluster per level). None when the class is not loaded.
    # ``compare=False`` -- what a value of the type is read with, not its identity.
    class_levels: list[list[ClusterField]] | None = field(default=None, compare=False)

    def _refnum_leaf(self) -> bool:
        """Whether this type, or the element type of its arrays, is a refnum."""
        if self.kind == LVTypeKind.ARRAY and self.element_type is not None:
            return self.element_type._refnum_leaf()
        return self.kind == LVTypeKind.PRIMITIVE and self.underlying_type == "Refnum"

    @property
    def is_timestamp(self) -> bool:
        """Whether this is a timestamp."""
        return (
            self.underlying_type == "MeasureData"
            and self.measure_flavor == TIMESTAMP_FLAVOR
        )

    @property
    def is_dynamic_data(self) -> bool:
        """Whether this is the dynamic data type."""
        return (
            self.underlying_type == "MeasureData"
            and self.measure_flavor == DYNAMIC_DATA_FLAVOR
        )

    def is_named_scalar(self) -> bool:
        """Whether this is a typedef of a single value (a numeric, string,
        Boolean, Path, ...): a named type with no members, so its name stands
        for it everywhere. A class refnum keeps its class name; a refnum, Set or
        Map typedef is described by its element and is not counted."""
        return (
            self.kind == LVTypeKind.PRIMITIVE
            and self.typedef_name is not None
            and self.underlying_type not in ("Refnum", "Set", "Map")
        )

    def scalar_descriptor(self) -> str:
        """The scalar token of this type without its typedef name (``U32`` for
        a typedef ``IEColor`` of a U32): what the ``types:`` section defines
        the name as."""
        return replace(self, typedef_name=None).type_descriptor(expand_named=False)

    def type_ref(self) -> str | None:
        """The LabVIEW name of the class or typedef this type names -- the
        reference a caller's dependencies are searched for -- or None for a type
        that names neither. A class refnum names its class; a named enum, ring,
        cluster or typedef reference names its typedef."""
        if self.kind == LVTypeKind.PRIMITIVE:
            if self.underlying_type == "Refnum":
                return self.classname
            return self.typedef_name if self.is_named_scalar() else None
        if self.kind in (
            LVTypeKind.CLUSTER,
            LVTypeKind.ENUM,
            LVTypeKind.RING,
            LVTypeKind.TYPEDEF_REF,
        ):
            return self.typedef_name
        return None

    def python_class_name(self) -> str | None:
        """The class name generated code spells this type as, or None for a type
        that has no class of its own."""
        ref = self.type_ref()
        return derive_python_name(ref) if ref else None

    @property
    def io_name_code(self) -> int | None:
        """The stored kind of the I/O name type nested in this reference; None when
        it has none."""
        element = self.element_type
        if element is not None and element.underlying_type == TAG_TYPE_NAME:
            return element.tag_code
        return None

    def named_types(self) -> Iterator[LVType]:
        """Every type this type's annotation names by class: this type when it
        has a class name, and each such element type of an array."""
        if self.python_class_name() is not None:
            yield self
        elif self.kind == LVTypeKind.ARRAY and self.element_type is not None:
            yield from self.element_type.named_types()

    def to_python(self, names: TypeNamer | None = None) -> str:
        """Render as Python type annotation string.

        ``names`` gives the name the module spells a named class or typedef as,
        or None when the module can import none. A named type that has none
        renders as its LabVIEW representation: an ``int`` for an enum or ring,
        the value's own type for a typedef of a single value (``int`` for a U64
        typedef), ``Any`` otherwise.
        """
        class_name = self.python_class_name()
        if class_name is not None:
            local = class_name if names is None else names(self)
            if local is not None:
                return local
            if self.kind in (LVTypeKind.ENUM, LVTypeKind.RING):
                return "int"
            if self.is_named_scalar():
                return self._scalar_python_type()
            return "Any"
        if self.kind == LVTypeKind.PRIMITIVE:
            if self.is_timestamp:
                return "hightime.datetime"
            if self.is_dynamic_data:
                return DYNAMIC_DATA_ANNOTATION
            return self._scalar_python_type()
        elif self.kind == LVTypeKind.ARRAY:
            inner = self.element_type.to_python(names) if self.element_type else "Any"
            result = f"list[{inner}]"
            for _ in range((self.dimensions or 1) - 1):
                result = f"list[{result}]"
            return result
        elif self.kind == LVTypeKind.CLUSTER:
            if not self.classname:
                # An anonymous cluster is generated as a positional tuple.
                return "tuple"
            return "dict[str, Any]"
        elif self.kind in (LVTypeKind.ENUM, LVTypeKind.RING):
            return "int"
        return "Any"

    def _scalar_python_type(self) -> str:
        """The Python type of a primitive that is one value: a fixed-point number
        is a ``float`` while its word fits a float exactly."""
        if self.fixed_point is not None and self.fixed_point.fits_float:
            return "float"
        return _LV_TO_PYTHON_TYPE.get(self.underlying_type or "", "Any")

    def enum_member_ref(
        self, ordinal: int, names: TypeNamer | None = None
    ) -> str | None:
        """``Class.member`` for the item of this named enum or ring whose value
        is ``ordinal``, spelled with the module's name for the class; None when
        the type has no importable class, no such item, or an item that cannot
        be spelled as an attribute."""
        class_name = self.python_class_name()
        member = self.member_name(ordinal)
        if class_name is None or member is None or not is_enum_member_name(member):
            return None
        if names is not None:
            class_name = names(self)
            if class_name is None:
                return None
        return f"{class_name}.{member}"

    def item_for(self, raw: ScalarValue) -> str | None:
        """The enum/ring item a recorded default names: ``raw`` is an ordinal
        (an int, or its decimal text). None when it isn't one, or no item of
        this type has that value."""
        if isinstance(raw, bool) or not isinstance(raw, (int, str)):
            return None
        try:
            return self.member_name(int(raw))
        except ValueError:
            return None

    def item_labels(self, spell: Callable[[str], str] = str) -> list[str]:
        """The items of this enum or ring in item order, each ``name`` when the
        values are 0, 1, 2, ... in that order and ``name = value`` when they are
        not (a ring numbered by its own values). ``spell`` writes each name."""
        if not self.values:
            return []
        items = list(self.values.items())
        if [ev.value for _, ev in items] == list(range(len(items))):
            return [spell(name) for name, _ in items]
        return [f"{spell(name)} = {ev.value}" for name, ev in items]

    def member_name(self, ordinal: int) -> str | None:
        """The enum/ring item whose value is ``ordinal``, or None when this type
        has no such item (or no items loaded)."""
        for name, item in (self.values or {}).items():
            if item.value == ordinal:
                return name
        return None

    def type_descriptor(self, *, expand_named: bool = True) -> str:
        """Render a LabVIEW-faithful type label from this type's structure.

        The FAITHFUL counterpart to :meth:`to_python` — every non-codegen
        surface (describe/netlist/diff/queries/docs) must use this, never
        ``to_python()``, per the project's clean-room LAW: LabVIEW's strict
        type system (enum members, cluster fields, refnum kinds, numeric
        representation) is load-bearing and must never be silently narrowed
        to a Python annotation outside the code generator.

        - a type with a ``dotnet_type`` (a .NET node's terminal): the recorded
          .NET type name, ``MccDaq.DaqDeviceInterface``; as
          ``.NET refnum{MccDaq.ErrorInfo}`` when the terminal is a DotNet
          refnum (or an array of them), the name keeping its own array suffix.
        - ``array``: bracket-nested element label, one pair per dimension
          (``[DBL]``, ``[[I32]]``); an unresolved element renders ``?``.
        - ``enum``/``ring``: ``{member, member, …}`` in ORDINAL order (by
          ``EnumValue.value``), prefixed with the stripped typedef stem when
          named (``MethodEnum{setUp, testMethod, tearDown}``) or the base
          word when anonymous (``enum{...}`` / ``ring{...}``).
        - ``cluster``/``typedef_ref``: ``"error cluster"`` for an error
          cluster; otherwise ``Name{f1, f2}`` (named + fields), ``Name``
          (named, fields unknown), ``cluster{f1, f2}`` (fields, unnamed), or
          ``"cluster"`` (neither).
        - ``primitive``: a class refnum renders its class name verbatim
          (``TestCase.lvclass``); a parametrized refnum shows its element in
          braces like a cluster/enum (``Queue refnum{error cluster}``,
          ``Notifier refnum{DBL}``; a User Event leads with its event name,
          ``User Event refnum{stopped: TF}``); otherwise ``"<kind words> refnum"``
          (``VI refnum``, ``Application refnum``, ``Control refnum`` for a generic
          VI Server reference by its class; the words come from
          ``refnum_kinds.REFNUM_KINDS``, a kind with no NI name keeping its binary
          name) or bare ``"refnum"`` for a generic reference. Other primitives
          map through the shared numeric/scalar token table, falling back to
          the raw ``underlying_type`` (never "Any"/"int") for an unmapped token.

        ``expand_named`` (default ``True``, every existing caller's
        behavior is UNCHANGED): when ``False`` (lvnet §10/§11's terse type
        renderer -- ``render_lvnet`` is the one caller that ever passes
        this), a NAMED enum/ring/cluster/typedef renders its bare stripped
        name ALONE (``lveventtype``, not ``lveventtype{Mouse Down, Mouse
        Up, …~300 more}``) — full member expansion is verbose-only (§11);
        an ANONYMOUS type (no name to fall back on) still renders its full
        structural form regardless, since there's nothing else faithful to
        show. Recurses into containers (``array``'s element, a parametrized
        refnum's element) with the SAME flag, so ``[NamedThing]``/
        ``refnum{NamedThing}`` also collapse to the name one level down.
        """
        if self.unreadable is not None:
            readable = replace(self, unreadable=None)
            return (
                f"{readable.type_descriptor(expand_named=expand_named)} "
                f"(unreadable {quote_string(self.unreadable)})"
            )
        if self.dotnet_type is not None:
            if self._refnum_leaf():
                words = refnum_kind_words("DotNet", None)
                return f"{words} refnum{{{self.dotnet_type.name}}}"
            return self.dotnet_type.name
        if self.is_named_scalar():
            return _strip_typedef_stem(self.typedef_name or "")
        if self.kind == LVTypeKind.ARRAY:
            dims = self.dimensions or 1
            inner = (
                self.element_type.type_descriptor(expand_named=expand_named)
                if self.element_type
                else "?"
            )
            return "[" * dims + inner + "]" * dims
        if self.kind in (LVTypeKind.ENUM, LVTypeKind.RING):
            if self.typedef_name:
                name = _strip_typedef_stem(self.typedef_name)
                if not expand_named:
                    return name
                return f"{name}{{{', '.join(self.item_labels())}}}"
            body = "{" + ", ".join(self.item_labels()) + "}"
            return ("enum" if self.kind == LVTypeKind.ENUM else "ring") + body
        if self.kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF):
            if _is_error_cluster(self):
                return "Error"
            name = _strip_typedef_stem(self.typedef_name) if self.typedef_name else None
            if name and not expand_named:
                return name
            fields = ", ".join(f.name for f in (self.fields or []))
            if name and fields:
                return f"{name}{{{fields}}}"
            if name:
                return name
            if fields:
                return f"cluster{{{fields}}}"
            return "cluster"
        if self.kind == LVTypeKind.PRIMITIVE:
            if self.underlying_type == "Refnum":
                if self.classname:
                    return self.classname
                head = refnum_head(self.ref_type, self.server_class)
                if (
                    self.element_type is not None
                    and self.element_type.underlying_type == FUNCTION_TYPE_NAME
                ):
                    return f"{STRICT_VI_REFNUM_PREFIX}{head}"
                # A refnum that carries a type shows it in braces, like a
                # cluster/enum shows its members: ``Queue refnum{Error}``,
                # ``Notifier refnum{DBL}``.
                if self.element_type is not None and head != REFNUM_WORD:
                    inner = self.element_type.type_descriptor(expand_named=expand_named)
                    if self.user_event_name:
                        inner = f"{self.user_event_name}: {inner}"
                    return f"{head}{{{inner}}}"
                return head
            if self.underlying_type == "Set":
                return f"set{{{_member_descriptor(self.element_type, expand_named)}}}"
            if self.underlying_type == "Map":
                key = _member_descriptor(self.element_type, expand_named)
                value = _member_descriptor(self.value_type, expand_named)
                return f"map{{{key}: {value}}}"
            if self.underlying_type == "MeasureData" and self.measure_flavor:
                return _measure_data_descriptor(self.measure_flavor)
            if self.fixed_point is not None:
                sign = "signed" if self.fixed_point.signed else "unsigned"
                return (
                    f"FixedPoint{{{sign}, word-length={self.fixed_point.word_bits}, "
                    f"integer-word-length={self.fixed_point.integer_bits}}}"
                )
            if is_unit_number_name(self.underlying_type):
                number = SCALAR_TYPE_DESCRIPTOR[
                    plain_number_name(self.underlying_type or "")
                ]
                return f"{number}{{{unit_part_text(self.unit)}}}"
            return SCALAR_TYPE_DESCRIPTOR.get(
                self.underlying_type or "", self.underlying_type or "?"
            )
        return "?"


def _measure_data_descriptor(flavor: str) -> str:
    """A MeasureData type's label: its type word with the sample type of an
    analog waveform in braces (``Waveform{DBL}``, ``DigitalWaveform``,
    ``TimeStamp``); ``MeasureData{<code>}`` for a flavor the table does not name."""
    try:
        word, sample = flavor_type_word(flavor)
    except KeyError:
        return f"MeasureData{{{flavor}}}"
    if sample is None:
        return word
    return f"{word}{{{SCALAR_TYPE_DESCRIPTOR.get(sample, sample)}}}"


def _member_descriptor(member: LVType | None, expand_named: bool) -> str:
    """A Set or Map member's descriptor; ``?`` when its type is not known."""
    return member.type_descriptor(expand_named=expand_named) if member else "?"


class WireLineStyle(IntEnum):
    """A wire pen's ``Style`` — Solid/Dash/Dot/DashDot/DashDotDot. ``SOLID`` is
    the default and the only style built-in wires use; a LabVIEW class can pick
    another in its ``.lvclass``. ``IntEnum`` so a member equals the raw 0–4 the
    binary stores, drop-in."""

    SOLID = 0
    DASH = 1
    DOT = 2
    DASH_DOT = 3
    DASH_DOT_DOT = 4


@dataclass(frozen=True)
class WireStyle:
    """Everything a wire needs to draw itself — the ONE style object the ONE wire
    lookup (``render.style.wire_style``) returns and every drawing site renders.
    A type's OWN style (``LVType.wire_style``) overrides the default per-family
    color/width there; most types have none (the lookup derives theirs from the
    family), but a LabVIEW class carries one decoded from its ``.lvclass``.

    ``color``/``width``/``line_style`` describe a flat wire. ``edge_color`` +
    ``core_width`` add the class two-band look — an outer ``edge_color`` band at
    ``width`` with a ``color`` center of ``core_width`` on top; both None for a
    flat wire (``width`` is then the single stroke). New wire styles (e.g. a fill
    pattern) are added HERE, once, and every site renders them."""

    color: str
    width: float
    line_style: WireLineStyle = WireLineStyle.SOLID
    edge_color: str | None = None
    core_width: float | None = None
    # The pen's 8-row fill-pattern bitmap (one byte per row). Non-empty => the
    # class wire is patterned (drawn as a chain) rather than solid; () => solid.
    fill_pattern: tuple[int, ...] = ()


@dataclass
class EnumValue:
    """A single value in an enum typedef."""

    value: int
    description: str | None = None
    # A ring item shown disabled (its number is in the ring's
    # ``ringDisabledIndicies``): it cannot be chosen. Always False for an enum.
    disabled: bool = False


def enum_values_from_labels(
    labels: list[str],
    values: list[int] | None = None,
    disabled: list[int] | None = None,
) -> dict[str, EnumValue]:
    """An ordered label list -> ``{label: EnumValue(value)}``. The one place
    enum/ring members get their values, shared by every type reconstructor
    (VCTP, CONP, FP-heap) so they can't drift.

    ``values`` are a ring's own item values (its heap ``ringSparseValues`` or
    its default-data slot, see ``parser.fp_heap_type.ring_item_values``),
    parallel to ``labels``.
    Without them, or when the two lists don't line up, each item's value is
    its ordinal, as for an enum. ``disabled`` are the 0-based item numbers
    (positions in ``labels``, not values) the ring shows disabled."""
    if not values or len(values) != len(labels):
        values = list(range(len(labels)))
    off = set(disabled or ())
    return {
        label: EnumValue(value=v, disabled=i in off)
        for i, (label, v) in enumerate(zip(labels, values))
    }


@dataclass
class ClusterField:
    """A field in a cluster."""

    name: str
    type: LVType | None = None
    # False when the element has no label in the VI and `name` is a placeholder.
    labelled: bool = True


# LabVIEW's error cluster: these three fields, in this order. The typedef a
# cluster comes from never decides; only its fields do.
_ERROR_CLUSTER_FIELDS: tuple[tuple[str, Callable[[str | None], bool]], ...] = (
    ("status", is_boolean_type_name),
    ("code", is_int32_type_name),
    ("source", is_string_type_name),
)


def _has_error_fields(lv_type: LVType, *, blank_labels_match: bool) -> bool:
    """Whether a cluster's three fields are Boolean, I32 and String in that
    order and each label is the expected one; with ``blank_labels_match`` a
    field with no label (none saved, empty, or a lone NUL) also matches."""
    if lv_type.kind not in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF):
        return False
    fields = lv_type.fields
    if not fields or len(fields) != len(_ERROR_CLUSTER_FIELDS):
        return False
    return all(
        (
            candidate.name.lower() == name
            or (
                blank_labels_match
                and (not candidate.labelled or not candidate.name.strip("\x00"))
            )
        )
        and candidate.type is not None
        and candidate.type.kind == LVTypeKind.PRIMITIVE
        and has_type(candidate.type.underlying_type)
        for candidate, (name, has_type) in zip(fields, _ERROR_CLUSTER_FIELDS)
    )


def _is_error_cluster(lv_type: LVType) -> bool:
    """Whether a type is LabVIEW's error cluster: exactly the fields ``status``
    (Boolean), ``code`` (I32) and ``source`` (String), in that order. A cluster
    whose fields are unknown is not one."""
    return _has_error_fields(lv_type, blank_labels_match=False)


def _is_canonical_error_cluster(lv_type: LVType) -> bool:
    """Whether a type is the error cluster with its field names exactly
    ``status``, ``code`` and ``source``: the one cluster lvnet writes as ``Error``
    (an error cluster that labels its fields otherwise, ``Status``, is a plain
    cluster there)."""
    return _is_error_cluster(lv_type) and all(
        field.name == name
        for field, (name, _) in zip(lv_type.fields or (), _ERROR_CLUSTER_FIELDS)
    )


def _is_error_shape(lv_type: LVType) -> bool:
    """Whether a cluster has the error cluster's shape: its three types in
    order, each label the expected one or blank. It is the error cluster only
    where a wire joins it to one (``InMemoryVIGraph._propagate_types_and_rematch``);
    on its own it is a plain cluster."""
    return _has_error_fields(lv_type, blank_labels_match=True)


# control_type (FP control class) -> LVTypeKind, for a terminal whose LVType
# didn't resolve. Composites map to their kind; every scalar/refnum/path control
# is a PRIMITIVE. An unrecognized control (or None) yields None -- an honest
# "unknown family", never a guessed default.
_CONTROL_FAMILY_KIND: dict[str, LVTypeKind] = {
    "stdClust": LVTypeKind.CLUSTER,
    "udClassDDO": LVTypeKind.CLASS,
    "indArr": LVTypeKind.ARRAY,
    "stdArray": LVTypeKind.ARRAY,
    "stdRing": LVTypeKind.RING,
    "stdEnum": LVTypeKind.ENUM,
    "stdRefNum": LVTypeKind.PRIMITIVE,
    "stdColorNum": LVTypeKind.PRIMITIVE,
    "stdNum": LVTypeKind.PRIMITIVE,
    "stdDBL": LVTypeKind.PRIMITIVE,
    "stdSGL": LVTypeKind.PRIMITIVE,
    "stdBool": LVTypeKind.PRIMITIVE,
    "stdString": LVTypeKind.PRIMITIVE,
    "stdPath": LVTypeKind.PRIMITIVE,
}


def _control_kind(control_type: str | None) -> LVTypeKind | None:
    """The type KIND for an unresolved terminal, from its FP control class, or
    None when the control is unrecognized/absent (honest unknown)."""
    if not control_type:
        return None
    return _CONTROL_FAMILY_KIND.get(control_type)


class TypeResolutionNeeded(ConversionGap):
    """Raised when a named type dependency cannot be resolved.

    Same pattern as VILibResolutionNeeded / TerminalResolutionNeeded.
    The type is referenced but not loaded in the dep_graph.
    """

    def __init__(self, type_name: str):
        self.type_name = type_name
        super().__init__(f"Type resolution needed for '{type_name}'")


class TerminalDirection(StrEnum):
    """Which way data flows through a terminal: into its node or out of it.
    One value set for a graph terminal and a catalog (primitive, vi.lib)
    terminal; a ``StrEnum`` because the raw value is compared at many
    sites, and it prints as that value."""

    INPUT = "input"
    OUTPUT = "output"

    @classmethod
    def of(cls, is_output: bool) -> TerminalDirection:
        """The direction of a terminal that is, or is not, an output."""
        return cls.OUTPUT if is_output else cls.INPUT


class Terminal(BaseModel):
    """A connection point on a node. Edges connect to them."""

    model_config = {"arbitrary_types_allowed": True}

    id: str
    index: int
    direction: TerminalDirection
    name: str | None = None
    # Display-only label (resolved def's terminal name, e.g. "x"/"difference").
    # Separate from ``name`` because ``name`` drives codegen variable naming;
    # this must never change generated code. Used by the renderer's connector-
    # pane hover / tooltip and by describe. See graph/construction.py.
    display_name: str | None = None
    # The cluster-level names down to a NESTED Bundle/Unbundle-By-Name field
    # (``("Strain Config", "strain gage information", "poisson ratio")``): the
    # terminal's name in lvnet and the tooltip beside the terse leaf
    # ``display_name`` the glyph shows. Empty for a top-level field. Set at the
    # ``stamp_nmux_lane_names`` seam.
    field_path: tuple[str, ...] = ()
    lv_type: LVType | None = None
    var_name: str | None = None  # set during codegen
    nmux_role: str | None = None  # "agg" or "list"
    nmux_field_index: int | None = None  # class field index
    wiring_rule: int = 0  # 0=unknown, 1=required, 2=recommended, 3=optional
    default_value: ScalarValue = None
    # The decoded saved default of a cluster or array control, by field name for a
    # cluster and by element for an array (the form ``ConstantNode.structured_value``
    # holds), which code generation writes the control's starting value from; None
    # for any other control.
    default_structured: object = None
    # Whether the saved default is the default of ``lv_type`` (decided by bytes in
    # the parser; False when the default is not read).
    default_is_type_default: bool = False
    # Set when ``default_value`` shows a part (an array too large to keep, a
    # Picture's drawing) that code generation has no value to write for.
    unwritable: UnwritableValue | None = None
    inverted: bool = False  # "Not" applied to this terminal (e.g. cpdArith)
    # The terminal is hidden (Visible Items): LabVIEW does not draw it and it
    # cannot be wired (``parser/flags.py``, ``TERMINAL_HIDDEN``).
    hidden: bool = False
    # An XNode terminal's numeric ``<id>``: a Timed Loop data node's names the field
    # of its state the terminal shows (``graph/timed_structure.py``).
    xtunnel_id: int | None = None
    # An Index Array index with indexing disabled: its dimension is taken whole.
    indexing_disabled: bool = False
    # The DCO uid this terminal's heap ``<dco>`` names. Terminals that name the
    # same DCO are one value: an In Place Element structure's In/Out Element
    # port and its border node's cluster/array/index terminal have no wire
    # between them, only this shared DCO.
    dco_uid: str | None = None
    # The id of the input terminal of the same node whose value still holds this
    # output's value (an Unbundle By Name or In Place field, an Index Array
    # element): a change through this output is a change of that input's value.
    held_in: str | None = None

    def python_type(self, names: TypeNamer | None = None) -> str:
        """Python type string derived from lv_type (see ``LVType.to_python``)."""
        return self.lv_type.to_python(names) if self.lv_type else "Any"

    def type_descriptor(self) -> str:
        """This terminal's exact type descriptor, or ``""`` when its type didn't
        resolve (``type_kind`` still identifies the family)."""
        return self.lv_type.type_descriptor() if self.lv_type else ""

    @property
    def is_void_slot(self) -> bool:
        """Whether this is an unused connector-pane position: the Function type a
        caller records gives such a slot the ``Void`` type
        (``labview-binary-format.md``)."""
        return self.lv_type is not None and self.lv_type.type_descriptor() == "Void"

    @property
    def type_kind(self) -> LVTypeKind | None:
        """The terminal's type KIND — from the resolved type, or derived from its
        FP control class when the type didn't resolve; None when genuinely
        unknown (never a guessed default)."""
        if self.lv_type is not None:
            return self.lv_type.kind
        return _control_kind(getattr(self, "control_type", None))

    def type_label(self) -> str:
        """FAITHFUL human type label: the exact ``type_descriptor()`` when the
        type resolved, else the type-KIND family word, else ``"unknown"``. The
        one shared label describe/netlist/diff use so they never diverge."""
        return self.type_descriptor() or (
            self.type_kind.value if self.type_kind else "unknown"
        )

    @property
    def is_error_cluster(self) -> bool:
        """Whether this terminal carries LabVIEW's error cluster: its type has
        exactly the fields ``status``, ``code`` and ``source``. A terminal whose
        type is unknown is not one; its name never decides."""
        return self.lv_type is not None and _is_error_cluster(self.lv_type)


def bundle_unbundle_name(
    terminals: list[Terminal],
    *,
    by_name: bool = False,
) -> str | None:
    """Human Bundle/Unbundle name from FIELD (``nmux_role=="list"``) terminal
    direction -- the ONE rule behind the whole cluster-mux family (nMux/mux/
    demux, the IPES cluster border node ``decomposeClusterNode``, ...): fields
    are INPUTS -> assembling a cluster (Bundle), fields are OUTPUTS -> taking
    one apart (Unbundle). The AGGREGATE (``nmux_role=="agg"``) terminal(s) are
    never counted. ``by_name`` selects the "By Name" wording (nMux /
    decomposeClusterNode access fields by name, not position). Returns None
    when there are no field terminals -- nothing to key the direction off;
    the caller decides the fallback (a static default name, or leaving an
    existing name untouched)."""
    field_terms = [t for t in terminals if t.nmux_role == "list"]
    if not field_terms:
        return None
    bundling = field_terms[0].direction == "input"
    if by_name:
        return "Bundle By Name" if bundling else "Unbundle By Name"
    return "Bundle" if bundling else "Unbundle"


# The XML class of the Map Get / Replace Value border node of an In Place Element
# structure (both halves).
MAP_ACCESS_NODE_TYPE = "Class018D"


class InPlaceBorderSide(StrEnum):
    """Which half of an In Place Element Structure's border a tile is: the READ
    tile takes the element out of the data, the WRITE tile puts it back."""

    READ = "read"
    WRITE = "write"


def inplace_border_side(
    node_type: str, terminals: list[Terminal]
) -> InPlaceBorderSide | None:
    """Which half of the structure's border a border node is, told apart purely
    by the terminals it carries -- no guessing:

    - ``decomposeClusterNode`` -- the field terminals are outputs on the read
      tile (Unbundle) and inputs on the write tile (Bundle).
    - ``decomposeDataValRefNode`` -- the ``DataValueRef`` refnum is the INPUT on
      the read tile (it derefs the reference) and the OUTPUT on the write tile
      (it hands the reference back).
    - ``decomposeArrayNode`` -- the read tile only indexes (array in, element
      out); the write tile replaces (array back OUT). An array-kind OUTPUT means
      the write tile.

    - ``Class018D`` (Map Get / Replace Value) -- the map is the INPUT on the
      read tile (it looks a key up) and the OUTPUT on the write tile (the
      resulting map).

    Returns ``None`` when the discriminating terminal isn't present."""
    if node_type == MAP_ACCESS_NODE_TYPE:
        for t in terminals:
            lt = t.lv_type
            if lt is not None and lt.underlying_type == "Map":
                if t.direction == "input":
                    return InPlaceBorderSide.READ
                return InPlaceBorderSide.WRITE
        return None
    if node_type == "decomposeClusterNode":
        fields = [t for t in terminals if t.nmux_role == "list"]
        if not fields:
            return None
        if fields[0].direction == "input":
            return InPlaceBorderSide.WRITE
        return InPlaceBorderSide.READ
    if node_type == "decomposeDataValRefNode":
        for t in terminals:
            lt = t.lv_type
            if lt is not None and lt.ref_type == "DataValueRef":
                if t.direction == "input":
                    return InPlaceBorderSide.READ
                return InPlaceBorderSide.WRITE
        return None
    if node_type == "decomposeArrayNode":
        has_array_out = any(
            t.lv_type is not None
            and t.lv_type.kind == LVTypeKind.ARRAY
            and t.direction == "output"
            for t in terminals
        )
        if has_array_out:
            return InPlaceBorderSide.WRITE
        return InPlaceBorderSide.READ
    return None


_INPLACE_BORDER_NAMES = {
    ("decomposeDataValRefNode", InPlaceBorderSide.READ): "DVR Read",
    ("decomposeDataValRefNode", InPlaceBorderSide.WRITE): "DVR Write",
    ("decomposeArrayNode", InPlaceBorderSide.READ): "Array Index",
    ("decomposeArrayNode", InPlaceBorderSide.WRITE): "Array Replace",
    (MAP_ACCESS_NODE_TYPE, InPlaceBorderSide.READ): "Map Get Value",
    (MAP_ACCESS_NODE_TYPE, InPlaceBorderSide.WRITE): "Map Replace Value",
}


def inplace_border_name(node_type: str, terminals: list[Terminal]) -> str | None:
    """Faithful per-tile name for the IN-PLACE-ELEMENT-STRUCTURE border
    nodes that carry no field shape (unlike ``decomposeClusterNode``, which
    goes through :func:`bundle_unbundle_name`): "DVR Read" / "DVR Write",
    "Array Index" / "Array Replace" and "Map Get Value" / "Map Replace Value",
    from :func:`inplace_border_side`.

    Returns ``None`` when the discriminating type isn't present (leave the
    node's fallback name untouched). Public NI docs: the border nodes are the
    'Data Value Reference Read / Write Element' and 'Array Index / Replace
    Elements' nodes -- these are the compact per-tile forms."""
    side = inplace_border_side(node_type, terminals)
    if side is None:
        return None
    return _INPLACE_BORDER_NAMES.get((node_type, side))


class FPTerminal(Terminal):
    """A front-panel control or indicator on a VINode.

    ``is_public`` says whether it is wired to the connector pane. An off-pane
    one (``is_public=False``) has ``index=None``: it occupies no connector-pane
    slot.
    """

    kind: Literal["fp"] = "fp"
    index: int | None
    wiring_rule: int = 0  # 0=unknown, 1=required, 2=recommended, 3=optional
    is_indicator: bool = False
    is_public: bool = True
    # The front-panel caption (a control's second, user-visible text next to
    # its label) and whether it is shown. The label stays the identity.
    caption: str | None = None
    caption_visible: bool = False
    # The unit a number with units is shown with (``mm``) and whether it is shown.
    unit_label: str | None = None
    unit_label_visible: bool = False
    # How the control starts, from its front-panel flags (``parser/flags.py``):
    # whether it is hidden (Visible False), and its Disabled property's value
    # (0 enabled, 2 disabled and greyed out). None: the file does not record it
    # (no front panel, or flags that leave the Disabled value open).
    starts_hidden: bool | None = None
    enable_state: int | None = None
    # A Boolean control's Mechanical Action (0-5, NI's order); None for any other
    # control, or when the flags name none.
    mechanical_action: int | None = None
    # A ``typeDef`` control's stored flag that its instance default value matches
    # the type definition's (the ddo's ``kSLHDefaultValueMatchesCtlVI``): True,
    # False, or None when the file stores none.
    default_matches_typedef: bool | None = None
    # The keys bound to the control, in file order; empty for none.
    key_bindings: tuple[KeyBinding, ...] = ()
    control_type: str | None = None
    # For an array control: the front-panel class of its element control and a
    # Boolean element's Mechanical Action (what the Array Element property's
    # reference reads); None for any other control.
    element_control_type: str | None = None
    element_mechanical_action: int | None = None
    # The FRONT-PANEL DCO uid this BD terminal references — the BD↔FP bridge
    # (``fPTerm/<dco>@uid`` == the ``fPDCO@uid`` of the owning control). Unlike
    # ``id`` (which carries the BD ``fPTerm`` heap uid), this is the front-panel
    # OBJECT's identity, so it's the stable key for correlating "the same
    # control" across two versions of a VI — including a rename (same fp_dco_uid,
    # changed ``name``). See graph/diff.py's terminal correlation. None when the
    # BD terminal has no resolvable FP DCO (rare).
    fp_dco_uid: str | None = None
    # The control's position in the front panel's tabbing order: its place in the
    # heap root's ``<ddoList>`` (``ParsedFrontPanel.dco_order``). None when the
    # panel records no such list.
    tab_index: int | None = None
    default_value: ScalarValue = None
    enum_values: list[str] = []
    # A Combo Box saved with this many drop-down strings whose form is not decoded
    # (0: none, or not a Combo Box).
    undecoded_strings: int = 0
    # The text typed into the control's Description box ("" for none)
    # (``ParsedFPControl.description``).
    description: str = ""
    # The starting value of each settable property the control's ddo records, by the
    # property's member name (``ParsedFPControl.starting_properties``).
    starting_properties: dict[str, Any] = {}
    # Structure containment for a SPECIFIC on-diagram GLYPH of this control —
    # set only when the heap places this terminal inside a case/event/disable
    # frame or a stacked-sequence frame via an sRN's termList (a control used
    # as e.g. an Event Structure's registered event-source terminal — see
    # graph/construction.py's frame-attribution pass). None (the common case)
    # means no such frame-scoped placement was found — either the control is
    # genuinely VI-global, or it was never referenced via an sRN. FPTerminal
    # itself isn't a GraphNode (one FPTerminal is shared VI-wide, not one per
    # placement), so this can't just inherit GraphNode.parent/frame — it
    # mirrors that shape instead (see render/scene.py's frame-path lookup).
    parent: str | None = None
    frame: str | int | None = None

    @property
    def vi_server_class(self) -> str | None:
        """The VI Server class of this control (Digital, Ring, Enum, ...) from its
        front-panel class and its type's kind (``control_classes.json``); None for
        a front-panel class with no recorded VI Server class."""
        kind = self.lv_type.kind if self.lv_type is not None else None
        return vi_server_class(self.control_type, kind)

    @property
    def element_vi_server_class(self) -> str | None:
        """The VI Server class of this array control's element (what the Array
        Element property's reference is), by the element's front-panel class and its
        type's kind; None for a control that is no array, or an element whose
        front-panel class has no recorded VI Server class."""
        element = self.lv_type.element_type if self.lv_type is not None else None
        kind = element.kind if element is not None else None
        return vi_server_class(self.element_control_type, kind)


class DisableStructureKind(StrEnum):
    """Which disable-family structure a ``class="commentNode"`` is. All three
    share the heap element class and frame shape but LabVIEW draws them
    differently, so the render styles per kind (dotted border for the two
    disable kinds; solid border + a type icon for Type Specialization).

    Detected from stored fields, never the user-editable border label (see
    ``parser/nodes/disable.py::_disable_kind``):

    - DIAGRAM: a plain Diagram Disable Structure (Enabled / Disabled).
    - CONDITIONAL: a Conditional Disable Structure (per-symbol conditions +
      an else/Default), each frame carrying condition tokens.
    - TYPE_SPEC: a Type Specialization Structure (malleable-VI type cascade),
      marked by the heap's ``Tag0273``. Frames get a bare storage-order ``[i]``
      -- LabVIEW's [N] + Accepted/Declined/Ignored are a compile result it does
      not persist (see issue #31).
    """

    DIAGRAM = "diagram"
    CONDITIONAL = "conditional"
    TYPE_SPEC = "type_spec"

    @property
    def structure_name(self) -> str:
        """LabVIEW's name for this structure, as a message names it."""
        if self is DisableStructureKind.CONDITIONAL:
            return "Conditional Disable structure"
        if self is DisableStructureKind.TYPE_SPEC:
            return "Type Specialization structure"
        return "Diagram Disable structure"


class LoopKind(StrEnum):
    """Which loop a ``LoopNode`` is, by the class the file stores for it."""

    WHILE = "whileLoop"
    FOR = "forLoop"
    TIMED = "timeLoop"

    @property
    def title(self) -> str:
        """The loop's name as LabVIEW writes it before "Loop"."""
        return {
            LoopKind.WHILE: "While",
            LoopKind.FOR: "For",
            LoopKind.TIMED: "Timed",
        }[self]


class SequenceKind(StrEnum):
    """Which sequence a ``SequenceNode`` is: a Flat Sequence, a Stacked Sequence
    or a Timed Sequence (the file stores a Timed Sequence's frames side by side,
    as a Flat Sequence's)."""

    FLAT = "flat"
    STACKED = "stacked"
    TIMED = "timed"

    @property
    def drawn_flat(self) -> bool:
        """Whether every frame is drawn side by side (a Flat Sequence and a Timed
        Sequence) rather than stacked."""
        return self is not SequenceKind.STACKED


class XDataNodeRole(StrEnum):
    """Which of its structure's four data nodes a Timed Loop or Timed Sequence
    data node is. The values are the words lvnet writes as ``role=``."""

    INPUT = "input"
    LEFT_DATA = "left-data"
    RIGHT_DATA = "right-data"
    OUTPUT = "output"


@dataclass(frozen=True)
class TimedFrameParts:
    """The Left Data Node and Right Data Node of one frame of a Timed Loop or Timed
    Sequence, as node ids."""

    left_node: str
    right_node: str


@dataclass(frozen=True)
class TimedParts:
    """The four data nodes of a Timed Loop or Timed Sequence exactly as the file
    stores them on their owner: the structure names its Input Node and Output
    Node, and each frame names its Left Data Node and Right Data Node. A node's
    role is the question this answers (``role_of``); the nodes carry no copy."""

    config_node: str
    output_node: str
    frames: tuple[TimedFrameParts, ...]

    def role_of(self, node_id: str) -> XDataNodeRole | None:
        """Which data node of this structure ``node_id`` is, ``None`` when it is
        none of them."""
        if node_id == self.config_node:
            return XDataNodeRole.INPUT
        if node_id == self.output_node:
            return XDataNodeRole.OUTPUT
        for frame in self.frames:
            if node_id == frame.left_node:
                return XDataNodeRole.LEFT_DATA
            if node_id == frame.right_node:
                return XDataNodeRole.RIGHT_DATA
        return None

    def map_ids(self, qualify: Callable[[str], str]) -> TimedParts:
        """The same parts with every node id passed through ``qualify``."""
        return TimedParts(
            qualify(self.config_node),
            qualify(self.output_node),
            tuple(
                TimedFrameParts(qualify(f.left_node), qualify(f.right_node))
                for f in self.frames
            ),
        )


class TimingSourceKind(StrEnum):
    """The kind of a Timed Loop's timing source, the ``Source Type`` its Input
    Node stores: ``1`` a software clock (the 1 kHz clock of a host Timed Loop),
    ``8`` an FPGA clock."""

    ONE_KHZ = "1"
    FPGA = "8"


class TimingField(IntEnum):
    """The field of a data node's ``Timing`` cluster a terminal shows, by the
    ``<id>`` its xTunnel stores: the field's 1-based place in the cluster. The
    node's stored state lists each field it shows by this number (``ID``), and the
    cluster's field names match the members below (``tests/test_timed_codegen``)."""

    EXPECTED_END_PREVIOUS_FRAME = 1
    ACTUAL_END_PREVIOUS_FRAME = 2
    FINISHED_LATE_PREVIOUS_FRAME = 3
    EXPECTED_END_PREVIOUS_ITERATION = 4
    ACTUAL_END_PREVIOUS_ITERATION = 5
    FINISHED_LATE_PREVIOUS_ITERATION = 6
    EXPECTED_START_ITERATION = 7
    ACTUAL_START_ITERATION = 8
    EXPECTED_START_FRAME = 9
    ACTUAL_START_FRAME = 10
    SOURCE_NAME = 11
    STRUCTURE_NAME = 12
    PERIOD = 13
    DEADLINE = 14
    OFFSET = 15
    START = 16
    PRIORITY = 17
    TIMEOUT = 18
    MODE = 19
    WAKEUP_REASON = 20
    ERROR = 21
    SOURCE_TYPE = 22
    SECONDARY_SOURCE_TYPE = 23
    GLOBAL_END_TIME = 24
    GLOBAL_START_TIME = 25
    FRAME_DURATION = 26
    ITERATION_DURATION = 27
    ASSIGNED_CPU = 28
    IO_SCAN_ENGINE_MODE = 29

    @property
    def label(self) -> str:
        """The field's name as the cluster stores it and a data node shows it."""
        return _TIMING_FIELD_LABELS[self - 1]


_TIMING_FIELD_LABELS = (
    "Expected End [f-1]",
    "Actual End [f-1]",
    "Finished Late? [f-1]",
    "Expected End [i-1]",
    "Actual End [i-1]",
    "Finished Late? [i-1]",
    "Expected Start [i]",
    "Actual Start [i]",
    "Expected Start [f]",
    "Actual Start [f]",
    "Source Name",
    "Structure Name",
    "Period",
    "Deadline",
    "Offset",
    "Start",
    "Priority",
    "Timeout",
    "Mode",
    "Wakeup Reason",
    "Error",
    "Source Type",
    "Secondary Source Type",
    "Global End Time",
    "Global Start Time",
    "Frame Duration",
    "Iteration Duration",
    "Assigned CPU",
    "I/O Scan Engine Mode",
)


class TunnelMode(StrEnum):
    """A loop tunnel's BASE aggregation mode -- ``dco class="lpTun"`` ONLY (a
    ``None`` ``Tunnel.mode`` means "not a loop tunnel", not "unknown"; every
    other tunnel kind -- lSR/rSR/lMax/csTun/seqTun/... -- never carries a
    mode). This is one of LabVIEW's two independent tunnel axes; the second is
    the orthogonal ``Tunnel.conditional`` modifier (see there). Decoded from
    the lpTun dco's own child elements (see ``parser/nodes/base.py::
    _lp_tun_mode``):

    - INDEXING: auto-index / auto-aggregate is ENABLED -- read directly from
      the ``innerLpTunDCO``'s ``objFlags`` bit ``0x400000`` (a second, older
      encoding uses an explicit ``<TunnelType>``). On an OUTPUT tunnel this
      builds an array element-by-element (element inner -> array outer); on an
      INPUT tunnel it indexes the array (array outer -> element inner). Same
      flag, opposite directions -- LabVIEW calls both "indexing".
    - LAST_VALUE: OUTPUT tunnel with indexing DISABLED (``innerLpTunDCO``
      present, index bit clear) -- passes only the FINAL iteration's value.
    - CONCATENATING: ``<TunnelType>02</TunnelType>`` -- concatenates all
      iterations' inputs into one array of the same dimension (rare).
    - PASSTHROUGH: INPUT tunnel with indexing disabled, or a plain non-loop
      pass-through -- same value in and out every iteration.

    The ``CONDITIONAL`` menu item is NOT a mode -- it is the orthogonal
    ``Tunnel.conditional`` flag that layers onto ANY output base mode
    (conditional last-value / conditional indexing / conditional concatenate).
    """

    INDEXING = "INDEXING"
    LAST_VALUE = "LAST_VALUE"
    CONCATENATING = "CONCATENATING"
    PASSTHROUGH = "PASSTHROUGH"


class TunnelTerminal(Terminal):
    """An outer or inner tunnel terminal on a StructureNode."""

    kind: Literal["tunnel"] = "tunnel"
    tunnel_type: str = ""  # "lSR", "rSR", "lpTun", "lMax", "caseSel"
    boundary: str = ""  # "outer" or "inner"
    paired_id: str | None = None  # matching terminal on other side
    # For case and disable structure inner tunnels: the owning frame's key
    # (``graph.operations.frame_key``, the frame's position). None for outer
    # tunnels and for every other structure's tunnels (loop/sequence/event).
    frame: str | int | None = None
    # Carried straight from the parsed Tunnel (construction.py) so
    # graph/operations.py::_tunnels_from_terminals can round-trip them onto
    # the rebuilt Tunnel -- see Tunnel.mode/conditional/condition_terminal_uid/
    # sr_initialized/sr_stack_depth for what each means and which tunnel_type
    # populates it (condition_terminal is the qualified condition_terminal_uid).
    mode: TunnelMode | None = None
    conditional: bool = False
    condition_terminal: str | None = None
    sr_initialized: bool | None = None
    sr_stack_depth: int | None = None
    # Position of the frame an inner tunnel terminal sits in (see
    # ``Tunnel.frame_position``); ``frame`` above is set only for case and
    # disable structures.
    frame_position: int | None = None


class Tunnel(BaseModel):
    """A tunnel connecting structure outer/inner terminals."""

    outer_terminal_uid: str
    inner_terminal_uid: str
    tunnel_type: str  # "lSR", "rSR", "lpTun", "lMax", "caseSel", etc.
    paired_terminal_uid: str | None = None
    # Loop-tunnel BASE aggregation mode -- populated ONLY for ``tunnel_type ==
    # "lpTun"`` (see TunnelMode); None for every other tunnel_type.
    mode: TunnelMode | None = None
    # Orthogonal "Conditional" modifier (LabVIEW's Conditional menu item) --
    # True when an OUTPUT tunnel aggregates/keeps a value only on iterations
    # where a per-iteration boolean holds. Layers onto ANY base mode (see
    # TunnelMode); read from the lpTun dco's ``<IsConditional>True``. False for
    # non-conditional and for input tunnels (indexing has no conditional).
    conditional: bool = False
    # A Conditional tunnel's condition terminal -- the Boolean input inside the
    # loop that decides, per iteration, whether this tunnel takes the value.
    # The file links them through the lpTun's ``<LpTunConditionDCO>``; this is
    # the inner face of that condition dco. None when not Conditional.
    condition_terminal_uid: str | None = None
    # Shift-register STRUCTURE, not bits -- populated ONLY on the matching
    # tunnel_type, None on every other one:
    # - sr_initialized: True when this lSR tunnel's outer terminal carries an
    #   external wire (a value feeding the register before the loop starts).
    #   Set on tunnel_type == "lSR" tunnels only.
    sr_initialized: bool | None = None
    # - sr_stack_depth: this rSR's shift-register depth (len(lsrDCOList)) --
    #   1 for a normal (unstacked) shift register, N for an N-deep stacked
    #   one. Set on tunnel_type == "rSR" tunnels only.
    sr_stack_depth: int | None = None
    # Position, in its structure's frame list, of the frame this tunnel's inner
    # face sits in. Set for the structures whose inner faces are per frame
    # (Event, Sequence); None elsewhere.
    frame_position: int | None = None
    # - feedback_link_uid: the Feedback Node a ``tunnel_type == "initFeedback"``
    #   tunnel is the initializer of, as the heap links them: the ``<rsrDCO>`` uid
    #   the Feedback Node's own output terminal (``FeedbackNode.link_uid``) also
    #   carries. None on every other tunnel_type.
    feedback_link_uid: str | None = None


class PropertySegment(BaseModel):
    """One step of a property row's path: its name, PropItemCode and declared
    type (the ``TypeID(n)`` text of ``dataTypeDesc``; None when absent)."""

    name: str
    code: int
    data_type_desc: str | None = None
    # The ``TypeID(n)`` text of the step's ``omidTypeDesc`` (the class of the
    # object the step reads from) and, once the VI's types are read, that class as a
    # type (the child of the VoidBlock it names); None when absent.
    omid_type_desc: str | None = None
    class_type: LVType | None = None


class PropertyDef(BaseModel):
    """One Property Node row: the path of the property it reads or writes.

    ``segments`` holds one entry per path step, in order -- a plain property
    (``Value``) has one, a nested one (``Label.Text``) has two. ``name`` is the
    segment names joined with ``.``."""

    segments: list[PropertySegment]

    @property
    def name(self) -> str:
        return ".".join(seg.name for seg in self.segments)


# ============================================================
# Frame types (Pydantic) — shared between graph nodes and codegen
# ============================================================


class SelectorRange(BaseModel):
    """One selector range a case frame matches, from SelectRangeArray32.

    A frame can match several: a single value (``start == end``, e.g. ``3``),
    a closed range (``start..end``, e.g. ``3..10``), or an open range
    (``open_start``/``open_end`` for ``..5`` / ``3..``). LabVIEW reconstructs
    the selector label from these live — there is no stored per-frame label —
    so we preserve them faithfully for the renderer to format by type
    (enum item names, quoted strings, ``a, b``, ``a..b``)."""

    start: int
    end: int
    open_start: bool = False  # "..end" — no lower bound
    open_end: bool = False  # "start.." — no upper bound

    @property
    def is_single(self) -> bool:
        return self.start == self.end and not self.open_start and not self.open_end


class StringRange(BaseModel):
    """One range of a string selector, ``"a".."c"``.

    NI's help (https://www.ni.com/docs/en-US/bundle/labview/page/lvhowto/case_selector_values.html,
    "String ranges"): "A range of a..c includes all strings beginning with a or
    b, but not c. String ranges are case sensitive ... LabVIEW uses ASCII values
    to determine a string range." The forum thread quoting the help adds "A range
    of a..c,c includes the ending value of c"
    (https://forums.ni.com/t5/LabVIEW/Range-of-strings-as-a-case-element-is-not-inclusive/m-p/1305758),
    and https://lavag.org/topic/20011-string-case-selector-range/ shows the
    string ``"9"`` missing ``"0".."9"``. So a string matches when
    ``start <= string < end``, compared by character code. ``None`` is an open
    side: no bound there."""

    start: str | None
    end: str | None


class Frame(BaseModel):
    """Base frame — common fields for any structure frame."""

    model_config = {"arbitrary_types_allowed": True}

    uid: str | None = None
    inner_node_uids: list[str] = []
    # This frame's own saved background fill ("right-click > Background
    # Color" in the editor), decoded from its own ``<diag>``'s DIRECT-CHILD
    # ``<bgColor>`` (``parser.utils.heap_color``) — never a descendant's,
    # which could belong to a nested comment/attachment box instead. None
    # when absent/unparseable (falls back to the theme default fill).
    bg_color: str | None = None


class CaseFrame(Frame):
    """A frame in a case structure — selected by a selector value."""

    selector_value: str | int = 0
    is_default: bool = False
    # Faithful selector ranges from SelectRangeArray32 (numeric/enum
    # selectors). Empty for the default frame, booleans, and strings —
    # there ``selector_value`` already holds the display token. The renderer
    # formats these against the selector's resolved type.
    selector_ranges: list[SelectorRange] = []
    # Faithful selector strings for STRING selectors (a frame can match
    # several, e.g. ``"jpe", "jpeg", "jpg"``). Empty for non-string frames and
    # the default frame — there ``selector_value``/``selector_ranges`` carry
    # the token. ``selector_value`` holds the first string as the unique key.
    selector_strings: list[str] = []
    # The ranges (``"0".."9"``) of a STRING selector frame, beside its single
    # strings above.
    selector_string_ranges: list[StringRange] = []
    # For a Boolean selector: the value this frame matches (True or False). None
    # for every other selector type.
    boolean_value: bool | None = None
    # For an error-cluster selector: whether this is the "No Error" frame (the one
    # that matches status False).
    is_no_error: bool = False
    # A Conditional Disable frame's condition as its label shows it; None for the
    # frame with no condition (the default one) and for every other frame.
    condition: str | None = None


class SequenceFrame(Frame):
    """A frame in a flat or stacked sequence — executes in order."""

    index: int = 0


class SequenceLocal(BaseModel):
    """A Stacked Sequence's sequence local: a value one frame writes and later
    frames read. The file lists one terminal per frame; ``frame_terminal_uids``
    keeps that order, so the list position is the frame index."""

    uid: str
    frame_terminal_uids: list[str] = []


class FrameEvent(BaseModel):
    """One event an Event Structure frame handles (an ``EventSpec`` of the
    file). A frame of a structure saved before LabVIEW 10, which stores no
    ``EventSpec``, has one ``FrameEvent`` per control it names (``type_code``
    None), or, for a frame with no control, one with every field unset: the file
    records no event for it."""

    # The event's type code, as the file stores it; None when the file stores
    # none. It names the event even where the event-type table has no name.
    type_code: int | None = None
    # The front-panel object (``ddo`` uid) of the control the event comes from,
    # as the file stores it; None for an event with no control (Timeout, Panel
    # Close?).
    source_ddo_uid: str | None = None
    # The same control as a terminal of the VI (an ``FPTerminal`` id), set when
    # the graph is built; None when the event has no control or the VI has no
    # terminal for it.
    source_terminal_id: str | None = None
    # A dynamic event's position among the rows of the registration the structure's
    # dynamic terminal carries (1-based), as the file stores it; None for a static
    # event (stored as 0).
    dyn_index: int | None = None
    # The registered row's name (``Label`` of a plain registration's row,
    # ``Field.Label`` for a cluster of registrations), set when the graph is built;
    # None when the event is not a dynamic User Event or the type has no such row.
    dynamic_name: str | None = None
    # The event's part of its frame's label (``"<Control>": <EventType>``,
    # ``Timeout``), set by the parser; empty when the event has no control and no
    # type code, except for the event of a frame whose file records none, which
    # carries the not-recorded text.
    label: str = ""
    # The event's ``source`` as the file stores it (``EventSourceKind`` names the
    # four values the corpus has); None when the file stores none.
    source_code: int | None = None
    # Edit Events "Lock panel until the event case completes" (bit 0x1 of
    # ``regFlags``); None when the file stores no ``regFlags``.
    lock_panel: bool | None = None
    # The ``regFlags`` bits other than the lock-panel bit, as the unsigned 32-bit
    # number the file stores them in (0 when none, or when there is no
    # ``regFlags``).
    reg_flags_other: int = 0

    @property
    def source(self) -> EventSourceKind | None:
        """``source_code`` as a member; None for an absent or unlisted value."""
        return event_source_kind(self.source_code)


class EventFrame(Frame):
    """A frame in an Event Structure — handles ONE registered event.

    Unlike a case frame, the active frame is chosen at RUNTIME by whichever
    event actually fires — there is no fixed selector wire/value, so this
    carries a display ``event_label`` instead of ``selector_value``.

    LabVIEW stores a per-frame label only for the frame it last displayed in
    the editor (heap ``selString``/``dIdx``) — there is no per-frame label
    table like a case's dataspace ``SelectorTable``. That ONE frame's label
    is the faithful, LabVIEW-rendered text (e.g. ``[3] "Control": Value
    Change`` or ``[0] Timeout``, brackets included — LabVIEW's own
    convention). Every OTHER frame's label is RECONSTRUCTED from its
    ``EventSpec`` heap entry (source control caption + event-type name, when
    both are resolvable) in the same bracketed format; an unresolvable
    control or an unconfirmed event-type code degrades gracefully rather
    than fabricating a name (see parser/nodes/event.py).
    """

    # Positional frame index (order in the Event Structure's frame list). The
    # active frame is chosen at runtime, so there is no selector_value; like
    # every frame, an event frame is addressed by its position in its
    # structure.
    index: int = 0
    event_label: str = ""
    # Every event the frame handles, in the order the file lists them (a frame
    # can handle several, e.g. a Value Change on each of a few controls).
    # ``event_label`` names only the last of them.
    events: list[FrameEvent] = []


# ============================================================
# Utilities
# ============================================================

# LabVIEW's conventional short token for the numeric family + Boolean/Path —
# shared by the renderer's glyph labels (render/style.py's ``_TYPE_REPR``,
# terminal-icon text like a wire tooltip's "DBL"/"I32" box) AND
# ``LVType.type_descriptor()``'s faithful text label. These read identically in
# both contexts; String/Variant diverge (a glyph reads "abc"/"Var", a
# faithful text label reads the full word) and stay defined separately in
# each consumer — see ``SCALAR_TYPE_DESCRIPTOR`` below and ``render/style.py``.
_NUMERIC_TYPE_DESCRIPTOR: dict[str, str] = {
    "NumFloat64": "DBL",
    "NumFloat32": "SGL",
    "NumFloatExt": "EXT",
    "NumComplex64": "CSG",
    "NumComplex128": "CDB",
    "NumComplexExt": "CXT",
    "NumInt8": "I8",
    "NumInt16": "I16",
    "NumInt32": "I32",
    "NumInt64": "I64",
    "NumUInt8": "U8",
    "NumUInt16": "U16",
    "NumUInt32": "U32",
    "NumUInt64": "U64",
    **{name: "TF" for name in sorted(BOOLEAN_TYPE_NAMES)},
    "Path": "Path",
}

# The full faithful-label scalar map used by ``LVType.type_descriptor()`` — the
# shared numeric/Boolean/Path table plus the non-numeric tokens spelled out
# in full (a text label reads "String"/"Variant", never the glyph
# abbreviation "abc"/"Var" — see ``render/style.py::_TYPE_REPR`` for that).
SCALAR_TYPE_DESCRIPTOR: dict[str, str] = {
    **_NUMERIC_TYPE_DESCRIPTOR,
    **{name: "String" for name in sorted(STRING_TYPE_NAMES)},
    "Variant": "Variant",
    "LVVariant": "Variant",
}

_LV_TO_PYTHON_TYPE: dict[str, str] = {
    "NumInt8": "int",
    "NumInt16": "int",
    "NumInt32": "int",
    "NumInt64": "int",
    "NumUInt8": "int",
    "NumUInt16": "int",
    "NumUInt32": "int",
    "NumUInt64": "int",
    **{name: "float" for name in sorted(REAL_FLOAT_TYPE_NAMES)},
    **{name: "complex" for name in sorted(COMPLEX_TYPE_NAMES)},
    **{name: "str" for name in sorted(STRING_TYPE_NAMES)},
    **{name: "bool" for name in sorted(BOOLEAN_TYPE_NAMES)},
    "Path": "Path | None",
    "Variant": "Any",
    "LVVariant": "Any",
    "Refnum": "Any",
    "Void": "None",
}


# Control-type -> LVType, a module constant (immutable LVType literals) —
# built once, like ``_CONTROL_FAMILY_KIND`` above, not per call.
_CONTROL_TYPE_TO_LVTYPE: dict[str, LVType] = {
    "stdPath": LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Path"),
    "stdString": LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String"),
    "stdBool": LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Boolean"),
    "stdNum": LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumFloat64"),
    "stdDBL": LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumFloat64"),
    "stdI32": LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32"),
    "stdI16": LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt16"),
    "stdU32": LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumUInt32"),
    "stdU16": LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumUInt16"),
}


def control_type_to_lvtype(control_type: str) -> LVType | None:
    """Map a LabVIEW control type to LVType."""
    return _CONTROL_TYPE_TO_LVTYPE.get(control_type)


def _strip_typedef_stem(typedef_name: str) -> str:
    """The type's own display name from a possibly library-qualified
    ``typedef_name``: drop everything before the last ``:`` qualifier and
    strip a ``.ctl`` control-file extension. UNLIKE ``derive_python_name``,
    this is never mangled into a Python identifier — it's a LabVIEW label
    (``type_descriptor()``), not a codegen type name, so spaces/punctuation in the
    type's own name are kept verbatim (mirrors the stripping convention in
    ``graph/construction.py``'s ``_format_lv_type_for_display``)."""
    return typedef_name.rsplit(":", 1)[-1].replace(".ctl", "")


def leading_element(value: object) -> object:
    """The first element of a decoded array value, however many dimensions it
    has: a multi-dimensional array's value is lists nested one level per
    dimension (see ``parser.vi._decode_element``), so this walks down the first
    entry of each. ``None`` when an empty array is reached; a value that is not a
    list (a scalar, or a cluster's dict) is returned as is."""
    while isinstance(value, list):
        value = value[0] if value else None
    return value


def unique_names(names: Iterable[str]) -> list[str]:
    """``names`` with each repeat made distinct by a `` (2)``, `` (3)`` suffix, in
    order -- a cluster may hold several fields with the same label, and a value
    keyed by field name needs one key per field."""
    seen: Counter[str] = Counter()
    result = []
    for name in names:
        seen[name] += 1
        result.append(name if seen[name] == 1 else f"{name} ({seen[name]})")
    return result


def contains_class_instance(lv_type: LVType | None) -> bool:
    """Whether ``lv_type`` is, or holds in a field, element, key or value, a class
    instance (a refnum naming a class)."""
    if lv_type is None:
        return False
    if lv_type.underlying_type == "Refnum" and lv_type.classname:
        return True
    return (
        contains_class_instance(lv_type.element_type)
        or contains_class_instance(lv_type.value_type)
        or any(contains_class_instance(f.type) for f in lv_type.fields or [])
    )


def keeps_default_bytes(lv_type: LVType | None) -> bool:
    """Whether a control's saved default of ``lv_type`` is kept as its stored bytes,
    to be decoded again where it is needed: a class instance's private data is
    known only once the class is loaded, and a cluster's or array's value is
    written from its decoded parts (``Terminal.default_structured``)."""
    return contains_class_instance(lv_type) or (
        lv_type is not None and lv_type.kind in (LVTypeKind.CLUSTER, LVTypeKind.ARRAY)
    )
