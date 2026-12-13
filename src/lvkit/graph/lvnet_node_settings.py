"""The ``(<settings>)`` of a node line, built from a ``NetlistInstance`` and read
back into one (spec §7).

A kind's settings are a dataclass that extends ``NodeLabelSettings``
(``netlist_models``): the label, whether it is shown and the caption belong to every
kind. ``node_header_settings`` fills the kind's dataclass from the instance for one
mode; ``instance_fields`` is its inverse, the instance fields a read dataclass
holds. ``lvnet_settings`` writes and reads the group itself.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ..function_options import all_option_settings, function_options, option_field
from ..models import LVType
from .lvnet_grammar import _LVNET_INSTANCE_KEYWORDS, LVNET_SETTINGS_BY_KEYWORD
from .lvnet_node_target import (
    ControlText,
    control_target_text,
    global_target_text,
    label_only_control_text,
    shared_target_text,
)
from .lvnet_quoted import LvnetParseError
from .lvnet_settings import label_settings_as_written, settings_to_json
from .netlist_models import (
    BorderNodeSettings,
    CallLibrarySettings,
    ExpressViSettings,
    FormulaSettings,
    FunctionSettings,
    HandleText,
    InvokeNodeSettings,
    NameText,
    NetlistInstance,
    NetlistInstanceKind,
    NetlistTerminalBinding,
    NodeLabelSettings,
    ObjectNodeSettings,
    PositionList,
    PropertyNodeSettings,
    RoleNodeSettings,
    SharedVariableSettings,
    SubviSettings,
    XDataNodeSettings,
)


def library_file_name(library: str | None) -> str | None:
    """The last part of a stored library path: the name a node's setup shows when
    it types nothing else."""
    return None if library is None else library.rsplit("/", 1)[-1]


def settings_class(kind: NetlistInstanceKind) -> type[NodeLabelSettings]:
    """The settings dataclass of a node ``kind``."""
    cls = LVNET_SETTINGS_BY_KEYWORD[_LVNET_INSTANCE_KEYWORDS[kind]]
    assert issubclass(cls, NodeLabelSettings)
    return cls


def instance_settings_class(instance: NetlistInstance) -> type[NodeLabelSettings]:
    """The settings dataclass of ``instance``: its kind's, or a Timed Loop data
    node's own (a function with a ``role``)."""
    if isinstance(instance.settings, XDataNodeSettings):
        return XDataNodeSettings
    return settings_class(instance.kind)


def _name_text(name: str | None) -> NameText | None:
    return None if name is None else NameText(name)


def _control_text(
    instance: NetlistInstance, control_text: ControlText
) -> HandleText | None:
    """The ``object=`` of a node attached to a control or a VI Server class: what it
    is attached to."""
    if instance.reference is None:
        return None
    return HandleText(control_target_text(instance.reference, control_text))


# The input of a Property or Invoke Node that takes the reference (``reference``).
_REFERENCE_INDEX = 0


def reference_class_word(lv_type: LVType | None) -> str | None:
    """The class word of a Property or Invoke Node's reference type: the one
    ``type_text`` writes inside ``VIServerRefnum{...}``; ``None`` when the type
    names no class."""
    return None if lv_type is None else lv_type.server_class


def reference_input_type(inputs: Sequence[NetlistTerminalBinding]) -> LVType | None:
    """The type of the reference input among the ``inputs`` of a Property or Invoke
    Node."""
    for binding in inputs:
        if binding.index == _REFERENCE_INDEX:
            return binding.lv_type
    return None


def stored_class_as_written(
    instance: NetlistInstance, *, verbose: bool
) -> NameText | None:
    """The ``stored-class=`` of a Property or Invoke Node: the class name the node
    stores, in verbose text and only where it differs from the class word of its
    reference type (a node whose reference type names no class always states it)."""
    word = reference_class_word(reference_input_type(instance.inputs))
    if not verbose or instance.object_name == word:
        return None
    return _name_text(instance.object_name)


def stored_class_read(
    settings: PropertyNodeSettings | InvokeNodeSettings,
    reference_type: LVType | None,
) -> str | None:
    """The class name a Property or Invoke Node stores: the ``stored-class=`` it
    writes, else the class word of its reference type."""
    if settings.stored_class is not None:
        return str(settings.stored_class)
    return reference_class_word(reference_type)


def _stated_pattern(
    instance: NetlistInstance, entry_pattern: int | None, verbose: bool
) -> int | None:
    """The ``pattern=`` of a call's line: its connector-pane pattern when verbose
    text does not already get it from the call's ``uses:`` entry."""
    return instance.pattern if verbose and instance.pattern != entry_pattern else None


def node_header_settings(
    instance: NetlistInstance,
    *,
    verbose: bool,
    control_text: ControlText = label_only_control_text,
    entry_pattern: int | None = None,
) -> NodeLabelSettings:
    """The settings ``instance`` writes: its label and caption, and its kind's own
    (a subVI's polymorphic VI, a function's primitive id and Compound Arithmetic
    mode, a formula's text, a Shared Variable's path). Terse text leaves out the
    primitive id, the label's shown flag, a label that is not shown and a call's
    ``pattern``, which verbose text states only when it is not the
    ``entry_pattern`` its ``uses:`` entry states."""
    common: dict[str, Any] = {
        "label": instance.label,
        "label_visible": instance.label_visible if instance.label is not None else None,
        "caption": instance.caption,
    }
    cls = instance_settings_class(instance)
    kind_settings = instance.settings
    if cls is XDataNodeSettings:
        assert isinstance(kind_settings, XDataNodeSettings)
        common["role"] = kind_settings.role
        common["object"] = kind_settings.object
        common["configuration"] = kind_settings.configuration
    elif cls is SubviSettings:
        common["polymorphic"] = (
            None if instance.polymorphic is None else NameText(instance.polymorphic)
        )
        common["pattern"] = _stated_pattern(instance, entry_pattern, verbose)
    elif cls is ExpressViSettings:
        if isinstance(kind_settings, ExpressViSettings):
            common["configuration"] = kind_settings.configuration
        common["pattern"] = _stated_pattern(instance, entry_pattern, verbose)
    elif cls is FunctionSettings:
        common["primitive_id"] = instance.primitive_id if verbose else None
        defaults = {
            o.setting: o.default for o in function_options(instance.primitive_id)
        }
        for word, value in instance.options.items():
            # An instance read from terse text has no primitive id and holds the
            # options the text stated, each one different from its default.
            if defaults.get(word) != value:
                common[option_field(word)] = value
        if isinstance(kind_settings, FunctionSettings):
            common["mode"] = kind_settings.mode
            common["unit_label"] = kind_settings.unit_label
            common["stored_class"] = kind_settings.stored_class if verbose else None
    elif cls is PropertyNodeSettings or cls is InvokeNodeSettings:
        common["stored_class"] = stored_class_as_written(instance, verbose=verbose)
        common["object"] = _control_text(instance, control_text)
        common["object_method_id"] = instance.object_method_id if verbose else None
        if cls is InvokeNodeSettings:
            common["method_code"] = instance.method_code if verbose else None
    elif cls is ObjectNodeSettings:
        if instance.kind is NetlistInstanceKind.GLOBAL_VARIABLE:
            assert instance.global_vi is not None
            common["object"] = HandleText(
                global_target_text(instance.global_vi, instance.name)
            )
        else:
            common["object"] = _control_text(instance, control_text)
    elif cls is BorderNodeSettings:
        if isinstance(kind_settings, BorderNodeSettings):
            common["side"] = kind_settings.side
            common["pair"] = kind_settings.pair
            common["stored_class"] = kind_settings.stored_class
        else:
            common["side"] = None
    elif cls is CallLibrarySettings:
        assert isinstance(kind_settings, CallLibrarySettings)
        common["convention"] = kind_settings.convention
        common["library"] = kind_settings.library
        common["thread"] = kind_settings.thread
        typed = kind_settings.library_name
        common["library_name"] = (
            None if typed == library_file_name(kind_settings.library) else typed
        )
    elif cls is FormulaSettings:
        common["text"] = instance.script
    elif cls is SharedVariableSettings and isinstance(
        kind_settings, SharedVariableSettings
    ):
        common["path"] = kind_settings.path
        common["object"] = HandleText(
            shared_target_text(
                instance.library, instance.library_unreadable, instance.name
            )
        )
    if issubclass(cls, RoleNodeSettings) and verbose and instance.row_terminals:
        common["object_"] = PositionList(instance.object_terminals)
        common["rows"] = PositionList(instance.row_terminals)
    return label_settings_as_written(cls(**common), verbose=verbose)


def _stated_options(settings: FunctionSettings) -> dict[str, bool]:
    """A function's options as its line states them: each option the function has
    (known by its primitive id) at its stated value or its default. A line with no
    primitive id (terse text) holds the stated ones only. An option the function
    does not have is an error."""
    stated = {
        word: getattr(settings, option_field(word))
        for word in all_option_settings()
        if getattr(settings, option_field(word)) is not None
    }
    if settings.primitive_id is None:
        return stated
    has = {o.setting: o.default for o in function_options(settings.primitive_id)}
    for word in stated:
        if word not in has:
            raise LvnetParseError(
                f"function with primitive-id={settings.primitive_id} has no "
                f"option {word!r}; it has: {', '.join(has) or 'none'}"
            )
    return {word: stated.get(word, default) for word, default in has.items()}


def instance_fields(settings: NodeLabelSettings) -> dict[str, Any]:
    """The ``NetlistInstance`` fields a read settings dataclass holds: the label (a
    label whose shown flag is not stated is shown, as terse text writes only shown
    labels), the caption and the kind's own."""
    fields: dict[str, Any] = {
        "label": settings.label,
        "label_visible": settings.label is not None
        and (settings.label_visible is None or settings.label_visible),
        "caption": settings.caption,
    }
    if isinstance(settings, SubviSettings):
        fields["polymorphic"] = (
            None if settings.polymorphic is None else str(settings.polymorphic)
        )
        fields["pattern"] = settings.pattern
    elif isinstance(settings, ExpressViSettings):
        fields["settings"] = ExpressViSettings(configuration=settings.configuration)
        fields["pattern"] = settings.pattern
    elif isinstance(settings, XDataNodeSettings):
        fields["settings"] = XDataNodeSettings(
            role=settings.role,
            object=settings.object,
            configuration=settings.configuration,
        )
    elif isinstance(settings, FunctionSettings):
        fields["primitive_id"] = settings.primitive_id
        fields["options"] = _stated_options(settings)
        if (
            settings.mode is not None
            or settings.unit_label is not None
            or settings.stored_class is not None
        ):
            fields["settings"] = FunctionSettings(
                mode=settings.mode,
                unit_label=settings.unit_label,
                stored_class=settings.stored_class,
            )
    elif isinstance(settings, PropertyNodeSettings | InvokeNodeSettings):
        fields["object_method_id"] = settings.object_method_id
        if isinstance(settings, InvokeNodeSettings):
            fields["method_code"] = settings.method_code
    elif isinstance(settings, BorderNodeSettings):
        fields["settings"] = BorderNodeSettings(
            side=settings.side, pair=settings.pair, stored_class=settings.stored_class
        )
    elif isinstance(settings, CallLibrarySettings):
        fields["settings"] = CallLibrarySettings(
            convention=settings.convention,
            library=settings.library,
            library_name=settings.library_name or library_file_name(settings.library),
            thread=settings.thread,
        )
    elif isinstance(settings, FormulaSettings):
        fields["script"] = settings.text
    elif isinstance(settings, SharedVariableSettings):
        fields["settings"] = SharedVariableSettings(path=settings.path)
    if isinstance(settings, RoleNodeSettings):
        fields["object_terminals"] = tuple(settings.object_ or ())
        fields["row_terminals"] = tuple(settings.rows or ())
    return fields


def instance_settings_to_json(instance: NetlistInstance) -> dict[str, Any]:
    """Every setting of ``instance`` by its lvnet name, as verbose text writes
    them, defaults included. A function's option has its value (its default when
    text leaves it out); a function without the option has no key for it, and a
    node with no rows has no ``object`` or ``rows``."""
    header = node_header_settings(instance, verbose=True)
    settings = settings_to_json(header)
    if isinstance(header, RoleNodeSettings) and not instance.row_terminals:
        del settings["object"], settings["rows"]
    for word in all_option_settings():
        settings.pop(word, None)
    if isinstance(header, FunctionSettings) and header.stored_class is None:
        del settings["stored-class"]
    settings.update(instance.options)
    return settings
