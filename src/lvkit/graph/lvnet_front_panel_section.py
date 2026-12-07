"""The ``front-panel:`` section (spec §2): the writer and the reader of its lines.

Its lines are, in this order, ``pattern <n>`` (verbose, the connector pane's
pattern), one Terminal line per control and indicator of the panel (§3; verbose adds
the control's ``description "<text>"`` line under it), ``pane#<uid> with
(label="…")`` for each pane an event names and ``free-label#<uid> with
(text="…")`` for each free label.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from .interface_order import WiringRequirement
from .lvnet_cursor import Cursor, indent_len
from .lvnet_front_panel_line import (
    front_panel_line_text,
    read_front_panel_line,
)
from .lvnet_grammar import (
    _FRONT_PANEL_HEADER_LINE,
    _LVNET_INDENT,
    _LVNET_PATTERN_KEYWORD,
)
from .lvnet_handles import kind_handle_text, read_kind_handle
from .lvnet_quoted import (
    LvnetParseError,
    scan_quoted_literal,
    unescape_lvnet_string,
)
from .lvnet_scalar import lvnet_literal_token
from .lvnet_settings import (
    lvnet_settings_group,
    read_trailing_settings,
    validate_if_quoted,
)
from .lvnet_type_write import Expansion
from .models import FrontPanelFreeLabel, FrontPanelPane
from .netlist_models import (
    FormulaSettings,
    FrontPanelSettings,
    NetlistModule,
    PaneSettings,
)

PANE_WORD = "pane"
FREE_LABEL_WORD = "free-label"
DESCRIPTION_WORD = "description"
_CONTENT_INDENT = len(_LVNET_INDENT) * 2
_NESTED_INDENT = len(_LVNET_INDENT) * 3
_PATTERN_PREFIX = f"{_LVNET_PATTERN_KEYWORD} "
_DESCRIPTION_PREFIX = f"{DESCRIPTION_WORD} "


@dataclass(frozen=True)
class ParsedBoundaryTerminal:
    """One parsed ``in ``/``out`` front-panel line (§3, §5): the label, the
    terminal's front-panel uid (its ``#<uid>``) and block diagram uid (its
    ``terminal`` setting), the
    ``@<k>`` connector-pane slot (``None`` for a control that is not on the pane,
    which is how ``reconstruct_module`` tells an on-pane row from an off-pane one),
    the type, the requirement, the settings, the text after ``; default`` and the
    control's description."""

    name: str
    type: str
    direction: str  # "in" | "out"
    requirement: WiringRequirement
    default: str | None
    settings: FrontPanelSettings
    index: int | None = None
    uid: str | None = None
    terminal_uid: str | None = None
    description: str = ""


@dataclass(frozen=True)
class ParsedFrontPanelSection:
    """What a ``front-panel:`` section says."""

    pattern_id: int | None = None
    boundary: tuple[ParsedBoundaryTerminal, ...] = ()
    panes: tuple[FrontPanelPane, ...] = ()
    labels: tuple[FrontPanelFreeLabel, ...] = ()


def _pane_text(pane: FrontPanelPane) -> str:
    return kind_handle_text(PANE_WORD, pane.uid) + lvnet_settings_group(
        PaneSettings(pane.label)
    )


def _free_label_text(label: FrontPanelFreeLabel) -> str:
    return kind_handle_text(FREE_LABEL_WORD, label.uid) + lvnet_settings_group(
        FormulaSettings(text=label.text)
    )


def front_panel_section_lines(
    module: NetlistModule,
    shared: frozenset[str],
    expansion: Expansion | None = None,
    *,
    verbose: bool,
) -> list[str]:
    """The ``front-panel:`` section of ``module`` with its header, or no lines
    when it has nothing to write. ``shared`` holds the labels more than one control
    has: terse text writes ``#<uid>`` on those lines only, verbose text on every
    line. ``expansion`` says which named types a terminal writes by their
    structure."""
    indent = " " * _CONTENT_INDENT
    nested = " " * _NESTED_INDENT
    pane = module.connector_pane
    lines: list[str] = []
    if verbose and pane.pattern_id is not None:
        lines.append(f"{indent}{_PATTERN_PREFIX}{pane.pattern_id}")
    for terminal in pane.terminals:
        uid = terminal.front_panel_uid if verbose or terminal.name in shared else None
        lines.append(
            f"{indent}"
            f"{front_panel_line_text(terminal, uid, expansion, verbose=verbose)}"
        )
        if verbose and terminal.description:
            lines.append(
                f"{nested}{_DESCRIPTION_PREFIX}"
                f"{lvnet_literal_token(terminal.description)}"
            )
    lines.extend(f"{indent}{_pane_text(p)}" for p in module.panes)
    lines.extend(
        f"{indent}{_free_label_text(label)}" for label in module.front_panel_labels
    )
    return [_FRONT_PANEL_HEADER_LINE, *lines] if lines else []


def _description_text(content: str, where: str) -> str:
    text = content[len(_DESCRIPTION_PREFIX) :]
    if not text.startswith('"') or scan_quoted_literal(text, 0) != len(text):
        raise LvnetParseError(f"{where}: expected a quoted description: {content!r}")
    return unescape_lvnet_string(text)


def _text_or_none(value: str | None) -> str | None:
    return None if value is None else str(value)


def _read_terminal(content: str, line_no: int) -> ParsedBoundaryTerminal:
    where = f"line {line_no}"
    row = read_front_panel_line(content, where)
    if row.default is not None:
        validate_if_quoted(row.default, line_no)
    return ParsedBoundaryTerminal(
        name=row.name,
        type=row.type,
        direction="in" if row.direction == "input" else "out",
        requirement=row.requirement,
        default=row.default,
        settings=row.settings,
        index=row.index,
        uid=row.uid,
        terminal_uid=_text_or_none(row.settings.terminal),
    )


def _read_pane(content: str, where: str) -> FrontPanelPane:
    head, settings = read_trailing_settings(PaneSettings, content, where)
    uid = read_kind_handle(PANE_WORD, head)
    if uid is None:
        raise LvnetParseError(f"{where}: expected 'pane#<uid>': {content!r}")
    return FrontPanelPane(uid, settings.label if settings is not None else None)


def _read_free_label(content: str, where: str) -> FrontPanelFreeLabel:
    head, settings = read_trailing_settings(FormulaSettings, content, where)
    uid = read_kind_handle(FREE_LABEL_WORD, head)
    if uid is None or settings is None or settings.text is None:
        raise LvnetParseError(
            f"{where}: expected 'free-label#<uid> (text=\"…\")': {content!r}"
        )
    return FrontPanelFreeLabel(uid, settings.text)


def parse_front_panel_block(cursor: Cursor) -> ParsedFrontPanelSection:
    """Read the OPTIONAL ``front-panel:`` section at the cursor: an empty section
    when the next line is not its header (a document with nothing to show leaves it
    out)."""
    if cursor.peek() != _FRONT_PANEL_HEADER_LINE:
        return ParsedFrontPanelSection()
    cursor.take()
    pattern_id: int | None = None
    boundary: list[ParsedBoundaryTerminal] = []
    panes: list[FrontPanelPane] = []
    labels: list[FrontPanelFreeLabel] = []
    while True:
        line = cursor.peek()
        if line is None or indent_len(line) != _CONTENT_INDENT:
            break
        content = line[_CONTENT_INDENT:]
        line_no = cursor.line_no
        where = f"line {line_no}"
        cursor.take()
        if content.startswith(_PATTERN_PREFIX):
            try:
                pattern_id = int(content[len(_PATTERN_PREFIX) :])
            except ValueError:
                raise LvnetParseError(
                    f"{where}: 'pattern' value must be an integer conId: {line!r}"
                ) from None
        elif content.startswith((f"{PANE_WORD}#", f"{FREE_LABEL_WORD}#")):
            if content.startswith(f"{PANE_WORD}#"):
                panes.append(_read_pane(content, where))
            else:
                labels.append(_read_free_label(content, where))
        else:
            terminal = _read_terminal(content, line_no)
            following = cursor.peek()
            if (
                following is not None
                and indent_len(following) == _NESTED_INDENT
                and following[_NESTED_INDENT:].startswith(_DESCRIPTION_PREFIX)
            ):
                text = _description_text(
                    following[_NESTED_INDENT:], f"line {cursor.line_no}"
                )
                cursor.take()
                terminal = replace(terminal, description=text)
            boundary.append(terminal)
    return ParsedFrontPanelSection(
        pattern_id, tuple(boundary), tuple(panes), tuple(labels)
    )
