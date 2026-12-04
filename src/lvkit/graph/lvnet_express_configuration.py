"""The ``configuration`` setting of an Express VI call (lvnet spec §7).

The configuration is one cluster value (§10.3) whose fields are the input controls of
the call's saved copy, each written by its own type; a control at its type's default
is left out, and the setting is absent when every control is.
"""

from __future__ import annotations

from ..models import ClusterField, LVType, LVTypeKind, unique_names
from .express_vi import ExpressConfiguration
from .lvnet_value_write import undecoded_text, value_text
from .netlist_models import ValueText
from .netlist_value import pane_holds_type_default


def configuration_text(configuration: ExpressConfiguration) -> ValueText | None:
    """The configuration as the text of a cluster value, ``?(reason="…")`` when the
    copy could not be read, or ``None`` when every control holds its type's
    default."""
    if configuration.unreadable is not None:
        return ValueText(undecoded_text(configuration.unreadable))
    fields = [
        ClusterField(name=c.name, type=c.lv_type, labelled=bool(c.name))
        for c in configuration.controls
    ]
    held = {
        key: control.value
        for control, key in zip(
            configuration.controls,
            unique_names(c.name for c in configuration.controls),
            strict=True,
        )
        if control.value is not None
        and not pane_holds_type_default(control.value, control.lv_type)  # type: ignore[arg-type]
    }
    if not held:
        return None
    return ValueText(value_text(held, LVType(kind=LVTypeKind.CLUSTER, fields=fields)))
