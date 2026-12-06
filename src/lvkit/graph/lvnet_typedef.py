"""lvnet text for a ``.ctl``: the ``control-file '<identity>' with (status=<word>):``
document of ``docs/_internal/design/netlist-language.md`` §2.1.

Sections, in this order, each left out when empty: ``type : <definition>[ ; default
<value>]`` (the control's type, §10.2, and its saved default, written when it differs
from the type's own), ``types:`` (every named type the definition reaches, §10.2) and
``uses:`` (the manifest of §7a, written by ``render_lvnet_uses``). Verbose adds the
``missing`` and ``found`` settings of a ``uses:`` entry. ``read_control_file``
(``lvnet_typedef_parse``) reads the text back.
"""

from __future__ import annotations

from ..models import LVType
from ..string_literal import quote_name
from .lvnet_front_panel_line import default_clause
from .lvnet_grammar import (
    _CONTROL_FILE_KEYWORD,
    _LVNET_ANNOTATION_SEP,
    _LVNET_BLOCK_OPEN,
    _LVNET_DEFAULT_KEYWORD,
    _LVNET_INDENT,
    _LVNET_TYPE_SEP,
    _TYPE_KEYWORD,
)
from .lvnet_named_types import (
    iter_named_subtypes,
    named_identity,
    render_lvnet_named_types,
)
from .lvnet_settings import settings_group_text
from .lvnet_type_write import UNKNOWN, definition_text
from .lvnet_typedef_status import STATUS_KEY, status_word
from .lvnet_uses_block import render_lvnet_uses
from .lvnet_value_write import value_text
from .netlist_models import DependencyKind, NetlistDependency
from .typedef import TypedefInfo, TypedefRef


def _dependency(ref: TypedefRef) -> NetlistDependency:
    """``ref`` as a ``uses:`` entry, with the path the typedef stores for it."""
    stored = ref.stored
    return NetlistDependency(
        DependencyKind.for_node_type(ref.node_type),
        ref.qualified,
        None if stored is None else stored.stored,
        missing=stored is not None and stored.missing,
        found=None if stored is None else stored.found,
        strict=ref.strict,
    )


def _named_types(root: LVType) -> dict[str, LVType]:
    """Every NAMED type the control's type reaches, by name, excluding the control
    itself (its definition is the ``type :`` line)."""
    own = named_identity(root)
    seen: dict[str, LVType] = {}
    for name, lv_type in iter_named_subtypes(root):
        if name != own:
            seen.setdefault(name, lv_type)
    return dict(sorted(seen.items()))


def control_file_header(info: TypedefInfo) -> str:
    """``control-file '<identity>' with (status=<word>):``; the status is ``?`` when the
    file's records name none."""
    word = UNKNOWN if info.status is None else status_word(info.status)
    status = settings_group_text([f"{STATUS_KEY}={word}"])
    return f"{_CONTROL_FILE_KEYWORD} {quote_name(info.name)}{status}{_LVNET_BLOCK_OPEN}"


def render_lvnet_typedef(info: TypedefInfo, *, verbose: bool = False) -> str:
    """The lvnet ``control-file`` document for ``info``."""
    lines = [control_file_header(info)]
    try:
        uses = [_dependency(r) for r in info.uses]
    except ValueError as e:
        raise ValueError(f"{info.name}: {e}") from e
    type_line = (
        f"{_LVNET_INDENT}{_TYPE_KEYWORD}{_LVNET_TYPE_SEP}"
        f"{definition_text(info.root_type, values=value_text)}"
    )
    saved = default_clause(info.saved_default, info.root_type)
    if saved is not None:
        type_line += f"{_LVNET_ANNOTATION_SEP}{_LVNET_DEFAULT_KEYWORD} {saved}"
    lines.append(type_line)
    render_lvnet_named_types(_named_types(info.root_type), lines)
    render_lvnet_uses(uses, lines, verbose=verbose)
    return "\n".join(lines)
