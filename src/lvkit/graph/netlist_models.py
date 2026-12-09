"""Netlist IR data model -- the dataclasses/enums that make up ``NetlistModule``.

Split out of ``netlist.py`` (the god-module holding both the IR and the
graph -> IR build walk) so the IR can be read/imported on its own. This is a
pure data-model module: no build logic, no rendering. ``netlist.py`` re-
exports every name here so existing ``from ...graph.netlist import
NetlistModule`` (etc.) call sites are unaffected.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, StrEnum
from typing import TYPE_CHECKING, Annotated, Any, ClassVar, TypeAlias

from pydantic import (
    Discriminator,
    Field,
    GetPydanticSchema,
    SerializationInfo,
    Tag,
    model_serializer,
    model_validator,
)
from pydantic_core import core_schema

from ..models import (
    DisableStructureKind,
    InPlaceBorderSide,
    LVTypeKind,
    ScalarValue,
    StructuredValue,
    TerminalDirection,
    TunnelMode,
)
from ..project_folders import project_relative, project_root
from ..terminal_default import DefaultBehavior
from .border_kind import (
    SEQUENCE_LOCAL_WORD,
    SHIFT_REGISTER_WORD,
    TUNNEL_WORD,
    BorderKind,
    ScopeTerminalSide,
    border_kind_of,
    border_side,
    border_word,
)
from .express_vi import ExpressConfiguration
from .interface_order import WiringRequirement
from .json_record import (
    JSON_FORMAT,
    JSON_KEY,
    OMIT,
    OMIT_DEFAULT,
    UNDECODED,
    JsonRecord,
    JsonSettings,
    json_for,
    kind_of,
    names_in,
    reason_field,
    unused_keys,
    verbose_requested,
    word_serializers,
)
from .json_types import LVTypeJson, TypeField
from .json_values import (
    SavedTagJson,
    ScalarOrStructuredField,
    TypedValueRecord,
    ValueField,
)
from .lvnet_unknown import UNKNOWN
from .models import FrontPanelFreeLabel, FrontPanelPane, VIHealth, VIProperties
from .netlist_events import NetlistEvent
from .node_kinds import NodeType
from .op_walk import ComponentPort
from .queries import ClassContext
from .structure_words import (
    CASE_WORD,
    FOR_LOOP_WORD,
    LOOP_WORDS,
    STRUCTURE_WORDS,
    WHILE_LOOP_WORD,
    structure_word,
    structure_word_parts,
)
from .type_words import DIRECTION_WORDS

# ============================================================
# The IR
# ============================================================

@dataclass(frozen=True)
class NodeTerminal(JsonRecord):
    """A wire whose source is a terminal of a node (EDA ``refdes.pin``):
    ``node_uid`` is the node's own uid (``NetlistInstance.uid``), ``name`` the
    terminal's resolved name (``None`` when it has none) and ``index`` its index
    on the node (``None`` for a node written without terminal lines, a local
    variable, whose text does not carry it). ``path`` is the cluster-level names
    down to a nested Bundle / Unbundle By Name element (empty for any other
    terminal).
    The node's name and its ``#n`` count are computed by ``netref_text``."""

    node_uid: Annotated[str, Field(alias="node")]
    name: Annotated[str | None, Field(alias="terminal")]
    index: int | None = None
    path: tuple[str, ...] = field(default=(), metadata={"json": OMIT_DEFAULT})
    description: str = field(default="", compare=False, metadata={"json": OMIT_DEFAULT})

    def _written_extra(
        self, written: dict[str, Any], info: SerializationInfo
    ) -> dict[str, Any]:
        """The name of the node the wire comes from, beside its uid."""
        node_name = names_in(info).names_by_uid.get(self.node_uid)
        if node_name is None:
            return written
        return {"node": written.pop("node"), "name": node_name, **written}

    @classmethod
    def _shape_schema(cls, written: dict[str, Any]) -> None:
        super()._shape_schema(written)
        properties = written["properties"]
        written["properties"] = {
            "node": properties["node"],
            "name": {"type": "string"},
            **{k: v for k, v in properties.items() if k != "node"},
        }

    @model_validator(mode="before")
    @classmethod
    def _read_node_name(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if k != "name"}
        return data


@dataclass(frozen=True)
class StructureTerminal(JsonRecord):
    """A wire whose source is a structure's own border: ``structure_uid`` is the
    structure's own uid (``NetlistScope.uid``), ``kind`` which border it is and
    ``ordinal`` the border's number among its kind (``None`` for a kind that has one
    only). JSON writes the border by lvnet's words: the word of its terminal line
    (``tunnel``, ``shift-register``, ``i``), the way it faces where one word covers
    both, and the structure's own word beside its uid. The structure's word
    (``case``, ``loop``, ...) and the text are computed by ``netref_text``."""

    structure_uid: Annotated[str, Field(alias="structure")]
    kind: BorderKind
    ordinal: int | None = field(default=None, metadata={"json": OMIT_DEFAULT})
    description: str = field(default="", compare=False, metadata={"json": OMIT_DEFAULT})
    # A stacked shift register's earlier element read: ``shift<k>-back<back>``
    # (0 is the register's own ``shift<k>``).
    back: int = field(default=0, metadata={"json": OMIT_DEFAULT})

    def _written_extra(
        self, written: dict[str, Any], info: SerializationInfo
    ) -> dict[str, Any]:
        """The structure's word, and the border's word and way of facing."""
        shown = {"structure": written.pop("structure")}
        words = names_in(info).structure_word_by_uid
        if self.structure_uid in words:
            shown["structure_kind"] = words[self.structure_uid]
        shown["kind"] = border_word(self.kind)
        side = border_side(self.kind)
        if side is not None:
            shown["direction"] = side.value
        written.pop("kind")
        return {**shown, **written}

    @classmethod
    def _shape_schema(cls, written: dict[str, Any]) -> None:
        super()._shape_schema(written)
        properties = written["properties"]
        shown = {
            "structure": properties["structure"],
            "structure_kind": {"enum": sorted(STRUCTURE_WORDS)},
            "kind": {"enum": sorted({border_word(kind) for kind in BorderKind})},
            "direction": {"enum": [side.value for side in ScopeTerminalSide]},
        }
        written["properties"] = {
            **shown,
            **{k: v for k, v in properties.items() if k not in shown},
        }

    @model_validator(mode="before")
    @classmethod
    def _read_border(cls, data: Any) -> Any:
        if not isinstance(data, dict) or not isinstance(data.get("kind"), str):
            return data
        side = data.get("direction")
        kind = border_kind_of(
            data["kind"],
            None if side is None else ScopeTerminalSide(side),
            data.get("structure_kind"),
        )
        return {
            k: v for k, v in data.items() if k not in ("structure_kind", "direction")
        } | {"kind": kind}


@dataclass(frozen=True)
class FeedbackRef(JsonRecord):
    """A wire whose source is a Feedback Node's output: ``feedback_uid`` is the
    node's own uid (``NetlistFeedback.uid``). The text is the node's net
    (``fb<k>``), computed by ``netref_text``."""

    feedback_uid: Annotated[str, Field(alias="feedback")]
    description: str = field(default="", compare=False, metadata={"json": OMIT_DEFAULT})


@dataclass(frozen=True)
class ControlRef(JsonRecord):
    """A wire whose source is a front-panel control: ``name`` is its label,
    ``terminal_uid`` its terminal on the block diagram and ``front_panel_uid`` its
    object on the front panel. Two controls with one label are told apart by
    ``front_panel_uid``, written ``#<uid>`` after the label."""

    name: Annotated[str, Field(alias="control")]
    terminal_uid: str | None
    front_panel_uid: str | None = None
    description: str = field(default="", compare=False, metadata={"json": OMIT_DEFAULT})


@dataclass(frozen=True)
class ConstantRef(TypedValueRecord):
    """A wire whose source is a constant. ``constant_uid`` is the constant's own
    uid (``NetlistConstant.uid``), which the handle of a constant with its own line
    is found by (``None`` for a literal read from text that names no uid).
    ``value`` is the constant's decoded value of type ``lv_type`` (``None`` when its
    type is not known), which every view writes through
    ``lvnet_value_write.value_text``. ``display_format`` is the printf-style format
    the constant is shown with, when the file stores one; ``label`` the text of its
    label, shown or hidden; ``unit_label`` the unit a number with units is shown with
    (``mm``), and ``unit_label_visible`` whether it is shown."""

    constant_uid: Annotated[str | None, Field(alias="constant")]
    value: ValueField
    lv_type: TypeField
    display_format: str | None = None
    label: str | None = None
    unit_label: str | None = None
    unit_label_visible: bool = False
    description: str = field(default="", compare=False, metadata={"json": OMIT_DEFAULT})


@dataclass(frozen=True)
class UnresolvedRef(JsonRecord):
    """A wire from a producer the diagram names but this module does not hold:
    the node's name and the terminal as the wire carries them."""

    node_name: Annotated[str, Field(alias="unresolved")]
    terminal: str
    description: str = field(default="", compare=False, metadata={"json": OMIT_DEFAULT})


# One net reference: the closed set of things a wire's source can be.
def _net_ref_tag(value: Any) -> str | None:
    """Which member of ``NetRef`` ``value`` is: the key each member names its
    producer by."""
    if isinstance(value, dict):
        return next((k for k in _NET_REF_KEYS if k in value), None)
    return _NET_REF_KEYS_BY_CLASS.get(type(value))


_NET_REF_KEYS_BY_CLASS: dict[type, str] = {
    NodeTerminal: "node",
    StructureTerminal: "structure",
    FeedbackRef: "feedback",
    ControlRef: "control",
    ConstantRef: "constant",
    UnresolvedRef: "unresolved",
}
_NET_REF_KEYS = tuple(_NET_REF_KEYS_BY_CLASS.values())
# The classes of ``NetRef``, for ``isinstance``.
NET_REF_CLASSES = (
    NodeTerminal
    | StructureTerminal
    | FeedbackRef
    | ControlRef
    | ConstantRef
    | UnresolvedRef
)

NetRef = Annotated[
    Annotated[NodeTerminal, Tag("node")]
    | Annotated[StructureTerminal, Tag("structure")]
    | Annotated[FeedbackRef, Tag("feedback")]
    | Annotated[ControlRef, Tag("control")]
    | Annotated[ConstantRef, Tag("constant")]
    | Annotated[UnresolvedRef, Tag("unresolved")],
    Discriminator(_net_ref_tag),
]


@dataclass(frozen=True)
class NetlistTerminalBinding(JsonRecord):
    """One input PORT on an instance: its declared name, its own faithful
    type, and how it's bound -- wired to a driver (``net``) or, since Phase A
    (lvnet ``default <value>`` -- see ``docs/_internal/design/netlist-
    language.md`` §4.1), genuinely unwired (``net is None``, ``default``
    carries what the callee records for the input).

    Verilog ``.port(net)`` / VHDL ``port => signal`` / Python-kwargs named-
    terminal association -- rendered as ``terminal=net`` (see
    ``instance_line``, which only ever sees a wired binding -- ``net is not
    None`` -- since that helper/``netlist_to_dict`` filter to those;
    ``render_lvnet`` renders every binding, wired or not, per §3/§4).
    ``name`` is the input terminal's own name (``display_name or name``, ``None``
    when it has none -- for an nMux/decompose LIST terminal ``display_name`` IS
    the real field name, stamped once at load time; see
    ``_component_terminal_name``), NOT the source net's name. ``lv_type`` is this
    terminal's OWN type (``None`` when the VI records none), present on every
    binding wired or not (lvnet §3: "never dropped"). ``index``
    is the terminal's index on its node, ``path`` the cluster-level names down to
    a nested Bundle / Unbundle By Name element (empty for any other terminal).

    ``default`` is populated ONLY when ``net is None`` -- the value or documented
    behaviour the callee records for the input (``instance_default``), the bare
    ``default`` when it records none, NEVER fabricated. ``inverted`` mirrors the
    INPUT terminal's own
    ``Terminal.inverted`` flag (the "Not" bubble LabVIEW draws directly on a
    Compound Arithmetic input -- that input is negated before the node's own
    operation runs, e.g. ``x AND NOT y``). Annotation ONLY, exactly like
    ``NetlistInstance.operation``: it changes how ``instance_line``/
    ``netlist_to_dict`` DISPLAY this binding, never the net's identity --
    ``net`` (and its ``bare``/``occurrence``) stays exactly what it would be
    uninverted, so net-name disambiguation and diffing are untouched.
    """

    name: str | None
    net: NetRef | None
    lv_type: TypeField = None
    default: DefaultValue | None = None
    inverted: bool = False
    # ``None`` for a node written without terminal lines (a local or global
    # variable), whose text does not carry it.
    index: int | None = None
    path: tuple[str, ...] = field(default=(), metadata={"json": OMIT_DEFAULT})
    # The terminal is hidden (objFlags bit 0x800000): it cannot be wired, so it has
    # no ``net`` and no ``default`` (spec §3, §4.1).
    hidden: bool = False
    # The position of this terminal's line among its node's lines in the text it was
    # read from, set by the reader on a node whose lines do not all carry ``@k``;
    # it orders those lines when written again.
    line_order: int | None = field(default=None, metadata={"json": "omit"})


class AccessMode(StrEnum):
    """Which end of a property or variable a node taps: a read (an output terminal)
    or a write (an input terminal)."""

    READ = "read"
    WRITE = "write"


class ScopeKind(StrEnum):
    """The kind of a structure; its keyword (``case-structure``, ``for-loop``) is
    ``structure_words.structure_word``'s."""

    CASE = "case"
    FOR = "for"
    WHILE = "while"
    SEQUENCE = "sequence"
    DISABLED = "disabled"
    EVENT = "event"
    INPLACE = "inplace"


@dataclass(frozen=True)
class NetlistPropertyAccess(JsonRecord):
    """One row of a Property Node: the property it reads or writes, correlated to
    its value terminal (``op_walk.correlate_property_terminals``).

    ``segments`` and ``codes`` hold one entry per step of the row's path (``Label``,
    ``Text``), each with the code the file stores for it; the segments joined with
    ``.`` are the property's name. ``index`` is the value terminal's index on the
    node. ``direction`` is a read for an output terminal and a write for an input
    one. ``net`` is the net the read produces or the write is fed by (``None`` only
    when a write is unwired). ``class_type`` is the class type the row stores when
    it differs from the node's reference type (``None`` when it is the same)."""

    direction: AccessMode
    net: NetRef | None
    index: int | None = 0
    segments: tuple[str, ...] = ()
    codes: tuple[int, ...] = ()
    class_type: LVTypeJson | None = None
    # See ``NetlistTerminalBinding.line_order``.
    line_order: int | None = field(default=None, metadata={"json": "omit"})


@dataclass(frozen=True)
class NetlistOutput(JsonRecord):
    """One output PORT on an instance: the net it produces, plus its own
    faithful type (lvnet §3/§10 -- a type is shown on EVERY terminal, wired
    or not, output ports included). Split out of a bare ``NetRef`` (Phase A)
    so ``render_lvnet`` can show ``out <terminal> : <Type>`` the same way an
    input terminal line does; ``netlist_to_dict`` keeps reading only ``.net``
    (see ``_collect_refs``/``instance_line``/``netlist_to_dict``), so its
    output is untouched.
    """

    net: NodeTerminal
    # Mirrors ``NetlistTerminalBinding.lv_type`` -- see there.
    lv_type: TypeField = None
    # Whether a wire leaves this output. A ``Void`` output nothing reads is a
    # dead connector-pane slot and is not shown; one that is read keeps its line.
    read: bool = False
    # The terminal is hidden (objFlags bit 0x800000), see ``NetlistTerminalBinding``.
    hidden: bool = False
    # See ``NetlistTerminalBinding.line_order``.
    line_order: int | None = field(default=None, metadata={"json": "omit"})


class LoopCondition(StrEnum):
    """How a loop's conditional terminal reads its Boolean: a While Loop (and a
    For Loop that shows a conditional terminal) stops when the Boolean is True
    (NI: "Stop if True") or when it is False (NI: "Continue if True"). The value
    is the item lvnet writes in the loop's ``stop`` setting."""

    STOP_IF_TRUE = "if-true"
    CONTINUE_IF_TRUE = "if-false"


class CompoundMode(StrEnum):
    """What a Compound Arithmetic node does with its inputs. The value is the
    item lvnet writes in the node's ``mode`` setting."""

    ADD = "add"
    MULTIPLY = "multiply"
    AND = "and"
    OR = "or"
    XOR = "xor"
    # A Compound Arithmetic node whose stored mode lvkit does not read.
    UNREAD = "?"


# ============================================================
# Node and structure settings (lvnet ``(<settings>)``, §3)
#
# One frozen dataclass per header kind; each field is one setting. The field name
# with ``_`` written ``-`` is the setting's name in lvnet and JSON, the field's
# type is the type of its value, and a field with a default is left out of the
# header while it holds that default. A field without a default is always
# written; ``None`` in one is written ``?`` (the file's value could not be read).
# ============================================================


class SettingForm(StrEnum):
    """How a settings field's value is written in lvnet (spec §2.2), declared on the
    field as ``metadata={"lvnet": <form>}``: a name as a quoted name token ``'…'``,
    a block-diagram uid as ``#<uid>``, terminal positions as ``[@0, @2..@4]`` (a run
    of three or more consecutive positions as ``@a..@b``), a type, a handle or an
    Express VI's configuration as its text, never quoted."""

    NAME = "name"
    UID = "uid"
    TYPE = "type"
    HANDLE = "handle"
    POSITIONS = "positions"
    CONFIGURATION = "configuration"


def _written_as(form: SettingForm) -> Any:
    """A settings field that defaults to ``None`` and is written as ``form``."""
    return field(default=None, metadata={"lvnet": form})


@dataclass(frozen=True, kw_only=True)
class NodeLabelSettings(JsonSettings):
    """The label and caption of any node (spec §7, "Label settings on every
    kind"): ``label`` is the text of the node's label, ``label_visible`` whether it
    is shown (written in verbose text only; ``None`` reads as shown, the only labels
    terse text writes) and ``caption`` the node's caption. Every kind's settings
    extend this, so one writer and one reader carry them for all."""

    label: str | None = None
    label_visible: bool | None = None
    caption: str | None = None


@dataclass(frozen=True, kw_only=True)
class RoleNodeSettings(NodeLabelSettings):
    """A node whose file marks which terminals are the object it acts on and which
    are its rows (spec §7): a Bundle or Unbundle By Name, an Event Data or Event
    Filter Node, the Unbundle / Bundle Elements, Array Index / Replace Elements and
    Map Get / Replace Value border nodes. ``object_`` (written ``object=``) is the
    positions of the terminals the node acts on and ``rows`` the positions of its
    rows; both are written in verbose text only, and both are ``None`` for a node
    that has no rows."""

    object_: tuple[int, ...] | None = _written_as(SettingForm.POSITIONS)
    rows: tuple[int, ...] | None = _written_as(SettingForm.POSITIONS)


@dataclass(frozen=True)
class EventNodeSettings(RoleNodeSettings):
    """An Event Data Node or an Event Filter Node: the label settings and the
    ``object=`` / ``rows=`` of a ``RoleNodeSettings``."""


@dataclass(frozen=True)
class SubviSettings(NodeLabelSettings):
    """A subVI call: ``polymorphic`` is the polymorphic VI the call was placed
    from, when the call runs one of its variants. ``pattern`` is the call's own
    connector-pane pattern id, written (verbose text) only when it differs from the
    one its ``uses:`` entry states."""

    polymorphic: str | None = _written_as(SettingForm.NAME)
    pattern: int | None = None


@dataclass(frozen=True)
class ExpressViSettings(NodeLabelSettings):
    """An Express VI call (spec §7): ``configuration`` is the value of every control
    of the copy saved in the calling VI that does not hold its type's default, a
    cluster by the controls' names (``None`` when every control holds its default).
    ``pattern`` is the call's own connector-pane pattern, written (verbose text)
    only when it differs from its ``uses:`` entry's (``SubviSettings``)."""

    json_kind: ClassVar[str | None] = "express-vi"

    configuration: ExpressConfiguration | None = _written_as(
        SettingForm.CONFIGURATION
    )
    pattern: int | None = None


@dataclass(frozen=True)
class FunctionSettings(RoleNodeSettings):
    """A function: ``primitive_id`` is the id the file stores for it (verbose text
    only) and ``mode`` the operation a Compound Arithmetic node combines its
    inputs with (``CompoundMode.UNREAD`` when the file's mode is not one lvkit
    reads, ``None`` for any other function); ``unit_label`` is the unit a Convert
    Unit node converts to, as drawn on it (``None`` for any other function). Each
    option word is a right-click option the function stores in its own object
    flags (``data/function_options.json``), written when it differs from the value
    of a newly placed node and ``None`` otherwise."""

    json_kind: ClassVar[str | None] = "function"

    primitive_id: int | None = None
    mode: CompoundMode | None = None
    unit_label: str | None = None
    regular_expression: bool | None = None
    convert_eol: bool | None = None
    read_lines: bool | None = None
    include_lower_limit: bool | None = None
    include_upper_limit: bool | None = None


@dataclass(frozen=True)
class ObjectNodeSettings(NodeLabelSettings):
    """A node attached to an object (spec §7): ``object`` is the text of what it is
    attached to, as the kind writes it: ``front-panel::'<label>'[#<uid>]``,
    ``this-vi``, ``this-application``, ``'<VI identity>'`` or ``?`` (a Property or
    Invoke Node linked to a control, a Local Variable, a VI Server reference, a
    control's terminal); ``'<global VI>'::front-panel::'<label>'`` (a Global
    Variable); ``'<library>'::'<variable>'`` (a Shared Variable). ``None`` for an
    unbound Property or Invoke Node."""

    object: str | None = _written_as(SettingForm.HANDLE)


@dataclass(frozen=True)
class PropertyNodeSettings(ObjectNodeSettings):
    """A Property Node: ``stored_class`` is the class name the node stores, quoted
    whole, written (verbose text only) when it differs from the class word of the
    node's reference type; ``object_method_id`` the object-model id the node stores
    (verbose text only)."""

    stored_class: str | None = _written_as(SettingForm.NAME)
    object_method_id: str | None = None


@dataclass(frozen=True)
class InvokeNodeSettings(ObjectNodeSettings):
    """An Invoke Node: ``stored_class``, ``method_code`` its code and
    ``object_method_id`` as on a Property Node (verbose text only); the node's
    method is its handle's name."""

    stored_class: str | None = _written_as(SettingForm.NAME)
    method_code: int | None = None
    object_method_id: str | None = None


@dataclass(frozen=True)
class BorderNodeSettings(RoleNodeSettings):
    """A border node of an In Place Element structure (spec §7): ``side`` is the half
    of its pair it is (``None`` when the file does not say), ``pair`` the pair
    object the file stores both halves with (``None`` when it stores none) and
    ``stored_class`` the class of a node lvkit does not map."""

    json_kind: ClassVar[str | None] = "border-node"

    side: InPlaceBorderSide | None
    pair: str | None = _written_as(SettingForm.UID)
    # The class the file stores, for a border node of a class lvkit does not map
    # (its name is then ``?``); ``None`` for a mapped one.
    stored_class: str | None = _written_as(SettingForm.NAME)


class CallingConvention(StrEnum):
    """A Call Library Function Node's calling convention (NI's dialog)."""

    STDCALL = "stdcall"
    C = "c"


class CallThread(StrEnum):
    """Where a Call Library Function Node's call runs: NI's "Run in UI thread" and
    "Run in any thread"."""

    UI = "ui"
    ANY = "any"


@dataclass(frozen=True)
class CallLibrarySettings(NodeLabelSettings):
    """A Call Library Function Node (spec §7): ``library`` is the path the file
    records for the library, written as it is stored (``None`` when the node records
    none and takes its path from a terminal), ``library_name`` the name typed in the
    node's setup when it is not the last part of that path, ``convention`` the
    calling convention and ``thread`` where the call runs (``None`` when the file
    gives none)."""

    json_kind: ClassVar[str | None] = "call-library"

    convention: CallingConvention
    library: str | None = None
    library_name: str | None = None
    thread: CallThread | None = None


@dataclass(frozen=True)
class FormulaSettings(NodeLabelSettings):
    """A Formula Node, an Expression Node or a free label: ``text`` is the node's
    whole text, one string (``None`` when the VI stores none)."""

    text: str | None = None


@dataclass(frozen=True)
class WhileLoopSettings(JsonSettings):
    """While Loop: ``stop`` is how its conditional terminal reads its Boolean
    (NI Structures reference, While Loop: "Stop if True" / "Continue if True")."""

    json_kind: ClassVar[str | None] = WHILE_LOOP_WORD

    stop: LoopCondition


@dataclass(frozen=True)
class ForLoopSettings(JsonSettings):
    """For Loop: ``stop`` is set only when the loop shows a conditional terminal
    (same meaning as on a While Loop). ``parallel`` is NI's "parallel For Loop
    iterations" option and ``parallel_instances`` NI's "Number of generated
    parallel loop instances", unset when the file does not record one (NI
    Structures reference, For Loop)."""

    json_kind: ClassVar[str | None] = FOR_LOOP_WORD

    stop: LoopCondition | None = None
    parallel: bool = False
    parallel_instances: int | None = None


@dataclass(frozen=True)
class CaseSettings(JsonSettings):
    """Case Structure: ``case_insensitive`` is NI's "Case Insensitive Match"
    option of a string selector (NI LabVIEW manual, "Creating a Case Structure
    to Execute Conditional Code")."""

    json_kind: ClassVar[str | None] = CASE_WORD

    case_insensitive: bool = False


@dataclass(frozen=True)
class FeedbackSettings(NodeLabelSettings):
    """Feedback Node: ``delay`` is the number of iterations it hands the value
    back across (``None`` when the file's depth could not be read)."""

    delay: int | None


@dataclass(frozen=True)
class FeedbackHeaderSettings(FeedbackSettings):
    """The settings of a ``feedback-node`` line as lvnet writes and reads them:
    ``initializer_on`` is the handle of the enclosing loop whose edge holds the
    node's initializer, when it sits there (spec §7). The model holds that loop's
    uid (``NetlistFeedback.initializer_on``); this view is never stored."""

    initializer_on: str | None = _written_as(SettingForm.HANDLE)


@dataclass(frozen=True)
class ShiftRegisterSettings(JsonSettings):
    """A shift register's state a diff compares: ``initialized`` is False when its
    initializer is unwired, ``depth`` how many elements it stacks."""

    initialized: bool = True
    depth: int = 1


class TunnelModeSetting(StrEnum):
    """The ``mode`` setting of a loop tunnel (spec §8.1): indexing disabled is not
    written, and on an output it is Last Value."""

    INDEXING = "indexing"
    CONCATENATING = "concatenating"


# The two modes a terminal's line writes; the other two (Last Value on an output,
# a plain tunnel on an input) are not written.
TUNNEL_MODE_SETTING = {
    TunnelMode.INDEXING: TunnelModeSetting.INDEXING,
    TunnelMode.CONCATENATING: TunnelModeSetting.CONCATENATING,
}


@dataclass(frozen=True)
class StructureTerminalSettings(JsonSettings):
    """The settings of a structure's terminal line (spec §8): ``hidden`` is a
    loop terminal hidden by Visible Items; ``mode`` and ``conditional`` are a loop
    tunnel's; ``depth`` a shift register's; ``frame`` the frame of a Stacked
    Sequence that wires a sequence local."""

    hidden: bool = False
    mode: TunnelModeSetting | None = None
    conditional: bool = False
    depth: int | None = None
    frame: int | None = None


@dataclass(frozen=True)
class SubdiagramSettings(JsonSettings):
    """The settings of a Disable structure's subdiagram line (spec §8.2): ``active``
    marks the subdiagram that runs (a Diagram Disable says it with ``enabled``)."""

    active: bool = False


@dataclass(frozen=True)
class TypeSpecializationSettings(JsonSettings):
    """The settings of a ``type-specialization`` line of a ``uses:`` entry (spec
    §7a): the subdiagram LabVIEW accepted for the copy's types."""

    subdiagram: int


@dataclass(frozen=True)
class SharedVariableSettings(NodeLabelSettings):
    """Shared Variable node: ``path`` is NI's "Path" of a network-published
    variable (Shared Variable Node Properties), unset for a single-process one."""

    json_kind: ClassVar[str | None] = "shared-variable"

    path: str | None = None


@dataclass(frozen=True)
class SharedVariableHeaderSettings(ObjectNodeSettings):
    """The settings of a ``shared-variable`` line as lvnet writes and reads them:
    ``object`` is the library and variable the node is attached to and ``path`` as on
    ``SharedVariableSettings``. This view is never stored."""

    path: str | None = None


@dataclass(frozen=True)
class ConstantSettings(JsonSettings):
    """A constant line's settings: ``label`` is the text of its label and
    ``label_visible`` whether it is shown (written in verbose text only; ``None``
    reads as shown, the only labels terse text writes); ``format`` is the
    printf-style format the file shows the constant with (``%.2f``, ``%x``);
    ``None`` when it stores none; ``unit_label`` is the unit a number with units is
    shown with (``mm``) and ``unit_label_visible`` whether it is shown (written in
    verbose text only)."""

    label: str | None = None
    label_visible: bool | None = None
    format: str | None = None
    unit_label: str | None = None
    unit_label_visible: bool = True


@dataclass(frozen=True)
class TerminalSettings(JsonSettings):
    """The settings of a node input or wire: ``inverted`` marks an input wired
    through its "Not" bubble; ``constant`` is the uid of the inline constant it is
    wired to, ``constant_label`` its hidden label's text, ``constant_format`` the
    format it is shown with, ``constant_unit_label`` the unit it is shown with and
    ``constant_unit_label_visible`` whether that is shown, and ``constant_type`` its
    type, the type text of a constant whose type is not the position's. ``hidden``
    marks a node terminal the node does not draw; ``property_code`` is the code of
    each segment of the Property Node row the terminal is, and ``class_type`` the
    class type the row stores when it differs from the node's reference type;
    ``dotnet_type`` is the assembly-qualified .NET type of a .NET node's terminal
    whose type word does not name it."""

    hidden: bool = False
    property_code: tuple[int, ...] = ()
    class_type: str | None = _written_as(SettingForm.TYPE)
    dotnet_type: str | None = _written_as(SettingForm.NAME)
    inverted: bool = False
    constant: str | None = _written_as(SettingForm.UID)
    constant_label: str | None = None
    constant_format: str | None = None
    constant_unit_label: str | None = None
    constant_unit_label_visible: bool = True
    constant_type: str | None = _written_as(SettingForm.TYPE)


class DisabledState(StrEnum):
    """The values of LabVIEW's Disabled property a control starts with (NI's
    DisabledEnum); the value is the item lvnet writes."""

    ENABLED = "enabled"
    DISABLED = "disabled"
    DISABLED_AND_GRAYED_OUT = "disabled-and-grayed-out"


class MechanicalAction(StrEnum):
    """A Boolean control's Mechanical Action, in the order of NI's values 0-5 (the
    Boolean shortcut menu, top left to bottom right); the value is the item lvnet
    writes."""

    SWITCH_WHEN_PRESSED = "switch-when-pressed"
    SWITCH_WHEN_RELEASED = "switch-when-released"
    SWITCH_UNTIL_RELEASED = "switch-until-released"
    LATCH_WHEN_PRESSED = "latch-when-pressed"
    LATCH_WHEN_RELEASED = "latch-when-released"
    LATCH_UNTIL_RELEASED = "latch-until-released"


@dataclass(frozen=True)
class FrontPanelSettings(JsonSettings):
    """The settings of a front-panel terminal line: the control's VI Server class
    (``class_``, or ``stored_class`` when lvkit's table has none for the stored
    front-panel class) and its array element's, the ``caption`` and whether it is
    shown, whether the control starts ``visible``, its starting ``disabled`` value, a
    Boolean's ``mechanical_action`` and the control's block diagram ``terminal`` uid;
    ``None`` is a value the file does not record, written ``?`` where a setting has
    a default of its own."""

    class_: str | None = _written_as(SettingForm.TYPE)
    element_class: str | None = _written_as(SettingForm.TYPE)
    stored_class: str | None = _written_as(SettingForm.NAME)
    element_stored_class: str | None = _written_as(SettingForm.NAME)
    caption: str | None = None
    caption_visible: bool = True
    unit_label: str | None = None
    unit_label_visible: bool = True
    visible: bool | None = True
    disabled: DisabledState | None = DisabledState.ENABLED
    mechanical_action: MechanicalAction | None = MechanicalAction.SWITCH_WHEN_PRESSED
    terminal: str | None = _written_as(SettingForm.UID)


@dataclass(frozen=True)
class PaneSettings(JsonSettings):
    """The settings of a ``pane#<uid>`` line: the text of the pane's label."""

    label: str | None = None


@dataclass(frozen=True)
class VISettings(JsonSettings):
    """The settings of the ``vi`` line: the ``Language`` of the VI's own ``vers``
    resource, as stored (``None`` when the file records none), and the text
    encoding its strings were decoded with."""

    language: int | None = None
    text_encoding: str | None = None


NodeSettings = (
    NodeLabelSettings
    | SubviSettings
    | ExpressViSettings
    | FunctionSettings
    | PropertyNodeSettings
    | InvokeNodeSettings
    | BorderNodeSettings
    | CallLibrarySettings
    | FormulaSettings
    | WhileLoopSettings
    | ForLoopSettings
    | CaseSettings
    | FeedbackSettings
    | ShiftRegisterSettings
    | StructureTerminalSettings
    | SubdiagramSettings
    | SharedVariableSettings
    | SharedVariableHeaderSettings
    | FeedbackHeaderSettings
    | ConstantSettings
    | TerminalSettings
    | FrontPanelSettings
    | VISettings
    | PaneSettings
    | TypeSpecializationSettings
)


InstanceSettings = Annotated[
    Annotated[FunctionSettings, Tag("function")]
    | Annotated[SharedVariableSettings, Tag("shared-variable")]
    | Annotated[BorderNodeSettings, Tag("border-node")]
    | Annotated[CallLibrarySettings, Tag("call-library")]
    | Annotated[ExpressViSettings, Tag("express-vi")],
    Discriminator(kind_of),
]

ScopeSettings = Annotated[
    Annotated[CaseSettings, Tag(CASE_WORD)]
    | Annotated[ForLoopSettings, Tag(FOR_LOOP_WORD)]
    | Annotated[WhileLoopSettings, Tag(WHILE_LOOP_WORD)],
    Discriminator(kind_of),
]


class NetlistInstanceKind(StrEnum):
    """Which §7 node-kind keyword an INSTANCE renders as in ``render_lvnet``
    -- an explicit discriminator off the ``GraphNode``
    SUBCLASS (``VINode``/``PrimitiveNode``/property-bearing/invoke-bearing/
    ``LocalVariableNode``/``InPlaceNode``/``FormulaNode``), never off
    ``qualified_name`` (which is set even for a plain primitive -- see
    ``_build_instance_gn``). CLOSED (§2-§10, fully rendered): ``SUBVI``,
    ``FUNCTION``. A Formula Node and an Expression Node write their script as
    the header's quoted component (§7); every other member is an OPEN construct
    (§17).
    """

    SUBVI = "subvi"
    EXPRESS_VI = "express-vi"
    FUNCTION = "function"
    PROPERTY_NODE = "property-node"
    INVOKE_NODE = "invoke-node"
    LOCAL_VARIABLE = "local-variable"
    VI_SERVER_REFERENCE = "vi-server-reference"
    GLOBAL_VARIABLE = "global-variable"
    SHARED_VARIABLE = "shared-variable"
    BORDER_NODE = "border-node"
    CALL_LIBRARY = "call-library"
    EVENT_DATA_NODE = "event-data-node"
    EVENT_FILTER_NODE = "event-filter-node"
    FORMULA_NODE = "formula-node"
    EXPRESSION_NODE = "expression-node"
    FREE_LABEL = "free-label"


class ReferenceTargetKind(Enum):
    """What a VI Server reference constant references."""

    THIS_VI = "This VI"
    THIS_APPLICATION = "This Application"
    # A Static VI Reference: the VI it names (``ReferenceTarget.vi``).
    STATIC_VI = "static VI"
    CONTROL = "control"
    # The reference's type does not name its class and it names no control.
    UNKNOWN = "?"


# The word a reference's target is written with. lvnet writes ``this-vi``,
# ``this-application`` and ``?`` as such, a control as ``front-panel::'<label>'`` and a
# static VI by its name; JSON says which of the two the target is.
REFERENCE_TARGET_WORDS = {
    ReferenceTargetKind.THIS_VI: "this-vi",
    ReferenceTargetKind.THIS_APPLICATION: "this-application",
    ReferenceTargetKind.STATIC_VI: "static-vi",
    ReferenceTargetKind.CONTROL: "control",
    ReferenceTargetKind.UNKNOWN: "?",
}


@dataclass(frozen=True)
class ReferenceTarget(JsonRecord):
    """What a VI Server reference constant references: the VI or the application
    (the class its type records), the front-panel ``control``, or, for a Static VI
    Reference, the VI ``vi`` it names."""

    kind: Annotated[ReferenceTargetKind, *word_serializers(REFERENCE_TARGET_WORDS)]
    control: ControlRef | None = None
    vi: str | None = None


# The keys of a node that only some kinds of node use (``json_for``).
_FOR_SETTINGS_KINDS = json_for(
    NetlistInstanceKind.FUNCTION,
    NetlistInstanceKind.SHARED_VARIABLE,
    NetlistInstanceKind.BORDER_NODE,
    NetlistInstanceKind.CALL_LIBRARY,
    NetlistInstanceKind.EXPRESS_VI,
)
_FOR_OBJECT_KINDS = json_for(
    NetlistInstanceKind.PROPERTY_NODE,
    NetlistInstanceKind.INVOKE_NODE,
)
_FOR_INVOKE = json_for(NetlistInstanceKind.INVOKE_NODE)
_FOR_PROPERTY = json_for(NetlistInstanceKind.PROPERTY_NODE)
_FOR_GLOBAL = json_for(NetlistInstanceKind.GLOBAL_VARIABLE)
_FOR_VARIABLE_ACCESS = json_for(
    NetlistInstanceKind.GLOBAL_VARIABLE,
    NetlistInstanceKind.SHARED_VARIABLE,
)
_FOR_SHARED = json_for(NetlistInstanceKind.SHARED_VARIABLE)
_FOR_REFERENCE = json_for(
    NetlistInstanceKind.VI_SERVER_REFERENCE,
    NetlistInstanceKind.LOCAL_VARIABLE,
    NetlistInstanceKind.PROPERTY_NODE,
    NetlistInstanceKind.INVOKE_NODE,
)
_FOR_SCRIPT = json_for(
    NetlistInstanceKind.FORMULA_NODE,
    NetlistInstanceKind.EXPRESSION_NODE,
    NetlistInstanceKind.FREE_LABEL,
)
_FOR_FUNCTION = json_for(NetlistInstanceKind.FUNCTION)
_FOR_SUBVI = json_for(NetlistInstanceKind.SUBVI)
_FOR_PANE_PATTERN = json_for(NetlistInstanceKind.SUBVI, NetlistInstanceKind.EXPRESS_VI)
_FOR_ROLES = json_for(
    NetlistInstanceKind.FUNCTION,
    NetlistInstanceKind.EVENT_DATA_NODE,
    NetlistInstanceKind.EVENT_FILTER_NODE,
    NetlistInstanceKind.BORDER_NODE,
)


@dataclass
class NetlistInstance(JsonRecord):
    """One node instance -- a primitive, SubVI call, or other leaf op."""

    uid: str  # trailing node UID (matches ElementChange.uid / SVG data-node)
    name: str  # node / subVI / primitive display name
    occurrence: int | None
    # one binding per input terminal (Phase A: all, wired)
    inputs: list[NetlistTerminalBinding]
    outputs: list[NetlistOutput]  # one entry per output terminal, in terminal order
    # Which §7 keyword this instance renders as in ``render_lvnet`` -- see
    # ``NetlistInstanceKind``. Defaults to ``FUNCTION``.
    kind: NetlistInstanceKind = NetlistInstanceKind.FUNCTION
    # The node's settings: ``FunctionSettings`` (Compound Arithmetic's mode),
    # ``SharedVariableSettings``, ``BorderNodeSettings``, ``CallLibrarySettings`` or
    # ``ExpressViSettings`` -- ``None`` for every instance without any.
    # Annotation ONLY: rendered as the lvnet ``(<settings>)`` group and carried in
    # JSON ``settings``, but never folds into ``name``/``NetRef`` -- net names and
    # occurrence tags stay what they are (an And and an Or Compound Arithmetic are
    # different COMPONENTS but must not become different NET-naming identities).
    settings: InstanceSettings | None = field(
        default=None, metadata=_FOR_SETTINGS_KINDS
    )
    # A Property Node's target object CLASS (e.g. "Bool", "Numeric", "VI" --
    # LabVIEW's own label under the node's icon) -- ``None`` for every other
    # instance kind. An Invoke Node's target object CLASS (e.g. "Library",
    # "VI Server") reuses this SAME field -- a Property Node is never an
    # Invoke Node, so the two never co-occur. Annotation ONLY, same
    # rendering/JSON treatment as ``operation`` above.
    object_name: str | None = field(
        default=None, metadata=_FOR_OBJECT_KINDS
    )
    # The object-model id a Property or Invoke Node stores (``oMId``), and an Invoke
    # Node's method code; ``None`` for every other instance kind.
    object_method_id: str | None = field(
        default=None, metadata=_FOR_OBJECT_KINDS
    )
    method_code: int | None = field(
        default=None, metadata=_FOR_INVOKE
    )
    # An Invoke Node's method name -- the entire meaning of the node --
    # ``None`` for every other instance kind.
    # A distinct concept from cpdArith's ``operation``, so it gets its own
    # field rather than overloading it. Parameter terminal NAMES are never
    # available (they live in the method's VI-server signature, not the VI
    # file) -- ``inputs``/``outputs`` stay numeric; this is the one thing we
    # CAN say faithfully about an invoke call. Annotation ONLY, same
    # rendering/JSON treatment as ``operation``/``object_name`` above.
    method_name: str | None = field(
        default=None, metadata=_FOR_INVOKE
    )
    # The callee's class/lib-qualified identity (``op.qualified_name``, e.g.
    # "TestResult.lvclass:addError.vi"; a dynamic-dispatch call = its declaring
    # parent class). Pass-THROUGH for consumers (render/diff/JSON) that want the
    # qualified label -- ``name`` stays BARE because it is this instance's
    # by-name lookup convenience and ``uid`` is the real identity key.
    # Annotation ONLY, same treatment as ``operation``/``object_name`` above;
    # never folds into ``name`` or net identities. Every node other than a call
    # of a VI is identified by its ``name``, which is also its ``qualified_name``.
    qualified_name: str | None = None
    # Accessed properties (Property Node only) -- empty for every other
    # instance. See ``NetlistPropertyAccess``.
    properties: list[NetlistPropertyAccess] = field(
        default_factory=list, metadata=_FOR_PROPERTY
    )
    # A global variable's Global VI, by its qualified name as the calling VI
    # records it (``name`` is the control read or written) -- ``None`` for every
    # other instance kind.
    global_vi: str | None = field(
        default=None, metadata=_FOR_GLOBAL
    )
    # Which end of the variable a global or Shared Variable node taps -- ``None``
    # for every other instance kind.
    access: AccessMode | None = field(
        default=None, metadata=_FOR_VARIABLE_ACCESS
    )
    # A Shared Variable's project library, by its qualified name as the calling VI
    # records it (``name`` is the variable) -- ``None`` for every other instance
    # kind, and for a Shared Variable whose library the VI does not record.
    library: str | None = field(
        default=None, metadata=_FOR_SHARED
    )
    # Why a Shared Variable's library link could not be read (the link-table
    # record for it did not decode) -- ``None`` for every other instance kind and
    # for a variable whose library is known.
    library_unreadable: str | None = field(
        default=None, metadata={**_FOR_SHARED, **reason_field(("library",))}
    )
    # What a VI Server reference constant references (``kind`` is
    # ``VI_SERVER_REFERENCE``) -- ``None`` for every other instance kind.
    reference: ReferenceTarget | None = field(
        default=None, metadata=_FOR_REFERENCE
    )
    # A Formula Node's or Expression Node's formula text -- ``None`` for every
    # other instance kind and for a node whose text the VI does not store where
    # lvkit reads it.
    script: str | None = field(
        default=None, metadata=_FOR_SCRIPT
    )
    # The node's label text, whether that label is shown (``False`` with no label)
    # and the node's caption (``NodeLabelSettings``).
    label: str | None = None
    label_visible: bool = False
    caption: str | None = None
    # A function's primitive id as the file stores it; ``None`` for every other
    # instance kind (``FunctionSettings.primitive_id``).
    primitive_id: int | None = field(
        default=None, metadata=_FOR_FUNCTION
    )
    # A function's right-click options by NI's name for each (``Read Lines``), each
    # as its object flags state it (``data/function_options.json``); empty for a
    # function without any and for every other instance kind.
    options: dict[str, bool] = field(
        default_factory=dict, metadata=_FOR_FUNCTION
    )
    # A subVI call's polymorphic VI, by its qualified name, when the call runs one
    # of its variants; ``None`` for every other call (``SubviSettings.polymorphic``).
    polymorphic: str | None = field(
        default=None, metadata=_FOR_SUBVI
    )
    # A subVI or Express VI call's connector-pane pattern id as the calling VI
    # records it: every slot of the callee's pane, so its unwired ``Void`` terminals
    # have no line. The call's line states it only when it differs from the one its
    # ``uses:`` entry states (the entry takes its callee's first call, in uid
    # order). ``None`` when the VI records none: every ``Void`` terminal is written.
    pattern: int | None = field(
        default=None, metadata=_FOR_PANE_PATTERN
    )
    # The positions of the terminals the node acts on and of its rows, as the file
    # marks them (``RoleNodeSettings``); empty for a node with no rows.
    object_terminals: tuple[int, ...] = field(
        default=(), metadata=_FOR_ROLES
    )
    row_terminals: tuple[int, ...] = field(
        default=(), metadata=_FOR_ROLES
    )

    def _written_owner(self) -> NetlistInstanceKind:
        return self.kind

    def __post_init__(self) -> None:
        if self.qualified_name is None:
            self.qualified_name = self.name


class ErrorCase(StrEnum):
    """What an error cluster selector's frame matches by its status: ``NO_ERROR``
    the status False, ``ERROR`` every error (status True)."""

    NO_ERROR = "no-error"
    ERROR = "error"


@dataclass(frozen=True)
class CaseMatch:
    """One value or range a case frame matches. ``low`` is the value (or the range's
    lower end) and ``high`` the range's upper end; a range has ``is_range`` set, with
    ``None`` for an open end (``..9``, ``7..``, ``..``). A value is an ``int`` for a
    number, enum or ring item or error code, a ``str`` for a string, and a ``bool``
    for a Boolean."""

    low: ScalarValue
    high: ScalarValue = None
    is_range: bool = False

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: Any, handler: Any
    ) -> dict[str, Any]:
        scalar = {"type": ["boolean", "integer", "number", "string", "null"]}
        return {
            "anyOf": [
                scalar,
                {
                    "type": "object",
                    "properties": {"from": scalar, "to": scalar},
                    "required": ["from", "to"],
                    "additionalProperties": False,
                },
            ]
        }

    @model_serializer(mode="plain")
    def _written(self) -> Any:
        """A value is written as it is, a range as ``{"from": low, "to": high}``."""
        if self.is_range:
            return {"from": self.low, "to": self.high}
        return self.low

    @model_validator(mode="before")
    @classmethod
    def _read(cls, data: Any) -> Any:
        if isinstance(data, cls):
            return data
        if isinstance(data, dict):
            return {"low": data["from"], "high": data["to"], "is_range": True}
        return {"low": data}


@dataclass
class NetlistFrame(JsonRecord):
    """One frame of a scope (a case's frame, an event's frame, a sequence's frame,
    or a loop's single implicit body). A frame is addressed by its place in the
    scope's ``frames``. JSON writes only the keys its structure's kind uses
    (``json_for``)."""

    body: list[NetlistItem]
    # A case's default frame, a Conditional Disable's default frame (the one with no
    # condition).
    is_default: bool = field(
        default=False, metadata=json_for(ScopeKind.CASE, ScopeKind.DISABLED)
    )
    # Whether the structure has an output tunnel, so that an empty frame still
    # routes a value through; computed from the tunnels, so JSON leaves it out.
    passthrough: bool = field(default=False, metadata={"json": OMIT})
    # A case frame's selector values and ranges, in the order the file stores them;
    # empty for a default frame that matches no value of its own. A frame of an
    # error cluster selector matches the codes here and its status by
    # ``error_case``.
    matches: tuple[CaseMatch, ...] = field(
        default=(), metadata=json_for(ScopeKind.CASE)
    )
    error_case: ErrorCase | None = field(
        default=None, metadata={**json_for(ScopeKind.CASE), "json": OMIT_DEFAULT}
    )
    # An error cluster selector's frame that matches every error code (a range open
    # at both ends).
    all_codes: bool = field(
        default=False, metadata={**json_for(ScopeKind.CASE), "json": OMIT_DEFAULT}
    )
    # A Sequence frame's or an Event Structure frame's index.
    index: int | None = field(
        default=None, metadata=json_for(ScopeKind.SEQUENCE, ScopeKind.EVENT)
    )
    # A Conditional Disable frame's condition; ``None`` for its default frame and
    # for every other frame.
    condition: str | None = field(default=None, metadata=json_for(ScopeKind.DISABLED))
    # The label text LabVIEW stores for the Event Structure frame it last displayed
    # (``[1] "Stop", "Quit": Value Change``, which names events of one type
    # together); ``None`` for every other frame, whose label the events give.
    displayed_label: str | None = field(
        default=None, metadata={**json_for(ScopeKind.EVENT), "json": OMIT_DEFAULT}
    )
    # An event frame's events, in the order the file lists them.
    events: list[NetlistEvent] = field(
        default_factory=list, metadata=json_for(ScopeKind.EVENT)
    )
    # A Disable structure's running subdiagram (``activeDiag``): a Diagram Disable's
    # enabled one, the one a Conditional Disable or Type Specialization takes.
    active: bool = field(default=False, metadata=json_for(ScopeKind.DISABLED))


class UnknownDefault(Enum):
    """The default of an unwired input or tunnel that nothing records."""

    UNKNOWN = "?"


def _behavior_word(behavior: DefaultBehavior) -> str:
    """A documented default's word in JSON: NI's text in lvnet's hyphen style
    (``entire-row-or-column``, ``previous-index-plus-1``)."""
    return behavior.value.replace("+", "plus").replace(" ", "-")


BEHAVIOR_WORDS = {behavior: _behavior_word(behavior) for behavior in DefaultBehavior}
BEHAVIOR_BY_WORD = {word: behavior for behavior, word in BEHAVIOR_WORDS.items()}

# What an unwired terminal holds: a value of its type, a documented behaviour, or
# nothing known.
DefaultContent: TypeAlias = StructuredValue | DefaultBehavior | UnknownDefault

if TYPE_CHECKING:
    DefaultContentField = DefaultContent
else:
    DefaultContentField = Annotated[
        Any,
        GetPydanticSchema(lambda _tp, _handler: core_schema.any_schema()),
        Field(exclude=True),
    ]


@dataclass(frozen=True)
class DefaultValue(TypedValueRecord):
    """What an unwired input or tunnel holds (LabVIEW's runtime default, never a
    Python literal): ``value`` is a decoded value of the terminal's type, a
    documented ``DefaultBehavior``, or ``UnknownDefault.UNKNOWN``;
    ``lv_type`` is the terminal's type. The text of ``value`` is
    written with that type (``lvnet_value_write.value_text``), and not at all when
    it is the type's default."""

    value: DefaultContentField
    lv_type: TypeField = None

    @classmethod
    def _shape_schema(cls, written: dict[str, Any]) -> None:
        super()._shape_schema(written)
        written["properties"]["kind"] = {"enum": ["value", "behavior", UNKNOWN]}
        written["properties"]["behavior"] = {"enum": sorted(BEHAVIOR_BY_WORD)}
        written["required"] = ["kind"]

    def _written_extra(
        self, written: dict[str, Any], info: SerializationInfo
    ) -> dict[str, Any]:
        if isinstance(self.value, DefaultBehavior):
            word = BEHAVIOR_WORDS[self.value]
            return {"kind": "behavior", **written, "behavior": word}
        if isinstance(self.value, UnknownDefault):
            return {"kind": UNKNOWN, **written}
        return {"kind": "value", **super()._written_extra(written, info)}

    @model_validator(mode="before")
    @classmethod
    def _read_typed_value(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        kind = data.get("kind")
        if kind not in ("value", "behavior", UNKNOWN):
            raise ValueError("not a default value")
        read = {k: v for k, v in data.items() if k not in ("kind", "behavior")}
        if kind == "behavior":
            read["value"] = BEHAVIOR_BY_WORD[data["behavior"]]
        elif kind == UNKNOWN:
            read["value"] = UnknownDefault.UNKNOWN
        else:
            return TypedValueRecord._read_typed_value.__func__(cls, read)  # type: ignore[attr-defined]
        return read


@dataclass(frozen=True)
class TunnelType(JsonRecord):
    """The type a structure's tunnel is declared with (lvnet §8.1); ``None`` when
    the file does not say."""

    lv_type: TypeField = None


@dataclass(frozen=True)
class GammaCase(JsonRecord):
    """One frame's contribution to a gamma merge (see ``GammaMerge``):
    ``source`` is that frame's real producer net, or the tunnel's type
    ``DefaultValue`` when the frame left it unwired (LabVIEW routes the type default
    through, per LV's own "use default if unwired" tunnel semantics -- never
    omitted, never fabricated as a wire that doesn't exist). ``position`` is the
    frame's place in the scope's ``frames``.
    """

    source: NetRef | DefaultValue
    position: int


@dataclass(frozen=True)
class GammaMerge(JsonRecord):
    """A case structure's OUTPUT tunnel, modeled as Gated-SSA's classic
    gamma node: ONE named net (``case{id}.out{k}``) governed by the case's
    selector, carrying exactly one source PER FRAME -- never a single
    hop-through producer (netlist.py's finding #1: which frame actually
    supplies the value is selector-dependent at runtime, so a case output
    tunnel is a genuine multi-producer merge, not a single wire). ``net`` is
    the SAME reference a downstream consumer's ``NetlistTerminalBinding``/
    ``BoundaryOutput`` resolves to via ``_resolve_source_gn``. ``selector`` is
    the net wired to the case's selector terminal (``None`` when it is unwired):
    the source of the ``in selector`` line of the structure's block.
    """

    json_kind: ClassVar[str | None] = TUNNEL_WORD

    net: StructureTerminal
    selector: NetRef | None
    cases: list[GammaCase]


@dataclass(frozen=True)
class MuMerge(JsonRecord):
    """A loop shift register modeled as Gated-SSA's classic mu node: ONE
    named net (``loop{id}.shift{k}``) carrying the recurrence across
    iterations -- ``init`` (the value before the first iteration) and
    ``recur`` (the value fed back for the NEXT iteration). ``net`` is the
    SAME reference a downstream reference resolves to via ``_resolve_source_gn``
    -- a node INSIDE the loop reading the LEFT (``lSR``) terminal, or --
    rarer -- a consumer OUTSIDE the loop reading the RIGHT (``rSR``)
    terminal directly (see ``_is_mu_shift_register_read_gn``).

    ``recur`` is the source wired into the RIGHT (``rSR``) terminal inside the
    loop, or ``None`` when the shift register is genuinely never written to -- a
    real, faithful state (the value never changes across iterations), NOT an
    unresolved placeholder. The register's own declaration (its type, its
    initializer, its depth) is its ``ScopeTerminal`` in ``NetlistScope.terminals``.
    """

    json_kind: ClassVar[str | None] = SHIFT_REGISTER_WORD

    net: StructureTerminal
    recur: NetRef | None


@dataclass(frozen=True)
class EtaMerge(JsonRecord):
    """A loop's OUTPUT tunnel modeled as Gated-SSA's classic eta node: ONE
    named net (``loop{id}.out{k}``) carrying the value LEAVING the loop --
    never a single hop-through to one iteration's producer (netlist.py's
    loop finding: which values actually reach a downstream consumer depends
    on the tunnel's aggregation mode, so a loop output tunnel is a genuine
    merge across iterations, not a plain wire). The tunnel's mode and its
    Conditional modifier are its ``ScopeTerminal``'s; ``condition`` is the net
    wired to the Boolean condition terminal of a Conditional tunnel (None when
    not Conditional, or when the condition terminal is unwired). ``value`` is the inner
    PER-ITERATION producer feeding this tunnel -- the type ``DefaultValue`` on
    the rare unwired/broken-wire case, never omitted.
    """

    json_kind: ClassVar[str | None] = TUNNEL_WORD

    net: StructureTerminal
    value: NetRef | DefaultValue
    condition: NetRef | None = field(default=None, metadata={"json": OMIT_DEFAULT})


@dataclass(frozen=True)
class SequenceLocalDrive(JsonRecord):
    """The value a Stacked Sequence frame writes into a sequence local: ONE
    named net (``sequence_<uid>.local<K>``, ``K`` the local's position in the
    structure's list) driven by ``value`` inside the frame at ``position`` of the
    scope's ``frames``. A reader in a later frame references the same
    net, a ``StructureTerminal`` of kind ``SEQUENCE_LOCAL``."""

    json_kind: ClassVar[str | None] = SEQUENCE_LOCAL_WORD

    net: StructureTerminal
    value: NetRef
    position: int


@dataclass(frozen=True)
class SequenceLocalUnreadable(JsonRecord):
    """A sequence local whose wiring LabVIEW does not allow (see
    ``SequenceLocalLink.unreadable``): the net's reason, shown in the first
    frame where the local has a wired terminal. Readers still
    reference the net. ``position`` is that frame's place in the scope's
    ``frames``."""

    json_kind: ClassVar[str | None] = SEQUENCE_LOCAL_WORD

    net: StructureTerminal
    reason: str = field(metadata=reason_field())
    position: int


@dataclass(frozen=True)
class FrameOutputDrive(JsonRecord):
    """The value ONE frame of a Sequence, Disable or Event structure passes out:
    the net (``sequence_<uid>.out<K>``, or ``event_<uid>.dynamic`` for the right
    terminal of an Event Structure's dynamic pair) driven by ``value`` inside the
    frame at ``position`` of the scope's ``frames``. Only a frame that wires
    the tunnel has one -- data leaves each frame as it finishes."""

    json_kind: ClassVar[str | None] = TUNNEL_WORD

    net: StructureTerminal
    value: NetRef
    position: int


@dataclass(frozen=True)
class ScopeTerminal(JsonRecord):
    """One terminal a structure declares on its own line (spec §8): ``net`` is its
    identity (the structure's uid and which border it is), ``direction`` ``"in"`` or
    ``"out"``, ``declared`` its type, ``hidden`` whether Visible Items hides it.
    ``source`` is the wire into an input terminal (a case's selector, a For Loop's
    count, an input tunnel, an Event Structure's timeout or dynamic input, a shift
    register's initializer), the type default when it is unwired, and ``None`` for a
    terminal with no outside source (an output, ``condition``, ``i``). A loop tunnel
    has a ``mode``, an output one may be ``conditional``; a shift register has a
    ``depth`` and, when stacked, ``back``: the initializers of its extra left
    elements; a sequence local has the ``frame`` that wires it (``None`` when no
    frame does); a Flat Sequence tunnel has the ``frame`` it sits on."""

    net: StructureTerminal
    direction: ScopeTerminalSide
    declared: TunnelType = TunnelType()
    hidden: bool = field(default=False, metadata={"json": OMIT_DEFAULT})
    source: NetRef | DefaultValue | None = field(
        default=None, metadata={"json": OMIT_DEFAULT}
    )
    mode: TunnelMode | None = field(default=None, metadata={"json": OMIT_DEFAULT})
    conditional: bool = field(default=False, metadata={"json": OMIT_DEFAULT})
    depth: int = field(default=1, metadata={"json": OMIT_DEFAULT})
    back: tuple[NetRef | DefaultValue, ...] = field(
        default=(), metadata={"json": OMIT_DEFAULT}
    )
    frame: int | None = field(default=None, metadata={"json": OMIT_DEFAULT})

    def _written_extra(
        self, written: dict[str, Any], info: SerializationInfo
    ) -> dict[str, Any]:
        """The mode as its word; indexing disabled is not written."""
        setting = TUNNEL_MODE_SETTING.get(self.mode) if self.mode is not None else None
        if setting is None:
            written.pop("mode", None)
        else:
            written["mode"] = setting.value
        return written

    @classmethod
    def _shape_schema(cls, written: dict[str, Any]) -> None:
        super()._shape_schema(written)
        written["properties"]["mode"] = {
            "enum": [setting.value for setting in TunnelModeSetting]
        }

    @model_validator(mode="before")
    @classmethod
    def _read_mode(cls, data: Any) -> Any:
        """A loop tunnel with no mode is indexing disabled: a plain tunnel on an
        input, Last Value on an output."""
        if not isinstance(data, dict) or isinstance(data.get("mode"), TunnelMode):
            return data
        mode = data.get("mode")
        if mode is not None:
            by_word = {v.value: k for k, v in TUNNEL_MODE_SETTING.items()}
            return {**data, "mode": by_word[mode]}
        net = data.get("net")
        if (
            isinstance(net, dict)
            and net.get("kind") == TUNNEL_WORD
            and net.get("structure_kind") in LOOP_WORDS
        ):
            faces_in = net.get("direction") == ScopeTerminalSide.IN
            lone = TunnelMode.PASSTHROUGH if faces_in else TunnelMode.LAST_VALUE
            return {**data, "mode": lone}
        return data

    @property
    def shift_state(self) -> ShiftRegisterSettings:
        """A shift register's state a diff compares."""
        return ShiftRegisterSettings(
            initialized=not isinstance(self.source, DefaultValue), depth=self.depth
        )


_OUTPUT_TAG_BY_CLASS: dict[type, str] = {
    GammaMerge: "case-output",
    MuMerge: "shift-register",
    EtaMerge: "loop-output",
    SequenceLocalDrive: "sequence-local",
    SequenceLocalUnreadable: "sequence-local-unreadable",
    FrameOutputDrive: "frame-output",
}


def _output_tag(value: Any) -> str | None:
    """Which member of ``ScopeOutput`` ``value`` is. Three of them are written with
    the ``tunnel`` word and two with ``sequence-local``, so a written one is told by
    the keys only it has."""
    if not isinstance(value, dict):
        return _OUTPUT_TAG_BY_CLASS.get(type(value))
    for key, tag in (
        ("cases", "case-output"),
        ("recur", "shift-register"),
        (UNDECODED, "sequence-local-unreadable"),
    ):
        if key in value:
            return tag
    if value.get("kind") == SEQUENCE_LOCAL_WORD:
        return "sequence-local"
    return "frame-output" if "position" in value else "loop-output"


ScopeOutput = Annotated[
    Annotated[GammaMerge, Tag("case-output")]
    | Annotated[MuMerge, Tag("shift-register")]
    | Annotated[EtaMerge, Tag("loop-output")]
    | Annotated[SequenceLocalDrive, Tag("sequence-local")]
    | Annotated[SequenceLocalUnreadable, Tag("sequence-local-unreadable")]
    | Annotated[FrameOutputDrive, Tag("frame-output")],
    Discriminator(_output_tag),
]


@dataclass
class NetlistScope(JsonRecord):
    """A structure: case / for / while / sequence / disabled / event / inplace.

    ``inplace`` is an In Place Element Structure -- like a loop, a single
    implicit body (``frames[0]``, no per-frame family, no selector). A
    downstream reader of one of its output ports resolves to the
    ``in-place-element#<uid>::out<k>`` structure net directly; its body holds its
    border nodes as ``border-node`` instances, and ``terminals`` declares every
    ``out<k>``. See ``netlist_build._build_inplace_scope_gn`` / ``render_lvnet.
    _render_lvnet_inplace_scope``."""

    uid: str
    kind: ScopeKind
    frames: list[NetlistFrame]
    # Sequence-only (kind == "sequence") sub-kind: the EXPLICIT flat-vs-
    # stacked discriminator surfaced from the parser's XML class
    # (``SequenceNode.is_flat``) -- never inferred from the ambiguous
    # ``displayed_frame`` proxy (None for both a
    # flat sequence and an out-of-range legacy stacked one). Meaningless for
    # every other scope kind; the default (True/Flat) is also the lvnet
    # renderer's pre-existing hard-coded fallback, so an unpopulated
    # construction path renders exactly as before.
    sequence_is_flat: bool = field(default=True, metadata={"json": OMIT})
    # Disabled-only (kind == "disabled") sub-kind: WHICH disable-family
    # structure this is (Diagram / Conditional / Type Specialization),
    # straight from ``DisableStructureNode.kind``. Meaningless for every
    # other scope kind; the default (DIAGRAM) is also the lvnet renderer's
    # pre-existing hard-coded fallback.
    disable_kind: DisableStructureKind = field(
        default=DisableStructureKind.DIAGRAM, metadata={"json": OMIT}
    )
    # The structure's own settings (``CaseSettings`` / ``ForLoopSettings`` /
    # ``WhileLoopSettings``) -- ``None`` for every other scope kind.
    settings: ScopeSettings | None = field(
        default=None,
        metadata=json_for(ScopeKind.CASE, ScopeKind.FOR, ScopeKind.WHILE),
    )
    # Every terminal the structure declares, in the order its block lists them:
    # selector, count, condition, iteration, timeout, dynamic, the input tunnels,
    # the output tunnels, then the shift registers.
    terminals: list[ScopeTerminal] = field(default_factory=list)
    # A loop's conditional terminal: the wire into it, written inside the body;
    # ``None`` when unwired (and for a loop with no conditional terminal).
    condition: NetRef | None = field(
        default=None, metadata=json_for(ScopeKind.FOR, ScopeKind.WHILE)
    )
    # One merge per structural value-merge point on this scope: a case
    # (kind == "case") carries one ``GammaMerge`` per output tunnel (see
    # ``_build_case_outputs_gn``); a loop (kind in ("for", "while")) carries
    # one ``MuMerge`` per shift register and one ``EtaMerge`` per output
    # tunnel (see ``_build_loop_shift_registers_gn``/``_build_loop_outputs_gn``,
    # shift registers first); a sequence (kind == "sequence") carries one
    # ``SequenceLocalDrive`` per written sequence local. Empty for every other
    # scope kind (disabled/event have no such merge).
    outputs: list[ScopeOutput] = field(default_factory=list)

    def _written_owner(self) -> ScopeKind:
        return self.kind

    def _written_extra(
        self, written: dict[str, Any], info: SerializationInfo
    ) -> dict[str, Any]:
        """The structure's keyword as its kind, and each frame with the keys its
        kind uses."""
        verbose = verbose_requested(info)
        written["kind"] = structure_word(
            self.kind,
            sequence_is_flat=self.sequence_is_flat,
            disable_kind=self.disable_kind,
        )
        written["frames"] = [
            unused_keys(frame, NetlistFrame, self.kind, verbose)
            for frame in written["frames"]
        ]
        return written

    @classmethod
    def _shape_schema(cls, written: dict[str, Any]) -> None:
        super()._shape_schema(written)
        written["properties"]["kind"] = {"enum": sorted(STRUCTURE_WORDS)}

    @model_validator(mode="before")
    @classmethod
    def _read_structure_word(cls, data: Any) -> Any:
        if not isinstance(data, dict) or data.get("kind") not in STRUCTURE_WORDS:
            return data
        parts = structure_word_parts(data["kind"])
        return {
            **data,
            "kind": parts.kind,
            "sequence_is_flat": parts.sequence_is_flat,
            "disable_kind": parts.disable_kind,
        }


@dataclass(frozen=True)
class NetlistFeedback(JsonRecord):
    """A LabVIEW Feedback Node (z^-N): a STANDALONE body item that holds a value
    across iterations like a loop shift register (see ``MuMerge``). It is its own
    node (it may sit anywhere, even outside a loop, carrying state across VI
    calls). ``uid`` is the master node's block-diagram uid; a wire from it is a
    ``FeedbackRef`` of that uid.

    ``init`` is the source wired into the master's INITIALIZER terminal, or the
    type ``DefaultValue`` when unwired (not initialized: the value it held when the
    VI last ran, never fabricated). ``recur`` is the source wired into the linked
    write side (``slaveFBInputNode``'s ``rightFeedback`` input), or ``None`` when
    the Feedback Node is genuinely never written to. ``lv_type`` is the type of the
    value it holds, ``settings.delay`` the z^-N depth (``feedbackNodeDelay``) and
    ``initializer_on`` the uid of the enclosing loop whose edge holds the
    initializer, ``None`` when it sits on the node.
    """

    json_kind: ClassVar[str | None] = "feedback-node"

    uid: str
    init: NetRef | DefaultValue
    recur: NetRef | None
    settings: FeedbackSettings
    lv_type: TypeField = None
    initializer_on: str | None = None


@dataclass(frozen=True)
class NetlistConstant(TypedValueRecord):
    """A constant with its own line (lvnet §10.1: ``constant#<uid> : <Type> =
    <value>``): one with a shown label or more than one wire
    (``lvnet_binding.needs_constant_line``). Any other constant stays inline, a
    literal on the terminal it feeds (a ``ConstantRef`` that names no line).

    ``label`` is the text of the constant's label, shown or not (``label_visible``);
    ``value`` is the constant's decoded value of type ``lv_type``, written by
    ``lvnet_value_write.value_text`` in every view; ``unit_label`` is the unit a
    number with units is shown with, shown or not (``unit_label_visible``);
    ``display_format`` is the
    printf-style format the constant is shown with, when the file stores one.
    """

    json_kind: ClassVar[str | None] = "constant"

    uid: str
    value: ValueField
    label: str | None = None
    label_visible: bool = False
    # The constant's type, whose named types the ``types:`` section lists.
    lv_type: TypeField = None
    display_format: str | None = None
    unit_label: str | None = None
    unit_label_visible: bool = False


@dataclass(frozen=True)
class NetlistIndicatorDrive(JsonRecord):
    """The drive line of a front-panel indicator whose terminal sits inside a
    structure: ``front-panel::'Rate' = 'Subtract'#3734::'difference'`` as a line
    of the loop body or case frame that holds the terminal. ``output`` is the SAME
    ``BoundaryOutput`` the module lists (its ``placed`` flag is set), so the
    name, type and source are never written twice."""

    json_kind: ClassVar[str | None] = "indicator-write"

    output: BoundaryOutput


@dataclass(frozen=True)
class NetlistControlRead(JsonRecord):
    """``read front-panel::'<label>'``: a front-panel control whose terminal sits
    inside a structure is read in that scope -- once per frame run, or every iteration
    of a loop. A control on the VI's own diagram has no such item.
    ``terminal_uid`` is the control's terminal on the block diagram, which tells
    two controls with one label apart."""

    json_kind: ClassVar[str | None] = "control-read"

    name: str
    terminal_uid: str | None = None


def _item_tag(value: Any) -> str | None:
    """Which member of ``NetlistItem`` ``value`` is: a node's ``kind`` is one of the
    node kinds and a structure's one of the structure kinds; every other item
    carries its own."""
    if isinstance(value, NetlistInstance):
        return "node"
    if isinstance(value, NetlistScope):
        return "structure"
    kind = kind_of(value)
    if kind in _NODE_KIND_WORDS:
        return "node"
    if kind in STRUCTURE_WORDS:
        return "structure"
    return kind


_NODE_KIND_WORDS = frozenset(k.value for k in NetlistInstanceKind)

NetlistItem = Annotated[
    Annotated[NetlistInstance, Tag("node")]
    | Annotated[NetlistScope, Tag("structure")]
    | Annotated[NetlistFeedback, Tag("feedback-node")]
    | Annotated[NetlistConstant, Tag("constant")]
    | Annotated[NetlistIndicatorDrive, Tag("indicator-write")]
    | Annotated[NetlistControlRead, Tag("control-read")],
    Discriminator(_item_tag),
]


@dataclass
class NetlistComponent(JsonRecord):
    """One distinct component DECLARATION -- the Verilog-module /
    VHDL-entity half of the netlist: a typed port interface, declared once
    regardless of how many ``NetlistInstance``s call it.

    ``name`` is the VI name for a subVI, or the primitive/nMux/cpdArith
    display name for a leaf op -- with a `` (n)`` disambiguator suffix in
    the rare case where two instances sharing the same underlying
    primitive genuinely have different typed interfaces (a real
    polymorphic collision, not a merge bug -- see ``_dedupe_primitive_group_gn``).
    """

    name: str
    inputs: list[ComponentPort]
    outputs: list[ComponentPort]


@dataclass
class BoundaryOutput(JsonRecord):
    """A VI front-panel indicator (boundary output) and the net that drives it.

    The producer→indicator wire is real dataflow the graph carries; without
    ``source`` the netlist would declare the output's name/type but drop which
    net produces it (the mirror of an input, which IS a source). ``source`` is
    ``None`` only when the indicator is genuinely unwired.
    """

    name: str
    source: NetRef | None
    # Mirrors ``NetlistTerminalBinding.lv_type`` -- see there.
    lv_type: TypeField = None
    # The control's front-panel caption and whether it is shown (the same two
    # facts ``ConnectorPaneTerminal`` carries for this terminal).
    caption: str | None = None
    caption_visible: bool = False
    # True when the drive line is a ``NetlistIndicatorDrive`` inside the
    # structure that holds the terminal, not a line at the end of the diagram.
    placed: bool = False
    # The indicator's terminal on the block diagram (its ``fPTerm`` uid).
    terminal_uid: str | None = None
    # The indicator's object on the front panel: what two indicators with one
    # label are told apart by.
    front_panel_uid: str | None = None


@dataclass(frozen=True)
class NetlistBoundaryInput(JsonRecord):
    """One VI boundary control (§2's ``in`` line) -- the input-side mirror
    of ``BoundaryOutput``: the control's name and its ``LVType`` on one record.
    """

    name: str
    # Mirrors ``NetlistTerminalBinding.lv_type`` -- see there.
    lv_type: TypeField = None
    # The control's front-panel caption and whether it is shown (the same two
    # facts ``ConnectorPaneTerminal`` carries for this terminal).
    caption: str | None = None
    caption_visible: bool = False
    # The control's terminal on the block diagram -- see ``BoundaryOutput``.
    terminal_uid: str | None = None


@dataclass
class ConnectorPaneTerminal(TypedValueRecord):
    """One terminal of a VI's connector pane — the authored CONTRACT for a pane
    slot, distinct from the net that drives/reads it (a ``BoundaryOutput`` carries
    the wiring; this carries the pane terminal). "Connector pane", not
    "signature": a signature is the Python/codegen lens; the VI's own word for its
    interface is the connector pane. Ordered canonically by
    ``graph.interface_order`` (errors last, Required first, then pane geometry).
    """

    name: str
    direction: Annotated[TerminalDirection, *word_serializers(DIRECTION_WORDS)]
    index: int | None  # connector-pane slot index (None if unassigned)
    # lvnet §5's tri-state (+ unknown) connector requirement -- the LOSSLESS
    # form; ``is_required: bool`` is derived from it below.
    wiring_requirement: Annotated[WiringRequirement, Field(alias="wiring_rule")] = (
        field(metadata={"json": "verbose", JSON_KEY: "wiring_rule"})
    )
    # The control's saved default when it differs from its data type's default
    # (spec §3 writes nothing for the type's own default, so the model holds None
    # for it too): a typed scalar, or for a type whose default is kept as decoded
    # parts (``keeps_default_bytes``: cluster, array, class instance) the decoded
    # value, written by ``value_text`` like every other value.
    default: ScalarOrStructuredField
    # Mirrors ``NetlistTerminalBinding.lv_type`` -- see there.
    lv_type: TypeField = None
    # The type KIND of a control whose type did not resolve (``lv_type`` is
    # ``None``), from its front-panel class; ``None`` when the class is not known
    # or the type resolved.
    type_kind: LVTypeKind | None = field(default=None, metadata={"json": "omit"})
    # The front-panel caption (None when unset) and whether it is shown. The
    # label (``name``) stays the identity; the caption is display text.
    caption: str | None = None
    caption_visible: bool = False
    # The unit a number with units is shown with (``mm``) and whether it is shown.
    unit_label: str | None = None
    unit_label_visible: bool = False
    # How the control starts (``FPTerminal.starts_hidden`` / ``enable_state``):
    # hidden, and its Disabled value; None where the file does not record it.
    starts_hidden: bool | None = False
    enable_state: DisabledState | None = DisabledState.ENABLED
    # A Boolean's Mechanical Action (``FPTerminal.mechanical_action``; Switch When
    # Pressed also for every control that is not a Boolean); None for a Boolean
    # whose flags the file does not record.
    mechanical_action: MechanicalAction | None = MechanicalAction.SWITCH_WHEN_PRESSED
    # The control's or indicator's terminal on the block diagram -- see
    # ``BoundaryOutput``.
    terminal_uid: Annotated[str | None, Field(alias="block_diagram_uid")] = field(
        default=None, metadata={"json": "verbose", JSON_KEY: "block_diagram_uid"}
    )
    # The control's VI Server class (``control_classes.json``), or when that table
    # has none for its stored front-panel class the stored class (``stdRefNum``);
    # and the same for an array control's element. None for each that is not
    # recorded or does not apply.
    control_class: str | None = field(default=None, metadata={"json": "verbose"})
    stored_class: str | None = field(default=None, metadata={"json": "verbose"})
    element_control_class: str | None = field(
        default=None, metadata={"json": "verbose"}
    )
    element_stored_class: str | None = field(
        default=None, metadata={"json": "verbose"}
    )
    # The control's own object on the front panel (``FPTerminal.fp_dco_uid``), the
    # identity of the same control across two versions of a VI.
    front_panel_uid: str | None = field(default=None, metadata={"json": "verbose"})
    # The text typed into the control's Description box ("" for none): set on the
    # VI's own controls, not on the pane of a dependency.
    description: str = field(default="", metadata={"json": "verbose"})

    value_field: ClassVar[str] = "default"
    typed_top: ClassVar[bool] = True
    json_added: ClassVar[dict[str, dict[str, Any]]] = {"required": {"type": "boolean"}}

    def _written_extra(
        self, written: dict[str, Any], info: SerializationInfo
    ) -> dict[str, Any]:
        return {
            **super()._written_extra(written, info),
            "required": self.is_required,
        }

    def type_label(self) -> str:
        """The faithful label of the terminal's type: its descriptor when the type
        resolved, else its kind's word, else ``unknown``."""
        if self.lv_type is not None:
            return self.lv_type.type_descriptor()
        return self.type_kind.value if self.type_kind else "unknown"

    @property
    def is_required(self) -> bool:
        """Backward-compat bool view of ``wiring_requirement`` -- caller MUST
        wire it. Inputs only: a Required/Dynamic-Dispatch OUTPUT is
        Recommended, so this is never ``True`` for an output.
        """
        if self.wiring_requirement == WiringRequirement.DYNAMIC_DISPATCH:
            return self.direction == "input"
        return self.wiring_requirement == WiringRequirement.REQUIRED


@dataclass
class ConnectorPane(JsonRecord):
    """A VI's connector pane: its wiring pattern plus its ordered terminals."""

    # the connector pattern (conId), None if unknown
    pattern_id: Annotated[int | None, Field(alias="pattern")]
    terminals: list[ConnectorPaneTerminal] = field(default_factory=list)


class DependencyKind(StrEnum):
    """The lvnet §7a `uses:` dependency-manifest kind -- DERIVED from a
    dependency's qualified identity file extension (``.vi`` -> subVI,
    ``.ctl`` -> typedef, ``.lvclass`` -> class), never a separate guessed
    input; except ``global``, a Global VI that a global variable node refers
    to (also a ``.vi`` file), ``library``, the project library (``.lvlib``) a
    Shared Variable node refers to, and ``assembly``, a .NET assembly the VI calls
    (no file: its qualified identity is the assembly's name, version, culture and
    public key token). See ``_dependency_kind_for``/
    ``_build_dependency_manifest``.
    """

    SUBVI = "subVI"
    TYPEDEF = "typedef"
    CLASS = "class"
    GLOBAL = "global"
    SHARED_VARIABLE_LIBRARY = "library"
    ASSEMBLY = "assembly"

    @property
    def lvnet_word(self) -> str:
        """The word a ``uses:`` line writes: the keyword of the node kind that
        calls such a file for a subVI, NI's "Type Def." for a typedef, else the
        value."""
        return _LVNET_WORD_OF_KIND.get(self, self.value)

    @classmethod
    def from_lvnet_word(cls, word: str) -> DependencyKind:
        """The kind a ``uses:`` line's word names."""
        return next(kind for kind in cls if kind.lvnet_word == word)

    @classmethod
    def for_node_type(cls, node_type: NodeType) -> DependencyKind:
        """The manifest kind of a dependency-graph node a file can depend on: a
        VI, a class or a typedef. ValueError for any other node type -- notably a
        library, which a control never uses (``netlist_build`` classes a ``.lvlib``
        beside a VI as ``class`` when it disambiguates an extension-less name)."""
        try:
            return _DEPENDENCY_KIND_OF_NODE_TYPE[node_type]
        except KeyError:
            raise ValueError(f"a {node_type.value} is not a dependency kind") from None

    @property
    def node_type(self) -> NodeType:
        """The dependency-graph node type of a file of this kind: the inverse of
        ``for_node_type``. ValueError for a kind that names no such file of its own
        (a Global VI, a library, an assembly)."""
        for node_type, kind in _DEPENDENCY_KIND_OF_NODE_TYPE.items():
            if kind is self:
                return node_type
        raise ValueError(f"a {self.lvnet_word} entry names no file of its own")


_LVNET_WORD_OF_KIND = {
    DependencyKind.SUBVI: "subvi",
    DependencyKind.TYPEDEF: "type-def",
}

_DEPENDENCY_KIND_OF_NODE_TYPE = {
    NodeType.VI: DependencyKind.SUBVI,
    NodeType.CLASS: DependencyKind.CLASS,
    NodeType.TYPEDEF: DependencyKind.TYPEDEF,
}


# A dependency's kind is written as the word its ``uses:`` line has.
DependencyKindField = Annotated[
    DependencyKind,
    *word_serializers({kind: kind.lvnet_word for kind in DependencyKind}),
]


@dataclass(frozen=True)
class TypeSpecialization(JsonRecord):
    """A Type Specialization Structure of a VI saved inside its caller (a
    malleable VI's copy) and the frame LabVIEW accepted for the types the call
    wires: ``frame`` is the index the structure's ``subdiagram <i>`` line numbers,
    ``uid`` the structure's own id (``NetlistScope.uid``)."""

    frame: int
    uid: str


@dataclass(frozen=True)
class NetlistDependency(JsonRecord):
    """One external FILE this VI directly depends on -- a subVI call, a
    referenced class (``.lvclass``), or a referenced typedef (``.ctl``).
    This is the lvnet §7a ``uses:`` dependency manifest (docs/_internal/
    design/netlist-language.md) -- the first "element" of the terse/verbose
    design, present in BOTH modes (a plain reference list; the dependency's
    own INTERFACE/type structure is a later, verbose-only element).

    ``path`` is the path the VI stores for the dependency, as LabVIEW stores it
    (``stored_path``); None only when the VI records none. ``missing``: the
    dependency's file was not found. ``found``: set only when the file was found
    somewhere other than where the stored path points (the VI search path): its
    path from the calling VI's folder.

    ``interface`` is the §7a verbose-only element this ``NetlistDependency``
    docstring above forward-referenced: a ``subVI`` dependency's OWN
    connector-pane terminals (in order, inputs then outputs), reusing the
    SAME already-leaf-loaded graph a ``LoadMode.MINIMAL`` load populates
    (``load_mode.py``/``graph/loading.py``'s own leaf-load comment) and the
    SAME per-terminal extraction the VI's own boundary uses
    (``InMemoryVIGraph.get_inputs``/``get_outputs`` -> ``interface_order.
    ordered_interface`` -> ``_pane_terminal``) -- never a second, re-parsed
    VI (see ``_dependency_interface``). Rendered ONLY in verbose mode,
    indented under this entry's own ``uses:`` line (``render_lvnet_uses``).
    Empty for a ``class``/``typedef`` dependency (a connector pane is a VI-only
    concept) or an unresolved ``subVI`` dependency (not reachable in the loaded
    graph) -- NEVER fabricated, same rule as ``path`` above.
    """

    kind: DependencyKindField
    qualified: str
    path: str | None
    interface: list[ConnectorPaneTerminal] = field(default_factory=list)
    # Why a link record could not be read (``assembly`` only): the entry then
    # names no assembly (``qualified`` is empty) and lvnet spells it
    # ``assembly ?(reason="<reason>")``.
    unreadable: str | None = field(default=None, metadata=reason_field())
    missing: bool = False
    found: str | None = None
    # The SHA-256 of the dependency's file (an ``.llb`` member: the member's
    # bytes); set only by ``describe --dependency-hashes``.
    sha256: str | None = None
    # The file is a strict type definition (``status=strict-type-def``, §7a).
    strict: bool = False
    # A subVI's connector-pane pattern id as the calling VI recorded it for its calls
    # of the callee (``pattern=<id>``, verbose text and JSON): every slot of the
    # pane, so a call's unused slots are rebuilt from it. ``None`` for any other
    # dependency and for a call the VI records no pane for.
    pattern: int | None = None
    # The frames the copy of a malleable VI this entry is the pane of runs (one
    # per Type Specialization Structure, in document order); verbose lvnet and JSON
    # show them. Empty for any other dependency.
    type_specializations: list[TypeSpecialization] = field(default_factory=list)


@dataclass
class NetlistModule(JsonRecord):
    """The whole VI as a netlist."""

    json_added: ClassVar[dict[str, dict[str, Any]]] = {"format": {"const": JSON_FORMAT}}

    def _written_extra(
        self, written: dict[str, Any], info: SerializationInfo
    ) -> dict[str, Any]:
        """``format`` and the VI named from its project's folder."""
        return {
            "format": JSON_FORMAT,
            **written,
            "vi": project_relative(self.vi_name, project_root(self.vi_name)),
        }

    vi_name: Annotated[str, Field(alias="vi")]
    # One entry per boundary control, error clusters included -- see
    # ``NetlistBoundaryInput``.
    inputs: list[NetlistBoundaryInput]
    # Each boundary indicator plus the net driving it (see BoundaryOutput).
    outputs: list[BoundaryOutput]
    # The WIRED front-panel indicators that are not on the connector pane, each
    # with the net driving it. An off-pane indicator nothing drives is only a
    # ``connector_pane`` entry.
    off_pane_outputs: list[BoundaryOutput] = field(default_factory=list)
    body: list[NetlistItem] = field(default_factory=list)
    # Every distinct component (subVI or primitive/nMux/cpdArith) actually
    # used in the VI, declared once -- see ``_build_components_gn``. Sorted by
    # name for a deterministic ``## Components`` rendering.
    components: list[NetlistComponent] = field(default_factory=list)
    # User-settable VI Properties (Protection/Execution/…) -- carried through
    # for ``netlist_to_dict`` (the MCP ``get_context`` tool's JSON shape).
    # NOT rendered as netlist text -- ``describe.py`` has
    # its own faithful ``## Properties`` section.
    properties: VIProperties = field(default_factory=VIProperties)
    # Compile-health -- a SIBLING facet to ``properties``, never nested
    # inside it (emergent state, not a user setting). Same
    # netlist_to_dict-only carry-through as ``properties`` above.
    health: VIHealth = field(default_factory=VIHealth)
    # The tags the VI saves with its file; ``netlist_to_dict``-only carry-through
    # like ``properties`` (``describe.py`` has its own ``## Tags`` section).
    tags: list[SavedTagJson] = field(default_factory=list)
    # The owning class's context when this VI is a .lvclass method -- the
    # describe.py ``## Class`` section's JSON counterpart. None for a non-
    # method VI. Same netlist_to_dict-only carry-through as the two above.
    # ``ClassContext`` (queries.py) is shared verbatim -- no netlist-local
    # wrapper type.
    class_context: ClassContext | None = None
    # The VI's authored connector pane: its pattern + every terminal
    # (canonically ordered). A SIBLING facet to the connectivity ``inputs``/
    # ``outputs`` above -- carried through for ``netlist_to_dict`` (get_context);
    # the netlist text stays pure connectivity, ``describe.py`` renders
    # the pane's ``## Inputs``/``## Outputs``.
    connector_pane: ConnectorPane = field(
        default_factory=lambda: ConnectorPane(pattern_id=None)
    )
    # The lvnet §7a ``uses:`` dependency manifest -- see ``NetlistDependency``.
    # Populated by ``build_netlist_from_graph`` (see
    # ``_build_dependency_manifest``); ``netlist_to_dict`` never reads it --
    # ``render_lvnet`` is its only consumer.
    dependencies: list[NetlistDependency] = field(
        default_factory=list, metadata={"json": "verbose"}
    )
    # The ``Language`` of the VI's own ``vers`` resource and the VI's description
    # (``None`` when the file stores none).
    language: int | None = field(default=None, metadata={"json": "verbose"})
    description: str | None = None
    # The text encoding the VI's strings were decoded with (verbose ``vi`` line).
    text_encoding: str | None = None
    # The panes of the front panel an event names, and every free label on it, in
    # the order the panel's object list holds them.
    panes: list[FrontPanelPane] = field(default_factory=list)
    front_panel_labels: list[FrontPanelFreeLabel] = field(default_factory=list)
