"""The ``configuration`` setting of an Express VI call (lvnet spec §7).

The configuration is one cluster value (§10.3) whose fields are the input controls of
the call's saved copy, each written by its own type; a control at its type's default
is left out, and the setting is absent when every control is. Text carries the held
values but not the controls' types, so a configuration read from text holds each
value as written (``UntypedValue``) in a control with no type.
"""

from __future__ import annotations

from ..models import ClusterField, LVType, LVTypeKind, UndecodedValue, unique_names
from .express_vi import ExpressConfiguration, ExpressControl
from .lvnet_lex import find_top_level, read_name, split_top_level
from .lvnet_quoted import LvnetParseError
from .lvnet_type_write import CLUSTER_WORD
from .lvnet_value_read import read_value
from .lvnet_value_write import KEY_ASSIGN, POSITION_MARK, undecoded_text, value_text
from .netlist_value import pane_holds_type_default

_ITEM_QUOTES = "'\""


def _is_held(control: ExpressControl) -> bool:
    if control.value is None:
        return False
    if control.lv_type is None:
        return True
    return not pane_holds_type_default(control.value, control.lv_type)  # type: ignore[arg-type]


def configuration_text(configuration: ExpressConfiguration) -> str | None:
    """The configuration as the text of a cluster value, ``?(reason="…")`` when the
    copy could not be read, or ``None`` when every control holds its type's
    default."""
    if configuration.unreadable is not None:
        return undecoded_text(configuration.unreadable)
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
        if _is_held(control)
    }
    if not held:
        return None
    return value_text(held, LVType(kind=LVTypeKind.CLUSTER, fields=fields))


def has_held_controls(configuration: ExpressConfiguration) -> bool:
    """Whether the setting is written: the copy was unreadable or a control holds a
    value other than its type's default."""
    return configuration.unreadable is not None or any(
        _is_held(c) for c in configuration.controls
    )


def read_configuration(text: str) -> ExpressConfiguration:
    """The configuration ``text`` writes: one control per item, in the position its
    ``@<k>`` gives (a control the text leaves out holds its type's default and takes
    the place of an unnamed, valueless control)."""
    token = text.strip()
    value = read_value(token, None)
    if isinstance(value, UndecodedValue):
        return ExpressConfiguration((), unreadable=value.reason)
    head = f"{CLUSTER_WORD}("
    if not (token.startswith(head) and token.endswith(")")):
        raise LvnetParseError(f"expected {head}...) as a configuration: {token!r}")
    items = split_top_level(token[len(head) : -1], ",", quotes=_ITEM_QUOTES)
    controls: list[ExpressControl] = []
    for item in items:
        at = find_top_level(item, KEY_ASSIGN, quotes=_ITEM_QUOTES)
        if at == -1:
            raise LvnetParseError(f"expected <label>={KEY_ASSIGN}<value>: {item!r}")
        label, held = item[:at].strip(), item[at + 1 :].strip()
        name = ""
        if label.startswith("'"):
            name, end = read_name(label)
            label = label[end:]
        position: int | None = None
        if label.startswith(POSITION_MARK) and label[len(POSITION_MARK) :].isdigit():
            position = int(label[len(POSITION_MARK) :])
        elif label:
            raise LvnetParseError(f"not a control label: {item!r}")
        control = ExpressControl(name=name, lv_type=None, value=read_value(held, None))
        if position is not None:
            while len(controls) < position:
                controls.append(ExpressControl(name="", lv_type=None, value=None))
            if position < len(controls):
                controls[position] = control
                continue
        controls.append(control)
    return ExpressConfiguration(tuple(controls))
