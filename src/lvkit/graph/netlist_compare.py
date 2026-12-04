"""Field-by-field comparison of two ``NetlistModule``s.

The model built from the graph and the model rebuilt from its verbose lvnet text
are walked together, dataclass field by dataclass field. A field the text does not
carry yet, or never will, is named in ``FIELD_RULES`` with the reason; any other
difference is unexplained. ``compare_models`` returns every difference and
``unexplained`` keeps the ones no rule names.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from typing import TypeVar

from ..models import ClusterField, LVType
from .lvnet_drives import is_dead_slot
from .lvnet_named_types import named_identity
from .netlist_models import (
    BoundaryOutput,
    ConnectorPaneTerminal,
    ConstantRef,
    ControlRef,
    DefaultValue,
    FeedbackRef,
    GammaCase,
    GammaMerge,
    NetlistBoundaryInput,
    NetlistConstant,
    NetlistControlRead,
    NetlistFeedback,
    NetlistFrame,
    NetlistInstance,
    NetlistModule,
    NetlistOutput,
    NetlistScope,
    NetlistTerminalBinding,
    NodeTerminal,
    TunnelType,
)
from .typedef import TypedefInfo, TypedefRef

_REPR_LIMIT = 200
_Model = TypeVar("_Model", NetlistModule, TypedefInfo)


class FieldKind(Enum):
    CARRIED = "carried"  # reaches the model (the graph-to-model table)
    NOT_CARRIED = "not carried"  # spec §11.3 lists it
    DERIVED = "derived"  # a function of compared fields, or supplied from outside
    KNOWN_LOSS = "known loss"  # lvnet should carry it and does not yet


@dataclass(frozen=True)
class FieldRule:
    kind: FieldKind
    reason: str  # one sentence, LabVIEW words
    spec: str  # the spec section, e.g. "§11.3"
    phase: str | None = None  # KNOWN_LOSS only: the phase that closes it
    tiny: bool = False  # KNOWN_LOSS only: the tiny diagrams show it


_Key = tuple[type, str]


def _rules(
    kind: FieldKind,
    spec: str,
    reason: str,
    keys: list[_Key],
    *,
    phase: str | None = None,
    tiny: list[_Key] | None = None,
) -> dict[_Key, FieldRule]:
    """One rule shared by ``keys`` and by ``tiny`` (the keys the tiny diagrams
    show, which also get ``tiny=True``)."""
    plain = FieldRule(kind, reason, spec, phase)
    shown = dataclasses.replace(plain, tiny=True)
    return {**{key: plain for key in keys}, **{key: shown for key in tiny or []}}


_NC = FieldKind.NOT_CARRIED
_DV = FieldKind.DERIVED
_KL = FieldKind.KNOWN_LOSS

FIELD_RULES: dict[_Key, FieldRule] = {
    # --- not carried: spec §11.3 ---
    **_rules(
        _NC,
        "§11.3",
        "VI properties, health, tags and class context are deferred",
        [
            (NetlistModule, "properties"),
            (NetlistModule, "health"),
            (NetlistModule, "tags"),
            (NetlistModule, "class_context"),
        ],
    ),
    **_rules(
        _NC,
        "§11.3",
        "a type's description and descriptor label are not written",
        [(LVType, "descriptor_label"), (LVType, "description")],
    ),
    **_rules(
        _NC,
        "§11.3",
        "a type's position in the VI's type table ties a typedef instance to its "
        "file, which lvnet names by the typedef's identity and its uses entry",
        [(LVType, "type_id")],
    ),
    # --- derived ---
    **_rules(
        _DV,
        "§2",
        "the display name is supplied by the caller; the graph's key is the path",
        [(NetlistModule, "vi_name")],
    ),
    **_rules(
        _DV,
        "§7a",
        "built from the body when the module is built",
        [(NetlistModule, "components")],
    ),
    **_rules(
        _DV,
        "§8",
        "whether the structure has an output tunnel, computed from the tunnels",
        [(NetlistFrame, "passthrough")],
    ),
    **_rules(
        _DV,
        "§8.2",
        "the display text of the frame's values",
        [(NetlistFrame, "label")],
    ),
    **_rules(
        _DV,
        "§10.2",
        "the text of the type, which is compared as lv_type",
        [
            (NetlistOutput, "type"),
            (NetlistTerminalBinding, "type"),
            (ConnectorPaneTerminal, "type"),
            (BoundaryOutput, "type_descriptor"),
            (NetlistBoundaryInput, "type_descriptor"),
            (TunnelType, "label"),
            (NetlistConstant, "terse_type"),
            (NetlistConstant, "type"),
        ],
    ),
    **_rules(
        _DV,
        "§10.2",
        "filled from the class or typedef file when the graph loads, not from this VI",
        [
            (LVType, "file_key"),
            (LVType, "strict_typedef"),
            (LVType, "typedef_file"),
            (LVType, "class_file"),
            (LVType, "wire_style"),
            (LVType, "class_levels"),
        ],
    ),
    **_rules(
        _DV,
        "§2.1",
        "the control's path is supplied by the caller; its file writes its identity",
        [(TypedefInfo, "key")],
    ),
    **_rules(
        _DV,
        "§2.1",
        "which files own or use a control is known to the loaded project, not "
        "written in the control's own file",
        [(TypedefInfo, "owned_by"), (TypedefInfo, "used_by")],
    ),
    **_rules(
        _DV,
        "§7a",
        "where a used file is on this machine comes from the loaded project; the "
        "text writes the path the control stores for it",
        [(TypedefRef, "path"), (TypedefRef, "library")],
    ),
    **_rules(
        _DV,
        "§9",
        "a node's #n count is computed from the module's nodes (``netref_text``)",
        [(NetlistConstant, "occurrence"), (NetlistInstance, "occurrence")],
    ),
    # --- known loss, phase B: structure nets, values ---
    **_rules(
        _KL,
        "§4.1",
        "an unwired default and a wired literal read back the same",
        [
            (NetlistTerminalBinding, "default"),
            (NetlistTerminalBinding, "net"),
            (DefaultValue, "value"),
        ],
        phase="B",
    ),
    # --- known loss, phase D: text form and reader ---
    **_rules(
        _KL,
        "§3",
        "an unnamed Bundle / Unbundle element is written `@k`, as is the node's "
        "unnamed cluster terminal; which of them is an element is the node's "
        "field-terminal list in the file, not in the text",
        [(NodeTerminal, "element"), (NetlistTerminalBinding, "element")],
        phase="D",
    ),
    **_rules(
        _KL,
        "§7",
        "a variable's or VI Server reference's one terminal has no line: its index "
        "is not in the text",
        [(NodeTerminal, "index"), (NetlistTerminalBinding, "index")],
        phase="D",
    ),
    **_rules(
        _KL,
        "§9",
        "a control's uid is written only when its label is shared",
        [(ControlRef, "terminal_uid")],
        phase="D",
    ),
    **_rules(
        _KL,
        "§9",
        "an inline constant has no handle",
        [],
        phase="D",
        tiny=[(ConstantRef, "constant_uid")],
    ),
    **_rules(
        _KL,
        "§10.2",
        "a type reads back different from the one written",
        [
            (LVType, "kind"),
            (LVType, "underlying_type"),
            (LVType, "classname"),
            (LVType, "typedef_name"),
            (LVType, "typedef_path"),
            (LVType, "ref_type"),
            (LVType, "fields"),
            (LVType, "values"),
            (LVType, "dimensions"),
            (LVType, "dimension_sizes"),
            (LVType, "element_default"),
            (LVType, "fixed_point"),
            (LVType, "element_type"),
            (LVType, "server_class"),
            (LVType, "event_rows"),
            (LVType, "value_type"),
            (ClusterField, "name"),
            (NetlistOutput, "lv_type"),
            (NetlistTerminalBinding, "lv_type"),
        ],
        phase="D",
    ),
    **_rules(
        _KL,
        "§17",
        "the form of a strict VI reference's connector pane is open",
        [(LVType, "pane")],
        phase="D",
    ),
    **_rules(
        _KL,
        "§10.2",
        "the .NET type of a type that is neither a .NET reference nor an array is "
        "not in the text",
        [(LVType, "dotnet_type")],
        phase="D",
    ),
    **_rules(
        _KL,
        "§3",
        "a front-panel terminal's uid is not read back",
        [
            (NetlistBoundaryInput, "terminal_uid"),
        ],
        phase="D",
        tiny=[
            (ConnectorPaneTerminal, "terminal_uid"),
            (BoundaryOutput, "terminal_uid"),
            (NetlistControlRead, "terminal_uid"),
        ],
    ),
    **_rules(
        _KL,
        "§7a",
        "a `uses :` connector-pane line does not carry it",
        [
            (ConnectorPaneTerminal, "default"),
            (ConnectorPaneTerminal, "caption"),
            (ConnectorPaneTerminal, "caption_visible"),
            (ConnectorPaneTerminal, "mechanical_action"),
            (ConnectorPaneTerminal, "starts_hidden"),
            (ConnectorPaneTerminal, "enable_state"),
        ],
        phase="D",
    ),
    **_rules(
        _KL,
        "§9",
        "a name reads back as its handle's text, except a subvi's and a function's, "
        "whose handle is the name",
        [
            (NetlistInstance, "name"),
            (NetlistInstance, "qualified_name"),
            (NetlistConstant, "name"),
            (NetlistTerminalBinding, "name"),
            (NodeTerminal, "name"),
        ],
        phase="D",
    ),
    **_rules(
        _KL,
        "§7",
        "a Feedback Node's own uid, its handle feedback-node#u, is not written",
        [(NetlistFeedback, "uid")],
        phase="D",
    ),
    **_rules(
        _KL,
        "§7",
        "a Feedback Node's own uid, its handle feedback-node#u, is not written",
        [(FeedbackRef, "feedback_uid")],
        phase="D",
    ),
    **_rules(
        _KL,
        "§7",
        "a Property or Invoke Node's class and items are not read back",
        [
            (NetlistInstance, "object_name"),
            (NetlistInstance, "method_name"),
            (NetlistInstance, "properties"),
        ],
        phase="D",
    ),
    **_rules(
        _KL,
        "§8.2",
        "a case value and its selector are not read back",
        [],
        phase="D",
        tiny=[
            (NetlistFrame, "value"),
            (GammaCase, "frame_key"),
            (GammaMerge, "selector"),
        ],
    ),
    **_rules(
        _KL,
        "§8.1",
        "a loop tunnel's declaration is not read back",
        [],
        phase="D",
        tiny=[(NetlistScope, "tunnels")],
    ),
    **_rules(
        _KL,
        "§3",
        "whether anything reads the output comes from the graph's wires; the "
        "reader sets it only for the sources the text names",
        [(NetlistOutput, "read")],
        phase="D",
    ),
    **_rules(
        _KL,
        "§2",
        "a front-panel control the text writes is rebuilt only when a wire reads it",
        [(NetlistModule, "inputs")],
        phase="D",
    ),
}


# Pane-terminal fields the front-panel line carries but a `uses :` line does not
# (§7a): their rule explains a difference only inside a dependency's interface.
_USES_LINE_ONLY: frozenset[_Key] = frozenset(
    (ConnectorPaneTerminal, name)
    for name in (
        "default",
        "caption",
        "caption_visible",
        "mechanical_action",
        "starts_hidden",
        "enable_state",
    )
)
_DEPENDENCY_PATH = ".dependencies["


@dataclass(frozen=True)
class FieldMismatch:
    """One difference between the two models.

    ``owner`` and ``field`` name the nearest dataclass field the difference sits
    in; ``detail`` is ``"value"``, ``"type"`` (the two sides are different Python
    types), ``"length"`` (a list) or ``"keys"`` (a dict).
    """

    path: str
    owner: type
    field: str
    detail: str
    original: str
    rebuilt: str

    @property
    def rule(self) -> FieldRule | None:
        key = (self.owner, self.field)
        if key in _USES_LINE_ONLY and _DEPENDENCY_PATH not in self.path:
            return None
        return FIELD_RULES.get(key)

    @property
    def key(self) -> str:
        """``Owner.field``, the name the table and the audit report use."""
        return f"{self.owner.__name__}.{self.field}"


def compare_models(
    original: _Model,
    rebuilt: _Model,
    ambiguous_named_types: frozenset[str] = frozenset(),
) -> list[FieldMismatch]:
    """Every field that differs between ``original`` and ``rebuilt`` (two
    ``NetlistModule``s, or two ``TypedefInfo``s), in walk order
    (dataclass field order, list index, sorted dict keys). A field the table marks
    not carried or derived is not compared.

    A type whose name is in ``ambiguous_named_types`` (the names
    ``lvnet_named_types.lvnet_ambiguous_named_types`` finds in ``original``: one name
    carrying more than one structure, which the one-entry-per-name ``types :``
    footnote cannot hold, spec §10.2 "A known lossy corner") is compared by name
    alone."""
    found: list[FieldMismatch] = []
    _walk(original, rebuilt, "module", type(original), "", found, ambiguous_named_types)
    return found


def unexplained(mismatches: Iterable[FieldMismatch]) -> list[FieldMismatch]:
    """The mismatches whose field has no rule."""
    return [m for m in mismatches if m.rule is None]


def _short(value: object) -> str:
    text = repr(value)
    return text if len(text) <= _REPR_LIMIT else text[:_REPR_LIMIT] + "..."


def _note(
    found: list[FieldMismatch],
    path: str,
    owner: type,
    field: str,
    detail: str,
    a: object,
    b: object,
) -> None:
    found.append(FieldMismatch(path, owner, field, detail, _short(a), _short(b)))


def _written_terminals(owner: type, field: str, value: object) -> object:
    """A node's terminals as the text lists them: an unwired ``Void`` slot has no
    line (``is_dead_slot``), so it is left out of the comparison."""
    if owner is NetlistInstance and field == "inputs":
        assert isinstance(value, list)
        return [b for b in value if not is_dead_slot(b.type, b.net is not None)]
    if owner is NetlistInstance and field == "outputs":
        assert isinstance(value, list)
        return [o for o in value if not is_dead_slot(o.type, o.read)]
    return value


def _walk(
    a: object,
    b: object,
    path: str,
    owner: type,
    field: str,
    found: list[FieldMismatch],
    ambiguous: frozenset[str],
) -> None:
    if type(a) is not type(b):
        _note(found, path, owner, field, "type", a, b)
        return
    if isinstance(a, LVType):
        assert isinstance(b, LVType)
        name = named_identity(a)
        if name is not None and name in ambiguous:
            if named_identity(b) != name:
                _note(found, path, owner, field, "value", name, named_identity(b))
            return
    if dataclasses.is_dataclass(a) and not isinstance(a, type):
        cls = type(a)
        for f in dataclasses.fields(a):
            rule = FIELD_RULES.get((cls, f.name))
            if rule is not None and rule.kind is not FieldKind.KNOWN_LOSS:
                continue
            _walk(
                _written_terminals(cls, f.name, getattr(a, f.name)),
                _written_terminals(cls, f.name, getattr(b, f.name)),
                f"{path}.{f.name}",
                cls,
                f.name,
                found,
                ambiguous,
            )
        return
    if isinstance(a, list | tuple):
        assert isinstance(b, list | tuple)
        if len(a) != len(b):
            _note(found, path, owner, field, "length", len(a), len(b))
            return
        for i, (x, y) in enumerate(zip(a, b, strict=True)):
            _walk(x, y, f"{path}[{i}]", owner, field, found, ambiguous)
        return
    if isinstance(a, dict):
        assert isinstance(b, dict)
        if set(a) != set(b):
            keys_a, keys_b = sorted(map(str, a)), sorted(map(str, b))
            _note(found, path, owner, field, "keys", keys_a, keys_b)
            return
        for key in sorted(a, key=str):
            _walk(a[key], b[key], f"{path}[{key!r}]", owner, field, found, ambiguous)
        return
    if isinstance(a, float) and math.isnan(a) and isinstance(b, float):
        if not math.isnan(b):
            _note(found, path, owner, field, "value", a, b)
        return
    if a != b:
        _note(found, path, owner, field, "value", a, b)
