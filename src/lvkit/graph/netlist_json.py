"""The netlist and a typedef as JSON: pydantic writes and reads the model itself.

``NETLIST`` is a ``TypeAdapter`` over ``NetlistModule``; ``TYPEDEF`` one over
``TypedefInfo``. What pydantic cannot write alone is on the field or the type (a
type is ``json_types``, a value ``json_values``, a record's tag and its verbose-only
fields ``json_record``), so no second walk of the model exists. Reading back
(``netlist_from_json``) gives a ``NetlistModule`` directly.
"""

from __future__ import annotations

from typing import Any

from pydantic import TypeAdapter

from .json_descriptions import CTL_ROOT, VI_ROOT
from .json_record import NAMES, VERBOSE
from .json_schema import schema_of
from .netlist_models import NetlistModule
from .netref_text import net_names
from .typedef import TypedefInfo

NETLIST: TypeAdapter[NetlistModule] = TypeAdapter(NetlistModule)
TYPEDEF: TypeAdapter[TypedefInfo] = TypeAdapter(TypedefInfo)


def netlist_context(module: NetlistModule, *, verbose: bool = False) -> dict[str, Any]:
    """The context a dump of ``module`` is made with: whether it is verbose, and
    the names of the nodes and structures its references point at."""
    return {VERBOSE: verbose, NAMES: net_names(module)}


def netlist_to_dict(module: NetlistModule, *, verbose: bool = False) -> dict[str, Any]:
    """The netlist as JSON data: the one structure every ``--format json`` surface
    (describe, the MCP tools) returns. ``verbose`` adds what the lossless form holds
    beyond the terse one (the connector pane's wiring rules, classes and uids, the
    ``uses:`` manifest, the language)."""
    return NETLIST.dump_python(
        module,
        mode="json",
        by_alias=True,
        context=netlist_context(module, verbose=verbose),
    )


def netlist_to_json(module: NetlistModule, *, verbose: bool = False) -> bytes:
    """``netlist_to_dict`` as JSON text."""
    return NETLIST.dump_json(
        module, by_alias=True, context=netlist_context(module, verbose=verbose)
    )


def netlist_from_json(text: str | bytes) -> NetlistModule:
    """The netlist ``netlist_to_dict`` wrote, as a ``NetlistModule``."""
    return NETLIST.validate_json(text)


def typedef_to_dict(info: TypedefInfo, *, verbose: bool = False) -> dict[str, Any]:
    """A ``.ctl`` typedef as JSON data: the one shape ``describe --format json`` and
    the MCP ``read_ctl`` tool return."""
    return TYPEDEF.dump_python(
        info, mode="json", by_alias=True, context={VERBOSE: verbose}
    )


def vi_schema() -> dict[str, Any]:
    """The JSON Schema (draft 2020-12) of ``netlist_to_dict``, terse and verbose."""
    return schema_of(
        NETLIST,
        title="lvkit VI",
        description=(
            "A VI as lvkit describes it: its connector pane, its block diagram "
            "(nodes, structures, wires) and its front-panel facts."
        ),
        schema_id="https://github.com/pragmatest-dev/lvkit/docs/reference/schemas/vi.schema.json",
        properties=VI_ROOT,
    )


def ctl_schema() -> dict[str, Any]:
    """The JSON Schema (draft 2020-12) of ``typedef_to_dict``."""
    return schema_of(
        TYPEDEF,
        title="lvkit control",
        description=(
            "A .ctl typedef or custom control as lvkit describes it: its type, "
            "the files it uses and its saved default."
        ),
        schema_id="https://github.com/pragmatest-dev/lvkit/docs/reference/schemas/ctl.schema.json",
        properties=CTL_ROOT,
    )
