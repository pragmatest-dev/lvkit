"""One ``uses:`` entry line (spec §7a): ``<kind> '<identity>' [with (<settings>)]``.

The settings are ``path="<stored path>"``, then ``missing=True`` (both modes),
``found="<path>"`` and, on a subVI, ``pattern=<id>`` (verbose), then
``status=strict-type-def`` for a strict type definition.
An assembly whose link record could not be read is ``assembly ?(reason="…")``.
One writer and one reader serve a VI's manifest and a ``.ctl`` document's.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..string_literal import quote_name, quote_string
from .lvnet_lex import read_name
from .lvnet_pane_type import PATTERN_KEY
from .lvnet_quoted import LvnetParseError, scan_quoted_literal, unescape_lvnet_string
from .lvnet_settings import settings_group_text, split_settings
from .lvnet_typedef_status import STATUS_KEY, STRICT_WORD
from .lvnet_unknown import REASON_KEY, UNKNOWN, read_unknown, unknown_text
from .netlist_models import DependencyKind, NetlistDependency

PATH_KEY = "path"
MISSING_KEY = "missing"
FOUND_KEY = "found"
_SETTING_NAMES = (PATH_KEY, MISSING_KEY, FOUND_KEY, PATTERN_KEY, STATUS_KEY)
_KIND_WORDS = {kind.lvnet_word: kind for kind in DependencyKind}


@dataclass(frozen=True)
class UsesEntry:
    """What one entry line says."""

    kind: DependencyKind
    qualified: str
    path: str | None = None
    missing: bool = False
    found: str | None = None
    strict: bool = False
    unreadable: str | None = None
    pattern: int | None = None


def uses_entry_text(dep: NetlistDependency, *, verbose: bool) -> str:
    """``dep`` as its entry line, without indent. ``found`` is a verbose setting."""
    word = dep.kind.lvnet_word
    if dep.unreadable is not None:
        return f"{word} {unknown_text(REASON_KEY, quote_string(dep.unreadable))}"
    settings: list[str] = []
    if dep.path is not None:
        settings.append(f"{PATH_KEY}={quote_string(dep.path)}")
    if dep.missing:
        settings.append(f"{MISSING_KEY}=True")
    if verbose and dep.found is not None:
        settings.append(f"{FOUND_KEY}={quote_string(dep.found)}")
    if verbose and dep.pattern is not None:
        settings.append(f"{PATTERN_KEY}={dep.pattern}")
    if dep.strict:
        settings.append(f"{STATUS_KEY}={STRICT_WORD}")
    text = f"{word} {quote_name(dep.qualified)}"
    return f"{text}{settings_group_text(settings)}"


def _string_value(text: str, where: str) -> str:
    if not text.startswith('"') or scan_quoted_literal(text, 0) != len(text):
        raise LvnetParseError(f"{where}: expected a quoted string, found {text!r}")
    return unescape_lvnet_string(text)


def _unreadable_reason(rest: str, where: str) -> str:
    reason = read_unknown(rest, REASON_KEY)
    if reason is None:
        raise LvnetParseError(
            f'{where}: expected {UNKNOWN}({REASON_KEY}="<reason>"): {rest!r}'
        )
    return _string_value(reason, where)


def read_uses_entry(content: str, where: str) -> UsesEntry:
    """The entry ``content`` (an entry line without its indent) writes. Raises
    ``LvnetParseError`` naming ``where`` for a word that is no dependency kind, a
    name that is not quoted, or a setting the entry does not have."""
    word, _, rest = content.partition(" ")
    kind = _KIND_WORDS.get(word)
    if kind is None:
        raise LvnetParseError(
            f"{where}: unrecognized 'uses:' kind {word!r} "
            f"(expected one of {sorted(_KIND_WORDS)}): {content!r}"
        )
    if rest.startswith(f"{UNKNOWN}("):
        if kind is not DependencyKind.ASSEMBLY:
            raise LvnetParseError(f"{where}: only an assembly entry is unreadable")
        return UsesEntry(kind, "", unreadable=_unreadable_reason(rest, where))
    head, items = split_settings(rest)
    identity, end = read_name(head) if head.startswith("'") else ("", -1)
    if end != len(head):
        raise LvnetParseError(
            f"{where}: expected a quoted identity after {word!r}: {content!r}"
        )
    if not identity:
        raise LvnetParseError(f"{where}: empty identity in 'uses:' entry: {content!r}")
    given = dict(items or [])
    if len(given) != len(items or []):
        raise LvnetParseError(f"{where}: a setting is repeated: {content!r}")
    unknown = sorted(set(given) - set(_SETTING_NAMES))
    if unknown:
        raise LvnetParseError(f"{where}: not a 'uses:' setting: {unknown}")
    path = given.get(PATH_KEY)
    found = given.get(FOUND_KEY)
    pattern = given.get(PATTERN_KEY)
    status = given.get(STATUS_KEY)
    if status is not None and status != STRICT_WORD:
        raise LvnetParseError(f"{where}: the status is {STRICT_WORD}: {status!r}")
    if given.get(MISSING_KEY, "True") != "True":
        raise LvnetParseError(f"{where}: missing is True when written: {content!r}")
    if pattern is not None and not pattern.isdigit():
        raise LvnetParseError(f"{where}: the pattern is a number: {pattern!r}")
    if pattern is not None and kind is not DependencyKind.SUBVI:
        raise LvnetParseError(f"{where}: only a subvi entry has a pattern: {content!r}")
    return UsesEntry(
        kind,
        identity,
        path=None if path is None else _string_value(path, where),
        missing=MISSING_KEY in given,
        found=None if found is None else _string_value(found, where),
        strict=status is not None,
        pattern=None if pattern is None else int(pattern),
    )
