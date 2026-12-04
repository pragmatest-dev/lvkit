"""The ``(<settings>)`` of a node line, built from a ``NetlistInstance`` and read
back into one (spec §7).

A kind's settings are a dataclass that extends ``NodeLabelSettings``
(``netlist_models``): the label, whether it is shown and the caption belong to every
kind. ``node_header_settings`` fills the kind's dataclass from the instance for one
mode; ``instance_fields`` is its inverse, the instance fields a read dataclass
holds. ``lvnet_settings`` writes and reads the group itself.
"""

from __future__ import annotations

from typing import Any

from .lvnet_grammar import _LVNET_INSTANCE_KEYWORDS, LVNET_SETTINGS_BY_KEYWORD
from .lvnet_settings import label_settings_as_written
from .netlist_models import (
    FormulaSettings,
    FunctionSettings,
    NameText,
    NetlistInstance,
    NetlistInstanceKind,
    NodeLabelSettings,
    SharedVariableSettings,
    SubviSettings,
)


def settings_class(kind: NetlistInstanceKind) -> type[NodeLabelSettings]:
    """The settings dataclass of a node ``kind``."""
    cls = LVNET_SETTINGS_BY_KEYWORD[_LVNET_INSTANCE_KEYWORDS[kind]]
    assert issubclass(cls, NodeLabelSettings)
    return cls


def node_header_settings(
    instance: NetlistInstance, *, verbose: bool
) -> NodeLabelSettings:
    """The settings ``instance`` writes: its label and caption, and its kind's own
    (a subVI's polymorphic VI, a function's primitive id and Compound Arithmetic
    mode, a formula's text, a Shared Variable's path). Terse text leaves out the
    primitive id and the label's shown flag, and a label that is not shown."""
    common: dict[str, Any] = {
        "label": instance.label,
        "label_visible": instance.label_visible if instance.label is not None else None,
        "caption": instance.caption,
    }
    cls = settings_class(instance.kind)
    kind_settings = instance.settings
    if cls is SubviSettings:
        common["polymorphic"] = (
            None if instance.polymorphic is None else NameText(instance.polymorphic)
        )
    elif cls is FunctionSettings:
        common["primitive_id"] = instance.primitive_id if verbose else None
        if isinstance(kind_settings, FunctionSettings):
            common["mode"] = kind_settings.mode
    elif cls is FormulaSettings:
        common["text"] = instance.script
    elif cls is SharedVariableSettings and isinstance(
        kind_settings, SharedVariableSettings
    ):
        common["path"] = kind_settings.path
    return label_settings_as_written(cls(**common), verbose=verbose)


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
    elif isinstance(settings, FunctionSettings):
        fields["primitive_id"] = settings.primitive_id
        if settings.mode is not None:
            fields["settings"] = FunctionSettings(mode=settings.mode)
    elif isinstance(settings, FormulaSettings):
        fields["script"] = settings.text
    elif isinstance(settings, SharedVariableSettings):
        fields["settings"] = SharedVariableSettings(path=settings.path)
    return fields
