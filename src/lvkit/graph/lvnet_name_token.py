"""A name as a token of the lvnet text: bare when the grammar reads it back as that
name, else quoted and escaped (spec §2.2).

``lvnet_name_token`` is the one spelling of a terminal, enum-member or cluster-field
name; ``lvnet_control_name_token`` is the same for a front-panel control's name, which
is also quoted when its bare spelling would read as a literal or a reserved form
where a net is expected.
"""

from __future__ import annotations

from .lvnet_grammar import (
    _LVNET_DEFAULT_CONSTRUCTOR_SUFFIX,
    _LVNET_ID_SUFFIX_RE,
    _LVNET_RESERVED_CONTROL_NAMES,
    _LVNET_RESERVED_CONTROL_PREFIXES,
    _LVNET_STRUCTURE_NET_TEXT_RE,
    _LVNET_TERMINAL_SEP,
)
from .lvnet_scalar import lvnet_literal_token
from .lvnet_settings import ends_in_settings_group
from .lvnet_value_read import is_scalar_value_text
from .lvnet_value_write import opens_value_constructor

_UNSAFE_SEQUENCES = (" : ", ", ", " = ", " ; ")


def name_is_safe_bare(name: str) -> bool:
    """Whether a NAME can render BARE without breaking the parser. It is safe
    unless it (a) is empty, has leading/trailing whitespace or contains a
    control character (U+0000-U+001F, e.g. a line break), (b) contains a
    column-delimiter SEQUENCE (`` : `` / ``, `` / `` = `` / `` ; ``) at all -- a bare
    ``:``/``,``/``=`` with no surrounding spaces is fine, e.g. ``(None: Create
    New)`` -- or (c) carries an UNBALANCED quote or brace/bracket, which would
    desync ``_find_first_top_level`` / ``split_top_level_commas``'s quote/depth
    tracking. A name with BALANCED embedded quotes/parens (``methodName
    ("runTest")``) stays bare, since the tracking still lands on the real
    separator. A name that OPENS with a quote would read as a quoted token, and
    one that ENDS with `` (id <digits>)`` as a terminal's identity suffix, so both
    are quoted; so is one that ENDS in a parenthesised group of ``name=value`` items
    (`` (a=b)``), which a reader would take for a header's settings (a group such as
    ``(ms)`` has no ``=`` and stays bare). A delimiter is looked for with the spaces
    the columns around the name add (``Sort devices by :`` ends in one), a backslash
    would read as an escape, and a run of spaces would read back as one."""
    padded = f" {name} "
    return bool(
        name
        and name == name.strip()
        and not name.startswith('"')
        and not _LVNET_ID_SUFFIX_RE.search(name)
        and not ends_in_settings_group(name)
        and not any(ord(ch) < 0x20 for ch in name)
        and not any(seq in padded for seq in _UNSAFE_SEQUENCES)
        and "\\" not in name
        and "  " not in name
        and name.count('"') % 2 == 0
        and name.count("{") == name.count("}")
        and name.count("[") == name.count("]")
    )


def lvnet_name_token(name: str) -> str:
    """One terminal / enum-member / cluster-field NAME in the lvnet grammar:
    bare when grammar-safe (``name_is_safe_bare``), else quoted +
    escaped (reusing ``lvnet_literal_token``'s string escaping) so a name
    carrying a column delimiter or an unbalanced quote/brace round-trips."""
    if name_is_safe_bare(name):
        return name
    return lvnet_literal_token(name)


def name_reads_as_literal(name: str) -> bool:
    """Whether a front-panel control NAME would read as something other than
    a net where a net is expected (§2.2): a Boolean / Not-a-Path / number
    literal, the ``default`` keyword, the ``?`` unwired mark, a ``Path(...)``
    or parenthesised form, a ``read <control>`` line, a rendered structure or
    Feedback Node net, or any name holding the ``::`` terminal separator."""
    if name in _LVNET_RESERVED_CONTROL_NAMES:
        return True
    if name.startswith(_LVNET_RESERVED_CONTROL_PREFIXES):
        return True
    if name.endswith(_LVNET_DEFAULT_CONSTRUCTOR_SUFFIX):
        return True
    if is_scalar_value_text(name) or opens_value_constructor(name):
        return True
    if _LVNET_TERMINAL_SEP in name:
        return True
    if _LVNET_STRUCTURE_NET_TEXT_RE.match(name):
        return True
    try:
        float(name)
    except ValueError:
        return False
    return True


def lvnet_control_name_token(name: str) -> str:
    """One front-panel control / indicator NAME in the lvnet grammar. It is a
    ``lvnet_name_token`` that is also quoted when the bare spelling would read
    as a literal or reserved form wherever the control's net is referenced
    (``name_reads_as_literal``) -- so a control literally named
    ``True`` renders ``"True"`` and is never read as the Boolean constant."""
    if name_reads_as_literal(name):
        return lvnet_literal_token(name)
    return lvnet_name_token(name)
