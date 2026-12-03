"""A wire's description: the text typed into the wire's Description box.

A ``signal`` element holds it in ``description`` (a ``cLStrObj``) as a list of
strings, the same list a control's description is stored in; the first string is
the description. An empty string (``[NULL]``) or no ``description`` reads "".
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from .fp_starting_properties import string_text


def wire_description(signal: ET.Element) -> str:
    """The description of a ``signal`` element; "" when it has none."""
    strings = signal.findall("description/strings/SL__arrayElement")
    return string_text(strings[0].text) if strings else ""
