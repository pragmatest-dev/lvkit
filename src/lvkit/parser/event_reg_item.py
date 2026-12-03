"""The ``code`` of each row of a Register For Events node.

Each registered row is an ``eventRegItem`` dco inside one of the node's
terminals, listed in the node's ``dcoList``. Its ``code`` is a hex number the
file stores per row. In the sample corpus 0x03E8 is on every row
whose wire is a user-event refnum, cluster or array of them; on a row that
registers a control, the stored code is a different number. The number is kept
as stored (see ``labview-binary-format.md``, "Event registration item code").
"""

from __future__ import annotations

import xml.etree.ElementTree as ET


def event_row_codes(elem: ET.Element) -> tuple[int | None, ...]:
    """The ``code`` of each row of an ``eventRegNode``, in ``dcoList`` order and
    aligned with the rows ``_dco_list_terminal_uids`` returns (a ``dcoList``
    entry with no terminal has no row). None for a row with no ``code``."""
    dco_list = elem.find("dcoList")
    term_list = elem.find("termList")
    if dco_list is None or term_list is None:
        return ()
    code_by_dco: dict[str, int | None] = {}
    for term_elem in term_list.findall("SL__arrayElement"):
        dco = term_elem.find("dco")
        if term_elem.get("uid") and dco is not None and dco.get("uid"):
            code_by_dco[dco.get("uid", "")] = _hex_code(dco.findtext("code"))
    return tuple(
        code_by_dco[uid]
        for entry in dco_list.findall("SL__arrayElement")
        if (uid := entry.get("uid")) and uid in code_by_dco
    )


def _hex_code(text: str | None) -> int | None:
    """A stored hex number; None when absent or not hex."""
    if text is None:
        return None
    try:
        return int(text.strip(), 16)
    except ValueError:
        return None
