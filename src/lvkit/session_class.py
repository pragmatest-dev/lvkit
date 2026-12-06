"""The annotation a VI stores for a session reference control (an ``STR`` section).

A control that holds an instrument or driver session (a VISA resource, an IVI
session such as niFgen or niScope, a DAQmx task) has a tag part whose
``variantIndex`` is the ``Index`` of one ``STR`` section of the VI. The section
is a Variant whose attributes name the kind of session. See
``labview-binary-format.md``, "STR sections".
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SessionClass:
    """One ``STR`` section's attributes, as stored; None for an attribute the
    section does not have. ``other`` holds the (name, text) of any attribute
    this list does not name."""

    type_class: str | None = None
    display_filter: int | None = None
    class_string: str | None = None
    sub_type_class: str | None = None
    is_rt_context: int | None = None
    project_filter: int | None = None
    device: str | None = None
    other: tuple[tuple[str, str], ...] = ()
