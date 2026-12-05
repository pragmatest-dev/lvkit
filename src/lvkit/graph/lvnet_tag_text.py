"""The text of a reference's I/O name and of a reference control's own record
(spec §10.2).

``IOName{<kind>[, '<ident>']}`` is the I/O name type (a type descriptor of type
Tag, nested in a reference or alone): ``kind`` is the word of the stored tag kind
(the member name of ``RefnumTagKind`` in lowercase with dashes), ``?(tag-kind=<n>)``
when the stored number names no kind; a user-defined name type adds the name it
carries.

A control's own record extends its reference's braces, flat, after the type parts:
``variant-index=<n>, dll-name='<name>', dll-path="<path>",
session-class=Session(…)``; a part the file does not store is not written. The
record's kind is the nested I/O name type's; a control whose own kind is not that
(the reference stores no nested I/O name type) writes
``io-name : IOName{<kind>}`` first.
``Session(…)`` writes the attributes of the session annotation the same way
(``type-class``, ``display-filter``, ``class-string``, ``sub-type-class``,
``is-rt-context``, ``project-filter``, ``device``, ``other=['<name>'=<text>, …]``).
"""

from __future__ import annotations

from ..refnum_tag import RefnumTag, RefnumTagKind, refnum_tag_kind
from ..session_class import SessionClass
from ..string_literal import quote_name, quote_string
from .lvnet_lex import keyword_part, read_name, split_top_level
from .lvnet_quoted import LvnetParseError, scan_quoted_literal, unescape_lvnet_string
from .lvnet_unknown import TAG_KIND_KEY, read_number, unknown_text

IO_NAME_WORD = "IOName"
TYPE_NAME_KEY = "type-name"
SESSION_WORD = "Session"

IO_NAME_KEY = "io-name"
_VARIANT_INDEX_KEY = "variant-index"
_DLL_NAME_KEY = "dll-name"
_DLL_PATH_KEY = "dll-path"
_SESSION_KEY = "session-class"
_OTHER_KEY = "other"

# The keywords of a control's own record, in the order they are written.
RECORD_KEYS = (
    IO_NAME_KEY,
    _VARIANT_INDEX_KEY,
    _DLL_NAME_KEY,
    _DLL_PATH_KEY,
    _SESSION_KEY,
)

_STRING_ATTRIBUTES = (
    ("type-class", "type_class"),
    ("class-string", "class_string"),
    ("sub-type-class", "sub_type_class"),
    ("device", "device"),
)
_NUMBER_ATTRIBUTES = (
    ("display-filter", "display_filter"),
    ("is-rt-context", "is_rt_context"),
    ("project-filter", "project_filter"),
)


def _kind_word(kind: RefnumTagKind) -> str:
    return kind.name.lower().replace("_", "-")


_KIND_OF_WORD = {_kind_word(kind): kind for kind in RefnumTagKind}


def _constructor(word: str, parts: list[str]) -> str:
    return f"{word}({', '.join(parts)})"


def _session_text(session: SessionClass) -> str:
    parts = [
        f"{key}={quote_name(value)}"
        for key, attr in _STRING_ATTRIBUTES
        if (value := getattr(session, attr)) is not None
    ]
    parts += [
        f"{key}={value}"
        for key, attr in _NUMBER_ATTRIBUTES
        if (value := getattr(session, attr)) is not None
    ]
    if session.other:
        pairs = ", ".join(
            f"{quote_name(name)}={quote_string(text)}" for name, text in session.other
        )
        parts.append(f"{_OTHER_KEY}=[{pairs}]")
    return _constructor(SESSION_WORD, parts)


def _kind_text(code: int) -> str:
    kind = refnum_tag_kind(code)
    if kind is not None:
        return _kind_word(kind)
    return unknown_text(TAG_KIND_KEY, str(code))


def _read_kind(word: str) -> int:
    number = read_number(word, TAG_KIND_KEY)
    if number is not None:
        return number
    if word in _KIND_OF_WORD:
        return int(_KIND_OF_WORD[word])
    raise LvnetParseError(f"not a tag kind: {word!r}")


def io_name_text(code: int | None, ident: str | None) -> str:
    """``IOName{…}`` for an I/O name type of stored kind ``code`` and own name
    ``ident``; bare ``IOName`` when the type stores no kind."""
    if code is None:
        return IO_NAME_WORD
    parts = [_kind_text(code)]
    if ident is not None:
        parts.append(quote_name(ident))
    return f"{IO_NAME_WORD}{{{', '.join(parts)}}}"


def read_io_name(parts: list[str]) -> tuple[int | None, str | None]:
    """The stored kind and own name of the braces of ``IOName{…}``."""
    if not parts:
        return None, None
    if len(parts) > 2:
        raise LvnetParseError(f"an I/O name is a kind and a name: {parts!r}")
    code = _read_kind(parts[0])
    return code, read_name(parts[1])[0] if len(parts) == 2 else None


def _read_io_name_text(text: str) -> int | None:
    prefix = f"{IO_NAME_WORD}{{"
    if text == IO_NAME_WORD:
        return None
    if not (text.startswith(prefix) and text.endswith("}")):
        raise LvnetParseError(f"expected {IO_NAME_WORD}{{…}}, found {text!r}")
    return read_io_name(split_top_level(text[len(prefix) : -1], ","))[0]


def record_parts(tag: RefnumTag, nested_code: int | None) -> list[str]:
    """The parts of a control's own record, in ``RECORD_KEYS`` order; ``nested_code``
    is the kind of the reference's nested I/O name type (None when it has none)."""
    parts = []
    if tag.tag_code is not None and tag.tag_code != nested_code:
        parts.append(f"{IO_NAME_KEY} : {io_name_text(tag.tag_code, None)}")
    if tag.variant_index is not None:
        parts.append(f"{_VARIANT_INDEX_KEY}={tag.variant_index}")
    if tag.dll_name is not None:
        parts.append(f"{_DLL_NAME_KEY}={quote_name(tag.dll_name)}")
    if tag.dll_path is not None:
        parts.append(f"{_DLL_PATH_KEY}={quote_string(tag.dll_path)}")
    if tag.session_class is not None:
        parts.append(f"{_SESSION_KEY}={_session_text(tag.session_class)}")
    return parts


def _arguments(text: str, word: str) -> list[str]:
    prefix = f"{word}("
    if not (text.startswith(prefix) and text.endswith(")")):
        raise LvnetParseError(f"expected {word}(…), found {text!r}")
    return split_top_level(text[len(prefix) : -1], ",")


def _keyed(parts: list[str], text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for part in parts:
        pair = keyword_part(part)
        if pair is None or pair[0] in found:
            raise LvnetParseError(f"not a part of {text!r}: {part!r}")
        found[pair[0]] = pair[1]
    return found


def _string(text: str) -> str:
    if scan_quoted_literal(text, 0) != len(text):
        raise LvnetParseError(f"expected a string, found {text!r}")
    return unescape_lvnet_string(text)


def _read_session(text: str) -> SessionClass:
    named = _keyed(_arguments(text, SESSION_WORD), text)
    values: dict[str, object] = {}
    for key, attr in _STRING_ATTRIBUTES:
        if key in named:
            values[attr] = read_name(named.pop(key))[0]
    for key, attr in _NUMBER_ATTRIBUTES:
        if key in named:
            values[attr] = int(named.pop(key))
    other = named.pop(_OTHER_KEY, None)
    if other is not None:
        if not (other.startswith("[") and other.endswith("]")):
            raise LvnetParseError(f"expected [...] in {other!r}")
        pairs = []
        for item in split_top_level(other[1:-1], ","):
            name, end = read_name(item)
            if not item[end:].startswith("="):
                raise LvnetParseError(f"expected '<name>'=\"<text>\": {item!r}")
            pairs.append((name, _string(item[end + 1 :])))
        values["other"] = tuple(pairs)
    if named:
        raise LvnetParseError(f"not an attribute of {text!r}: {sorted(named)}")
    return SessionClass(**values)  # type: ignore[arg-type]


def read_record(named: dict[str, str], nested_code: int | None) -> RefnumTag:
    """The tag a control's own record writes: its ``RECORD_KEYS`` parts by keyword;
    its kind is ``io-name`` when written, else the nested I/O name type's."""
    own = named.get(IO_NAME_KEY)
    tag_code = nested_code if own is None else _read_io_name_text(own)
    index = named.get(_VARIANT_INDEX_KEY)
    dll_name = named.get(_DLL_NAME_KEY)
    dll_path = named.get(_DLL_PATH_KEY)
    session = named.get(_SESSION_KEY)
    return RefnumTag(
        tag_code=tag_code,
        dll_name=None if dll_name is None else read_name(dll_name)[0],
        dll_path=None if dll_path is None else _string(dll_path),
        variant_index=None if index is None else int(index),
        session_class=None if session is None else _read_session(session),
    )
