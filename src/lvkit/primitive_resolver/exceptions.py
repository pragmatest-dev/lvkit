"""Exceptions raised when a primitive or one of its terminals is unresolvable.

Both exceptions carry the graph-observed context (terminals, directions,
types) needed to fill in the missing data/primitives.json entry — see the
module docstring in ``lvkit.primitive_resolver`` for the overall lookup
strategy these exceptions are the escape hatch for.
"""

from __future__ import annotations

from lvkit.conversion_gap import ConversionGap


class PrimitiveResolutionNeeded(ConversionGap):
    """Raised when a primitive has no definition in primitives.json.

    Same pattern as VILibResolutionNeeded — the whole primitive is unknown,
    here are all its terminals from the graph with directions and types.

    A node without a ``primResID`` (a Call Library Function Node, a class-
    resolved function) has ``prim_id=None`` and names its kind in
    ``node_kind`` (``"Call Library Function Node"``): nothing can be added to
    ``primitives.json`` for it, so the message states the gap instead.
    """

    def __init__(
        self,
        prim_id: int | str | None,
        prim_name: str,
        terminals: list[dict[str, str | int | bool | None]],
        vi_name: str | None = None,
        qualified_vi_name: str | None = None,
        node_kind: str | None = None,
        reason: str | None = None,
        placeholder: bool = False,
        node_label: str | None = None,
    ):
        self.placeholder = placeholder
        self.node_label = node_label
        self.prim_id = "" if prim_id is None else str(prim_id)
        self.node_kind = node_kind
        self.reason = reason
        self.prim_name = prim_name
        self.terminals = terminals
        self.vi_name = vi_name
        # Fully qualified name of the VI being converted (library + class +
        # name, e.g. "MyProject/utils/path_tools.lvlib:Build My Path.vi"),
        # so an LLM can find the source file. Optional — bare vi_name still
        # works as before.
        self.qualified_vi_name = qualified_vi_name
        super().__init__(self._format_message())

    @property
    def subject(self) -> str:
        """What the gap names: the node's label when it is of a class lvkit has no
        handler for, else its kind and name."""
        return self.node_label or f"{self.node_kind or 'Node'} {self.prim_name}"

    def summary(self) -> str:
        if self.placeholder:
            because = f": {self.reason}" if self.reason else ""
            return f"{self.prim_name} is not converted yet{because}"
        if self.prim_id and self.reason:
            return (
                f"primitive {self.prim_id} ({self.prim_name}) has no Python "
                f"yet: {self.reason}"
            )
        if self.prim_id:
            return f"primitive {self.prim_id} ({self.prim_name}) is not known"
        because = f": {self.reason}" if self.reason else ""
        return f"{self.subject} has no code generation yet{because}"

    def _format_message(self) -> str:
        if self.placeholder:
            because = f": {self.reason}" if self.reason else "."
            msg = (
                f"Primitive {self.prim_id} ({self.prim_name}) is known by name and "
                f"has no implementation yet{because}\n"
            )
        elif self.prim_id and self.reason:
            msg = (
                f"Primitive {self.prim_id} ({self.prim_name}) has no Python yet: "
                f"{self.reason}\n"
            )
        elif self.prim_id:
            msg = (
                f"Primitive resolution needed for {self.prim_id} ({self.prim_name}).\n"
            )
        else:
            because = f": {self.reason}" if self.reason else ""
            msg = f"{self.subject} has no code generation yet{because}"
            msg += "\n" if because.endswith(".") else ".\n"
        if self.qualified_vi_name:
            msg += f"  In VI: {self.qualified_vi_name}\n"
        elif self.vi_name:
            msg += f"  In VI: {self.vi_name}\n"
        if self.prim_id:
            msg += (
                "  Full connector pane (every terminal the heap serialized — wired\n"
                "  AND unwired — with its declared type; identify by this whole\n"
                "  signature, not just the wired ones):\n"
            )
        else:
            msg += "  Terminals:\n"
        for t in self.terminals:
            parts = [
                f"index={t['index']}",
                f"direction={t['direction']}",
                f"type={t['type']}",
            ]
            if "wired" in t:
                parts.append("wired" if t["wired"] else "UNWIRED")
            if t.get("name"):
                parts.append(f"name={t['name']}")
            msg += f"    - {' '.join(parts)}\n"
        if not self.terminals:
            msg += "    (none)\n"
        if self.placeholder and not self.reason:
            msg += (
                f"\n  Fix: give primitive {self.prim_id} a python_code in"
                f" .lvkit/primitives.json (project-local) or"
                f" data/primitives.json (cleanroom upstream)"
            )
        elif self.prim_id and not self.reason:
            msg += (
                f"\n  Fix: add primitive {self.prim_id} to"
                f" .lvkit/primitives.json (project-local) or"
                f" data/primitives.json (cleanroom upstream)"
            )
        return msg.rstrip("\n")


class TerminalResolutionNeeded(ConversionGap):
    """Raised when a specific wired terminal cannot be resolved to a known index.

    kind="primitive": a built-in LabVIEW primitive with a missing terminal index
    kind="vilib":     a vilib VI with a missing terminal index in data/vilib/
    kind="subvi":     a user project VI whose terminal name could not be resolved
    """

    def __init__(
        self,
        prim_id: str | int,
        prim_name: str,
        terminal_direction: str,
        terminal_type: str | None,
        available: list[dict[str, str | int | None]],
        vi_name: str | None = None,
        kind: str = "primitive",
    ):
        self.prim_id = str(prim_id)
        self.prim_name = prim_name
        self.terminal_direction = terminal_direction
        self.terminal_type = terminal_type
        self.available = available
        self.vi_name = vi_name
        self.kind = kind
        super().__init__(self._format_message())

    def summary(self) -> str:
        return (
            f"the {self.terminal_direction} terminal of {self.prim_name} "
            f"(type {self.terminal_type}) has no known index"
        )

    def _format_message(self) -> str:
        if self.kind == "vilib":
            header = f"Terminal resolution needed for vilib VI '{self.prim_name}'."
        elif self.kind == "subvi":
            header = f"Terminal resolution needed for project VI '{self.prim_name}'."
        else:
            header = (
                f"Terminal resolution needed for primitive"
                f" {self.prim_id} ({self.prim_name})."
            )
        msg = header + "\n"
        if self.vi_name:
            msg += f"  In VI: {self.vi_name}\n"
        msg += (
            f"  Wired terminal: direction={self.terminal_direction},"
            f" type={self.terminal_type}\n"
        )
        msg += "  Available resolver terminals (same direction, unassigned):\n"
        for t in self.available:
            msg += f"    - index={t['index']} name={t['name']} type={t['type']}\n"
        if not self.available:
            msg += "    (none available)\n"
        if self.kind == "vilib":
            msg += (
                f"\n  Fix: add/update terminal index in"
                f" .lvkit/data/vilib/<category>.json (project-local)"
                f" or data/vilib/<category>.json (upstream)"
                f" under VI '{self.prim_name}'"
            )
        elif self.kind == "subvi":
            msg += (
                f"\n  Fix: put '{self.prim_name}' at the path its caller records"
                f" (a <userlib>/<vilib>/<instrlib> path needs that folder named"
                f" with --userlib/--vilib/--instrlib) and make sure its terminal"
                f" names are present in the VI's front panel"
            )
        else:
            msg += (
                f"\n  Fix: add primitive {self.prim_id} to"
                f" .lvkit/data/primitives.json (project-local)"
                f" or data/primitives.json (upstream)"
            )
        return msg
