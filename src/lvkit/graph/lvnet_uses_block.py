"""The ``uses:`` section (spec §7a): the writer and the reader of the dependency
manifest, entry by entry (``lvnet_uses_entry``).

Verbose text writes, indented under each ``subvi`` entry, the callee's connector pane
as the front-panel terminal lines of its own panel (``dependency_line_text``) and,
for the saved copy of a malleable VI, one ``type-specialization#<uid>
(subdiagram=<i>)`` line per Type Specialization Structure of the copy.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .lvnet_cursor import Cursor, indent_len
from .lvnet_front_panel_line import (
    FrontPanelLine,
    dependency_line_text,
    read_interface_line,
)
from .lvnet_grammar import _LVNET_INDENT, _USES_HEADER_LINE
from .lvnet_handles import kind_handle_text, read_kind_handle
from .lvnet_quoted import LvnetParseError
from .lvnet_settings import lvnet_settings_group, read_trailing_settings
from .lvnet_type_write import Expansion
from .lvnet_uses_entry import read_uses_entry, uses_entry_text
from .netlist_models import (
    ConnectorPaneTerminal,
    NetlistDependency,
    TypeSpecialization,
    TypeSpecializationSettings,
)

TYPE_SPECIALIZATION_WORD = "type-specialization"
_ENTRY_INDENT = len(_LVNET_INDENT) * 2
_INTERFACE_INDENT = len(_LVNET_INDENT) * 3


@dataclass(frozen=True)
class ParsedDependency:
    """One parsed ``uses:`` entry (§7a): its kind word, its fully qualified
    identity, the stored path (``None`` when the line carried none), the file
    status settings and, in verbose text, the connector-pane lines of a ``subvi``
    entry and the Type Specialization Structures of a malleable VI's copy."""

    kind: str
    qualified: str
    path: str | None = None
    interface: tuple[FrontPanelLine, ...] = field(default_factory=tuple)
    unreadable: str | None = None
    missing: bool = False
    found: str | None = None
    strict: bool = False
    type_specializations: tuple[TypeSpecialization, ...] = ()
    pattern: int | None = None


def type_specialization_text(specialization: TypeSpecialization) -> str:
    """``type-specialization#<uid> with (subdiagram=<i>)``."""
    handle = kind_handle_text(TYPE_SPECIALIZATION_WORD, specialization.uid)
    return handle + lvnet_settings_group(
        TypeSpecializationSettings(specialization.frame)
    )


def _interface_lines(
    interface: list[ConnectorPaneTerminal], expansion: Expansion | None
) -> list[str]:
    return [
        f"{' ' * _INTERFACE_INDENT}{dependency_line_text(t, expansion)}"
        for t in interface
    ]


def render_lvnet_uses(
    dependencies: list[NetlistDependency],
    lines: list[str],
    *,
    verbose: bool,
    expansion: Expansion | None = None,
) -> None:
    """Append the ``uses:`` section for ``dependencies`` to ``lines``; nothing
    when there are none. Terse text writes one entry for the copies of a file that
    read alike (it shows no connector pane). A connector pane holds the
    dependency's own copy of each typedef, written by its structure where
    ``expansion`` says it differs from the ``types:`` entry (spec §10.2)."""
    if not verbose:
        first: dict[tuple[object, ...], NetlistDependency] = {}
        for d in dependencies:
            first.setdefault((d.kind, d.qualified, d.path, d.unreadable), d)
        dependencies = list(first.values())
    if not dependencies:
        return
    lines.append(_USES_HEADER_LINE)
    for dep in dependencies:
        lines.append(f"{' ' * _ENTRY_INDENT}{uses_entry_text(dep, verbose=verbose)}")
        if verbose and dep.unreadable is None:
            lines.extend(_interface_lines(dep.interface, expansion))
            lines.extend(
                f"{' ' * _INTERFACE_INDENT}{type_specialization_text(s)}"
                for s in dep.type_specializations
            )


def _read_type_specialization(content: str, where: str) -> TypeSpecialization:
    head, settings = read_trailing_settings(TypeSpecializationSettings, content, where)
    uid = read_kind_handle(TYPE_SPECIALIZATION_WORD, head)
    if uid is None or settings is None:
        raise LvnetParseError(
            f"{where}: expected '{TYPE_SPECIALIZATION_WORD}#<uid> "
            f"(subdiagram=<i>)': {content!r}"
        )
    return TypeSpecialization(settings.subdiagram, uid)


def _read_interface(
    cursor: Cursor,
) -> tuple[tuple[FrontPanelLine, ...], tuple[TypeSpecialization, ...]]:
    """The connector-pane lines and type-specialization lines indented under a
    ``subvi`` entry, up to the first line that is neither."""
    terminals: list[FrontPanelLine] = []
    specializations: list[TypeSpecialization] = []
    while True:
        line = cursor.peek()
        if line is None or line.strip() == "" or indent_len(line) != _INTERFACE_INDENT:
            break
        content = line[_INTERFACE_INDENT:]
        where = f"line {cursor.line_no}"
        cursor.take()
        if content.startswith(f"{TYPE_SPECIALIZATION_WORD}#"):
            specializations.append(_read_type_specialization(content, where))
        else:
            terminals.append(read_interface_line(content, where))
    return tuple(terminals), tuple(specializations)


def parse_uses_block(cursor: Cursor) -> tuple[ParsedDependency, ...]:
    """Read the OPTIONAL ``uses:`` section at the cursor: ``()`` when the next
    line is not its header (a document with no dependencies leaves it out). Each
    entry is read by ``read_uses_entry``."""
    if cursor.peek() != _USES_HEADER_LINE:
        return ()
    cursor.take()
    entries: list[ParsedDependency] = []
    while True:
        line = cursor.peek()
        if line is None or indent_len(line) != _ENTRY_INDENT:
            break
        where = f"line {cursor.line_no}"
        cursor.take()
        entry = read_uses_entry(line[_ENTRY_INDENT:], where)
        interface, specializations = (
            ((), ()) if entry.unreadable is not None else _read_interface(cursor)
        )
        entries.append(
            ParsedDependency(
                kind=entry.kind.lvnet_word,
                qualified=entry.qualified,
                path=entry.path,
                interface=interface,
                unreadable=entry.unreadable,
                missing=entry.missing,
                found=entry.found,
                strict=entry.strict,
                type_specializations=specializations,
                pattern=entry.pattern,
            )
        )
    if not entries:
        raise LvnetParseError(
            "'uses:' header present but the block has no dependency entries"
        )
    return tuple(entries)
