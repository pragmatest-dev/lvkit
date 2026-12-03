"""The colours of a front-panel object's parts, and the words each part goes by.

A control is made of parts, each saved with a ``partID`` (``ParsedFPPart.part_id``).
Each name is LabVIEW's word for a part the renderer or the format notes already
identify (``data/fp_part_names.json``; ``labview-binary-format.md`` "Front panel
structure"); an id with no name is read as ``part <n>`` (:func:`part_word`).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from functools import cache

from .._data import data_dir
from ..parser.models import (
    ParsedFPControl,
    ParsedFPDecoration,
    ParsedFPLabel,
    ParsedFPObject,
    ParsedFPPart,
    ParsedFPSubPanel,
)
from .text import transition

# A colour by the place it is recorded: ``{place: (what it colours, #RRGGBB or
# None for the default)}``.
ColourKey = tuple[object, ...]
Colours = dict[ColourKey, tuple[str, str | None]]


@cache
def part_names() -> dict[int, str]:
    """The part ids that have a name, from ``data/fp_part_names.json``."""
    path = data_dir() / "fp_part_names.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {int(part_id): name for part_id, name in raw["parts"].items()}


def part_word(part_id: int | None, position: int) -> str:
    """The name of the part with ``part_id`` that is the ``position``-th (from 0)
    of its holder: LabVIEW's word when the table has one, else ``part <n>``."""
    name = part_names().get(part_id) if part_id is not None else None
    return name if name is not None else f"part {position + 1}"


def _part_name(parts: Sequence[ParsedFPPart], index: int) -> str:
    """The name of ``parts[index]`` among its siblings: its word, numbered when a
    sibling has the same one."""
    part = parts[index]
    name = part_word(part.part_id, index)
    same = [i for i, p in enumerate(parts) if p.part_id == part.part_id]
    if part.part_id in part_names() and len(same) > 1:
        return f"{name} {same.index(index) + 1}"
    return name


def _part_colours(
    parts: Sequence[ParsedFPPart],
    prefix: tuple[object, ...] = (),
    named: str = "",
) -> Colours:
    """The literal colours of ``parts`` (and their sub-parts and states) by the
    part's place; each says which part and which colour it is."""
    out: Colours = {}
    for index, part in enumerate(parts):
        place = (*prefix, part.part_id, part.part_class, index)
        name = f"{named}{_part_name(parts, index)}"
        for which, value in (
            ("foreground", part.fg_color),
            ("background", part.bg_color),
            ("text", part.text_color),
        ):
            out[(*place, which)] = (f"{name} {which} colour", value)
        for state_index, state in enumerate(part.states):
            for which, value in (
                ("foreground", state.fg_color),
                ("background", state.bg_color),
            ):
                out[(*place, "state", state_index, which)] = (
                    f"{name} state {state_index + 1} {which} colour",
                    value,
                )
        out.update(_part_colours(part.parts, place, f"{name} > "))
    return out


def object_colours(obj: ParsedFPObject) -> Colours:
    """Every colour ``obj`` records, by the place it is recorded."""
    if isinstance(obj, ParsedFPControl | ParsedFPSubPanel):
        return _part_colours(obj.parts)
    if isinstance(obj, ParsedFPLabel | ParsedFPDecoration):
        return {
            ("fg",): ("foreground colour", obj.fg_color),
            ("bg",): ("background colour", obj.bg_color),
        }
    return {}


def colour_facts(before: Colours, after: Colours) -> list[str]:
    """One ``<part> <which> colour #A → #B`` fact for every place whose colour
    differs, over the places either version records (a colour only one side has
    reads as ``default`` on the other). A state's colour that changes the way its
    part's own colour does is the same fact, said once."""
    changed: dict[ColourKey, tuple[str, str, str]] = {}
    for key in [*after, *(k for k in before if k not in after)]:
        label, new = after[key] if key in after else (before[key][0], None)
        old = before[key][1] if key in before else None
        if new != old:
            changed[key] = (label, old or "default", new or "default")
    facts: list[str] = []
    for key, (label, old, new) in changed.items():
        of_part = (
            changed.get((*key[:-3], key[-1])) if key[-3:-2] == ("state",) else None
        )
        if of_part is not None and of_part[1:] == (old, new):
            continue
        facts.append(f"{label} {transition(old, new)}")
    return facts
