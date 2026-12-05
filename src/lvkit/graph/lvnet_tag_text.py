"""The text of a reference control's tag (spec §10.2): the ``tag=`` part of a
reference type's braces.

``tag=Tag(kind=<word>[, variant-index=<n>][, dll-name='<name>'][, dll-path="<path>"]
[, session-class=Session(…)])``: ``kind`` is the word of the stored tag kind (the
member name of ``RefnumTagKind`` in lowercase with dashes), ``?(tag-kind=<n>)`` when the
stored number names no kind; a part the file does not store is not written.
``Session(…)`` writes the attributes of the session annotation the same way
(``type-class``, ``display-filter``, ``class-string``, ``sub-type-class``,
``is-rt-context``, ``project-filter``, ``device``, ``other=['<name>'=<text>, …]``).
"""

from __future__ import annotations

from ..refnum_tag import RefnumTag, RefnumTagKind
from ..session_class import SessionClass
from ..string_literal import quote_name, quote_string
from .lvnet_lex import keyword_part, read_name, split_top_level
from .lvnet_quoted import LvnetParseError, scan_quoted_literal, unescape_lvnet_string
from .lvnet_unknown import TAG_KIND_KEY, read_number, unknown_text

TAG_KEY = "tag"
TAG_WORD = "Tag"
SESSION_WORD = "Session"

_KIND_KEY = "kind"
_VARIANT_INDEX_KEY = "variant-index"
_DLL_NAME_KEY = "dll-name"
_DLL_PATH_KEY = "dll-path"
_SESSION_KEY = "session-class"
_OTHER_KEY = "other"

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


def tag_text(tag: RefnumTag) -> str:
    """``Tag(…)`` for ``tag``."""
    kind = tag.tag_type
    parts = []
    if kind is not None:
        parts.append(f"{_KIND_KEY}={_kind_word(kind)}")
    elif tag.tag_code is not None:
        parts.append(f"{_KIND_KEY}={unknown_text(TAG_KIND_KEY, str(tag.tag_code))}")
    if tag.variant_index is not None:
        parts.append(f"{_VARIANT_INDEX_KEY}={tag.variant_index}")
    if tag.dll_name is not None:
        parts.append(f"{_DLL_NAME_KEY}={quote_name(tag.dll_name)}")
    if tag.dll_path is not None:
        parts.append(f"{_DLL_PATH_KEY}={quote_string(tag.dll_path)}")
    if tag.session_class is not None:
        parts.append(f"{_SESSION_KEY}={_session_text(tag.session_class)}")
    return _constructor(TAG_WORD, parts)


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


def read_tag(text: str) -> RefnumTag:
    """The tag ``Tag(…)`` writes."""
    named = _keyed(_arguments(text, TAG_WORD), text)
    kind_word = named.pop(_KIND_KEY, None)
    tag_code: int | None = None
    if kind_word is not None:
        number = read_number(kind_word, TAG_KIND_KEY)
        if number is not None:
            tag_code = number
        elif kind_word in _KIND_OF_WORD:
            tag_code = int(_KIND_OF_WORD[kind_word])
        else:
            raise LvnetParseError(f"not a tag kind: {kind_word!r}")
    index = named.pop(_VARIANT_INDEX_KEY, None)
    dll_name = named.pop(_DLL_NAME_KEY, None)
    dll_path = named.pop(_DLL_PATH_KEY, None)
    session = named.pop(_SESSION_KEY, None)
    if named:
        raise LvnetParseError(f"not a part of {text!r}: {sorted(named)}")
    return RefnumTag(
        tag_code=tag_code,
        dll_name=None if dll_name is None else read_name(dll_name)[0],
        dll_path=None if dll_path is None else _string(dll_path),
        variant_index=None if index is None else int(index),
        session_class=None if session is None else _read_session(session),
    )
