"""What a function's input terminal holds when nothing is wired to it.

Both the primitive and the VI catalogs record it the same way, on the terminal:
``default`` is the LabVIEW value NI documents, and ``default_behavior`` is a
documented behaviour that is no value. A terminal with neither has no documented
default.

A ``default`` is a scalar (the value a decoded constant of the type has: a number,
a Boolean, a string, or a path text) or a JSON list, which is the value of an
array, a cluster or a Variant. The catalog does not say the terminal's type; the
call does (its recorded connector-pane type), and the list is read against it:

* an array: the list of its elements (``[]`` is the empty array); a
  multi-dimensional array is a list of lists
* a cluster: its fields in field order, each in its own form; a field the list
  leaves out holds its type's default, so ``[]`` is a cluster of defaults
* a Variant: ``[]``, the empty Variant

A list that is not a value of the call's type is reported where it is read and the
input shows the bare ``default``.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel

from .models import ScalarValue

DefaultData = ScalarValue | list[Any]


class DefaultBehavior(StrEnum):
    """A documented default that is no value."""

    REST = "rest"
    APPEND = "append"
    LAST_ELEMENT = "last element"
    CALLING_APPLICATION = "application of the calling VI"
    GENERIC_VI_REFERENCE = "generic VI reference"
    UNCHANGED = "unchanged"
    ALL_ATTRIBUTES = "all attributes"
    NEXT_INDEX = "previous index + 1"
    ENTIRE_DIMENSION = "entire row or column"
    LAST_DIRECTORY = "last directory viewed"
    CURRENT_TIME = "current date and time"
    FILE_DIALOG = "file dialog"
    NEW_TASK = "new task"
    WHOLE_IMAGE = "entire image"


class TerminalDefault(BaseModel):
    """The default fields of a catalog terminal."""

    default: DefaultData = None
    default_behavior: DefaultBehavior | None = None
    # NI documents the default as the data type's own (Scan From String's
    # ``default value``: "0 or an empty string, depending on the output data type";
    # Bundle's unwired ``cluster``: "the function creates a cluster"): the value is
    # whatever the call's type holds by default.
    default_of_type: bool = False
    # A default NI states for when another input of the node is not wired (Set
    # File Position: ``from`` is 2 when ``offset`` is unwired, else ``default``).
    # Keyed by the other input's catalog index; the lowest unwired index decides.
    default_when_unwired: dict[int, ScalarValue] = {}
    # What an unwired copy of this terminal holds when the node was resized to its
    # array types and the terminal repeats: in a later set of terminals, or as a
    # later dimension of its set (see ``graph/terminal_layout.py``).
    later_set_default_behavior: DefaultBehavior | None = None
    later_dimension_default_behavior: DefaultBehavior | None = None


def default_for_wiring(entry: TerminalDefault, wired: set[int]) -> DefaultData:
    """The value an unwired ``entry`` holds when the inputs at the indices in
    ``wired`` are wired: the ``default_when_unwired`` of the lowest-indexed input
    it names that is not wired, else ``default``."""
    for index in sorted(entry.default_when_unwired):
        if index not in wired:
            return entry.default_when_unwired[index]
    return entry.default
