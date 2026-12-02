"""A top-level control's synthesized caption."""

from __future__ import annotations

from ....parser.layout import Rect
from ....parser.models import ParsedFPControl, ParsedFPPart
from ...backend import Backend
from ...glyph import fit_label
from ...style import Theme
from ...text_style import LABEL_SIZE, draw_styled_text, part_style
from .base import CAPTION_PART_ID, LABEL_PART_ID, find_part, part_rect_of


def shown_text(ctrl: ParsedFPControl) -> str | None:
    """The one text a control shows above itself: its label when the label is
    visible, otherwise its caption when the caption is visible, otherwise
    nothing. The two are alternatives (no control shows both), and a hidden
    label draws no text at all."""
    if ctrl.label_visible:
        return ctrl.name
    if ctrl.caption_visible:
        return ctrl.caption
    return None


def _label_part_id(ctrl: ParsedFPControl) -> int:
    """The part whose text is shown: the label (16) when it is the visible
    text, else the caption (82)."""
    return LABEL_PART_ID if ctrl.label_visible else CAPTION_PART_ID


def draw_label(
    ctrl: ParsedFPControl,
    control_box: Rect,
    value_box: Rect,
    backend: Backend,
    theme: Theme,
    *,
    faded: bool = False,
) -> None:
    """A TOP-LEVEL control's shown text. It draws at the text part's own rect
    (relative to the control's ``control_box`` origin) -- where LabVIEW puts it,
    inside the control's box. A control with no such part gets the text
    synthesized just above its ``value_box``. A label or caption the control has
    but hides is drawn at its own part in a ``lv-hidden`` group, unless the
    control is itself hidden (``faded``: it is already inside one).

    Only called once per top-level control (see ``compose.draw_front_panel``)
    -- a nested cluster FIELD's caption is drawn by ``ClusterConstantGlyph``
    itself, at the field's own real heap rect, so it is never drawn twice."""
    name = shown_text(ctrl)
    if name:
        part = find_part(ctrl, _label_part_id(ctrl))
        if part is not None:
            _draw_part_text(ctrl, part, name, control_box, backend, theme)
        else:
            vx1, vy1, vx2, _vy2 = value_box
            label_y2 = vy1 - 2
            text = fit_label(name, vx2 - vx1, backend, LABEL_SIZE)
            backend.text(
                (vx1 + vx2) / 2, label_y2 - 3, text, LABEL_SIZE, fill=theme.text
            )
    for visible, part_id, text in (
        (ctrl.label_visible, LABEL_PART_ID, ctrl.name),
        (ctrl.caption_visible, CAPTION_PART_ID, ctrl.caption),
    ):
        part = find_part(ctrl, part_id)
        if visible or not text or part is None:
            continue
        if not faded:
            backend.begin_group(cls="lv-hidden")
        _draw_part_text(ctrl, part, text, control_box, backend, theme)
        if not faded:
            backend.end_group()


def _draw_part_text(
    ctrl: ParsedFPControl,
    part: ParsedFPPart,
    text: str,
    control_box: Rect,
    backend: Backend,
    theme: Theme,
) -> None:
    """``text`` at the rect of ``part``, relative to ``control_box``'s origin."""
    ox, oy = control_box[0], control_box[1]
    x1, y1, _x2, y2 = part_rect_of(part)
    style = part_style(part)
    draw_styled_text(
        backend,
        ox + x1 + 1.0,
        oy + (y1 + y2) / 2 + style.size * 0.34,
        text,
        style,
        theme.text,
    )
