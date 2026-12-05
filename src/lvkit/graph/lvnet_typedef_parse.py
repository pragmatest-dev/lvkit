"""Read a ``control-file`` document (spec §2.1) back to a ``TypedefInfo``: the
inverse of ``lvnet_typedef.render_lvnet_typedef``.

The text carries the control's identity, its status, the files it uses (with the
paths it stores for them), its type and saved default, and the named types the
type reaches. What the project knows and the file does not say stays unset: the
control's path (``key``, supplied by the caller), who owns or uses it, the path of
each file it uses on this machine, and the display text of the saved default
(``TypedefInfo.default``, ``elements`` and the fields' defaults, derived from
``saved_default``, the value the text carries). The fields' names, types and
nesting are those of the type.
"""

from __future__ import annotations

from .dependency_path import DependencyPath
from .lvnet_cursor import Cursor
from .lvnet_grammar import (
    _CONTROL_FILE_KEYWORD,
    _LVNET_ANNOTATION_SEP,
    _LVNET_BLOCK_OPEN,
    _LVNET_DEFAULT_KEYWORD,
    _LVNET_INDENT,
    _LVNET_SETTINGS_PREFIX,
    _LVNET_TYPE_SEP,
    _TYPE_KEYWORD,
)
from .lvnet_lex import read_name, split_type_prefix
from .lvnet_parse import parse_types_block
from .lvnet_quoted import LvnetParseError
from .lvnet_reconstruct_common import LvnetReconstructError, parse_pane_default
from .lvnet_type_read import TypeTable
from .lvnet_type_write import UNKNOWN
from .lvnet_typedef_status import STATUS_KEY, read_status
from .lvnet_uses_block import ParsedDependency, parse_uses_block
from .lvnet_value_read import read_value
from .netlist_models import DependencyKind
from .typedef import (
    TypedefInfo,
    TypedefRef,
    display_default,
    saved_elements,
    typedef_fields,
)

_TYPE_PREFIX = f"{_LVNET_INDENT}{_TYPE_KEYWORD}{_LVNET_TYPE_SEP}"
_DEFAULT_PREFIX = f"{_LVNET_ANNOTATION_SEP}{_LVNET_DEFAULT_KEYWORD} "


def _read_header(line: str) -> tuple[str, str]:
    """``(identity, status word)`` of the header line."""
    prefix = f"{_CONTROL_FILE_KEYWORD} "
    if not line.startswith(prefix) or not line[len(prefix) :].startswith("'"):
        raise LvnetParseError(
            f"line 1: expected a \"{prefix}'<identity>' with (status=<word>):\" "
            f"header, "
            f"got {line!r}"
        )
    identity, end = read_name(line, len(prefix))
    status_open = f"{_LVNET_SETTINGS_PREFIX}({STATUS_KEY}="
    close = f"){_LVNET_BLOCK_OPEN}"
    rest = line[end:]
    if not (rest.startswith(status_open) and rest.endswith(close)):
        raise LvnetParseError(
            f"line 1: expected '{_LVNET_SETTINGS_PREFIX}({STATUS_KEY}=<word>):' after "
            f"the identity: {line!r}"
        )
    return identity, rest[len(status_open) : -len(close)]


def _used_file(dep: ParsedDependency) -> TypedefRef:
    kind = DependencyKind.from_lvnet_word(dep.kind)
    try:
        node_type = kind.node_type
    except ValueError as error:
        raise LvnetParseError(f"a control cannot use: {error}") from None
    records_path = dep.path is not None or dep.missing or dep.found is not None
    return TypedefRef(
        node_type,
        dep.qualified,
        None,
        stored=DependencyPath(dep.path, dep.missing, dep.found)
        if records_path
        else None,
        strict=dep.strict,
    )


def _read_type_line(line: str | None) -> tuple[str, str | None]:
    """``(definition text, default text)`` of ``type : <definition>[ ; default
    <value>]``; the default text is None when the line has no clause."""
    if line is None or not line.startswith(_TYPE_PREFIX):
        raise LvnetParseError(f"expected a '{_TYPE_PREFIX.strip()}' line, got {line!r}")
    definition, rest = split_type_prefix(line[len(_TYPE_PREFIX) :])
    if not rest:
        return definition, None
    if not rest.startswith(_DEFAULT_PREFIX):
        raise LvnetParseError(f"text after the type: {rest!r}")
    return definition, rest[len(_DEFAULT_PREFIX) :]


def read_control_file(text: str, key: str) -> TypedefInfo:
    """The ``TypedefInfo`` of the ``control-file`` document ``text``, for the control
    at path ``key``. Raises ``LvnetParseError`` naming the line for anything that is
    not the form of §2.1."""
    lines = text.splitlines()
    if not lines:
        raise LvnetParseError("empty lvnet text: no 'control-file' header line")
    identity, word = _read_header(lines[0])
    status = None if word == UNKNOWN else read_status(word)
    cursor = Cursor(lines, pos=1)
    uses = parse_uses_block(cursor)
    line_no = cursor.line_no
    definition, default_text = _read_type_line(
        cursor.take() if cursor.peek() is not None else None
    )
    types = TypeTable(
        {k: (v.def_text, v.path) for k, v in parse_types_block(cursor).items()},
        read_value=read_value,
    )
    if cursor.peek() is not None:
        raise LvnetParseError(
            f"line {cursor.line_no}: unexpected line after the document: "
            f"{cursor.peek()!r}"
        )
    root = types.read(definition)
    if root is None:
        raise LvnetParseError(f"line {line_no}: a control's type is not '?'")
    try:
        saved = parse_pane_default(default_text, root)
    except LvnetReconstructError as error:
        raise LvnetParseError(f"line {line_no}: {error}") from None
    return TypedefInfo(
        key=key,
        name=identity,
        root_type=root,
        default=display_default(root, saved, typed=True),
        elements=saved_elements(root, saved),
        fields=typedef_fields(root.fields, saved),
        uses=tuple(_used_file(d) for d in uses),
        owned_by=(),
        used_by=(),
        status=status,
        saved_default=saved,
    )
