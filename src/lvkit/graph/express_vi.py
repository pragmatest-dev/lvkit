"""The configuration of an Express VI call (lvnet spec §7).

LabVIEW saves each Express VI call as a private copy of the VI in the calling
file, an embedded instance (``embedded_instances``) like a malleable VI's, and the
dialog's settings are the values its controls hold. The copy records the VI it was
made from: a ``.vim`` is a malleable VI, any other file makes the copy an Express VI.
A call's configuration is the copy's input controls with the value each saves.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..embedded_instances import CallerInstances, EmbeddedInstance
from ..models import LVType, unique_names
from ..vi_files import is_malleable_vi_file
from .control_default import default_for, saved_default


@dataclass(frozen=True)
class ExpressControl:
    """One input control of an Express VI's copy: its label, its type and the
    default it saves (``None`` when the file records none, so it holds its type's
    default)."""

    name: str
    lv_type: LVType | None
    # A ``ScalarValue`` or ``StructuredValue`` (``control_default.saved_default``),
    # typed ``object`` because graph nodes are validated and the structured value
    # is a recursive type.
    value: object


@dataclass(frozen=True)
class ExpressConfiguration:
    """The configuration of an Express VI call: the input controls of its saved copy
    in front-panel order. ``unreadable`` is why the copy could not be read, when it
    could not (``controls`` is then empty)."""

    controls: tuple[ExpressControl, ...]
    unreadable: str | None = None

    def by_name(self) -> list[tuple[str, ExpressControl]]:
        """Each control with its name, made unique."""
        names = unique_names(control.name for control in self.controls)
        return list(zip(names, self.controls, strict=True))


def _configuration_of(instance: EmbeddedInstance) -> ExpressConfiguration:
    controls = []
    for control in instance.parsed.front_panel.controls:
        if control.is_indicator:
            continue
        value, structured = default_for(control, control.lv_type)
        controls.append(
            ExpressControl(
                name=control.name,
                lv_type=control.lv_type,
                value=saved_default(control.lv_type, value, structured),
            )
        )
    return ExpressConfiguration(tuple(controls))


def express_configurations(
    embedded: CallerInstances,
) -> dict[str, ExpressConfiguration]:
    """The configuration of each Express VI among a caller's embedded instances, by
    the instance's name: every instance that records the VI it was made from, when
    that VI is not a ``.vim``."""
    configurations: dict[str, ExpressConfiguration] = {}
    for name, source in embedded.sources.items():
        if is_malleable_vi_file(source.name):
            continue
        failure = embedded.failures.get(name)
        if failure is not None:
            configurations[name] = ExpressConfiguration((), unreadable=str(failure))
        elif name in embedded.instances:
            configurations[name] = _configuration_of(embedded.instances[name])
    return configurations
