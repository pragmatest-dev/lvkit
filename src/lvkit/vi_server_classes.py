"""The VI Server class a generic reference (``RefType="LVObjCtl"``) is of.

A VI file stores the class as a number, ``CtlFlags``. Every reader of that number
goes through ``class_of`` (``labview-binary-format.md``, "A generic VI Server
reference names its class in CtlFlags"). The rule, in order:

1. 1 is Application and 2 is VI (``vi_server_classes.json``);
2. 3 to 56 are the class NI's Class ID table names (``control_classes.json``);
3. any other number in ``vi_server_classes.json`` is the class in NI's VI Server
   Class Hierarchy that the stored node class names of that number equal exactly;
4. a number in no row is unknown: ``?0x<8 hex digits>``, never expanded by guess.
"""

from __future__ import annotations

import functools
import json

from ._data import data_dir
from .control_classes import class_ids

_PATH = data_dir() / "vi_server_classes.json"


@functools.cache
def _names() -> dict[int, str]:
    with open(_PATH, encoding="utf-8") as handle:
        raw = json.load(handle)
    names = {number: name for name, number in class_ids().items()}
    for code, row in raw["classes"].items():
        number = int(code, 16)
        if number in names:
            raise ValueError(f"{_PATH.name}: {code} is also in NI's Class ID table")
        names[number] = row["class"]
    return names


def unknown_class(number: int) -> str:
    """The text of a class number no row names: ``?0x00000042``."""
    return f"?0x{number:08X}"


def class_of(ctl_flags: str | None) -> str | None:
    """The VI Server class a reference's stored ``CtlFlags`` names: the class name,
    or ``?0x<8 hex digits>`` when no row names the number. None when the type
    stores no ``CtlFlags``."""
    if not ctl_flags:
        return None
    number = int(ctl_flags, 16)
    return _names().get(number, unknown_class(number))
