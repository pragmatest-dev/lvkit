"""The text a change detail is written in: ``old → new``, a value as one line, and
the facts a control's name, type and caption share between the block-diagram
terminal diff and the front-panel diff."""

from __future__ import annotations

from ..graph.render_lvnet import lvnet_literal_token
from ..parser.models import ParsedFPControl

_ARROW = "→"


def transition(old: object, new: object) -> str:
    """``old → new``, the one form every modified change's detail reads in (the
    netlist text renderer maps its arrow to ASCII in one place)."""
    return f"{old} {_ARROW} {new}"


def value_disp(value: object) -> str:
    """Readable one-line display of a value for a change detail. A plain string
    shows as-is (no repr quote noise); anything else falls back to repr. Newlines
    and tabs are flattened so the detail stays one line."""
    s = value if isinstance(value, str) else repr(value)
    return " ".join(s.split())


def default_change(old: object, new: object) -> str | None:
    """The detail of a changed default value: ``default <old> → default <new>``.
    A side whose default lvkit cannot read is written ``?`` (lvnet's word for it);
    None when both are unreadable or equal."""
    if old == new:
        return None
    return transition(f"default {_default_disp(old)}", f"default {_default_disp(new)}")


def _default_disp(value: object) -> str:
    return "?" if value is None else value_disp(value)


def default_fact(a: ParsedFPControl, b: ParsedFPControl) -> str | None:
    """The detail of a changed default value of a control or cluster field, None
    when it did not change. A cluster's default is its fields' (each compared on
    its own), so a control with fields has none of its own."""
    if a.children or b.children:
        return None
    return default_change(a.default_value, b.default_value)


def type_text(control: ParsedFPControl) -> str:
    """A control's LabVIEW type as the diff shows it."""
    return control.lv_type.type_descriptor() if control.lv_type else "Any"


def caption_text(caption: str | None, visible: bool) -> str:
    """A control's caption as the diff shows it: the quoted text (``hidden`` when
    it is set but not shown), or ``(none)``."""
    if caption is None:
        return "(none)"
    quoted = lvnet_literal_token(caption)
    return quoted if visible else f"hidden {quoted}"


def identity_details(
    name: tuple[str | None, str | None],
    type_label: tuple[str, str],
    caption: tuple[tuple[str | None, bool], tuple[str | None, bool]],
) -> list[str]:
    """What changed in a control's name, type and caption, as ``old → new``
    parts (before, after) -- the facts a block-diagram terminal and a panel-only
    control are both diffed by."""
    parts: list[str] = []
    (name_a, name_b), (type_a, type_b) = name, type_label
    if type_a != type_b and name_a != name_b:
        parts.append(transition(f"{name_a} : {type_a}", f"{name_b} : {type_b}"))
    elif type_a != type_b:
        parts.append(transition(type_a, type_b))
    elif name_a != name_b:
        parts.append(transition(name_a, name_b))
    if caption[0] != caption[1]:
        shown = transition(caption_text(*caption[0]), caption_text(*caption[1]))
        parts.append(f"caption {shown}")
    return parts
