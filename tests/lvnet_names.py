"""Test helper: lvnet text with the generated type names written out in full.

A type a VI's verbose text writes twice is named once in ``types:`` (spec §10.2).
``inline_named_types`` puts each definition back at its uses and drops the entry, so
a test about something else can assert the structure the text carries.
"""

from __future__ import annotations

import re

_ENTRY = re.compile(
    r"^ +type '((?:Cluster|Enum|Ring|ConnectorPane|UserEventRefnum"
    r"|EventRegistrationRefnum|VIServerRefnum|Map) \d+)' : (.*)$"
)


def inline_named_types(text: str, entries_from: str | None = None) -> str:
    """``text`` with each generated name replaced by its definition; the entries
    are those of ``text``, or of ``entries_from`` when ``text`` is one section of
    a document."""
    definitions: dict[str, str] = {}
    kept: list[str] = []
    for line in (entries_from or text).split("\n"):
        entry = _ENTRY.match(line)
        if entry is not None:
            definitions[entry.group(1)] = entry.group(2)
    for line in text.split("\n"):
        if _ENTRY.match(line) is None:
            kept.append(line)
    if not definitions:
        return text
    trailing = 0
    while kept and not kept[-1]:
        kept.pop()
        trailing += 1
    if kept and kept[-1] == "  types:":
        kept.pop()
    kept.extend([""] * trailing)
    result = "\n".join(kept)
    pattern = re.compile("'(" + "|".join(map(re.escape, definitions)) + ")'")
    while pattern.search(result):
        result = pattern.sub(lambda m: definitions[m.group(1)], result)
    return result
