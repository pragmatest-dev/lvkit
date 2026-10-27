"""Where each generated module lives: the project's own folder hierarchy.

A VI's module path is its project-relative file path: every folder is a package,
the file's stem is the module, and one transform (``module_part``) turns each part
into a Python name. A VI that has no file is placed by the path its caller recorded
for it (``<vilib>/Utility/error.llb/X.vi`` is ``vilib.utility.errorllb.x``). Paths
are unique, so modules are unique: no flat output and no collision numbering. Two
files whose parts transform to the same name stop generation, naming both.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from lvkit.codegen.ast_utils import module_part
from lvkit.graph import InMemoryVIGraph
from lvkit.graph.node_kinds import NodeType
from lvkit.vi_files import strip_vi_extension

# The package a VI known only by its name (no file, no recorded path) is placed in.
NAMELESS_PACKAGE = "vilib"


class ModuleCollisionError(Exception):
    """Two files that would generate the same module (or a module and a package of
    the same name)."""


@dataclass(frozen=True)
class ModulePlace:
    """The packages (outermost first) and the module a file is generated as."""

    packages: tuple[str, ...]
    module: str

    @property
    def parts(self) -> tuple[str, ...]:
        return (*self.packages, self.module)


def nameless_place(graph: InMemoryVIGraph | None, name: str) -> ModulePlace:
    """The place of a VI known only by its name."""
    display = graph.vi_display_name(name) if graph is not None else name
    stem = strip_vi_extension(display.split(":")[-1])
    return ModulePlace((NAMELESS_PACKAGE,), module_part(stem))


def _path_tokens(key: str) -> list[str] | None:
    """The parts of a file key or a recorded path; None for a bare name."""
    tokens = [t for t in re.split(r"[\\/]", key) if t]
    return tokens if len(tokens) > 1 or os.path.isabs(key) else None


class ModuleLayout:
    """The module of every key in ``keys``."""

    def __init__(
        self,
        graph: InMemoryVIGraph,
        keys: list[str],
        shared: frozenset[str] = frozenset(),
    ) -> None:
        """``shared`` keys (the variants of a polymorphic VI) are generated in
        their wrapper's module and take no module of their own."""
        self._graph = graph
        absolute = [k for k in keys if os.path.isabs(k)]
        self._root = (
            os.path.commonpath([os.path.dirname(k) for k in absolute])
            if absolute
            else ""
        )
        self.places: dict[str, ModulePlace] = {}
        self.nameless: list[str] = []
        for key in keys:
            if key not in shared:
                self.places[key] = self._place(key)
        self._shared = {key: self._place(key) for key in keys if key in shared}
        self._check_unique()

    def _place(self, key: str) -> ModulePlace:
        tokens = _path_tokens(key)
        try:
            node_type = self._graph.node_type(key)
        except KeyError:
            node_type = None
        if tokens is None:
            self.nameless.append(key)
            return nameless_place(self._graph, key)
        if os.path.isabs(key):
            tokens = PurePosixPath(os.path.relpath(key, self._root)).parts
        *folders, name = tokens
        stem = strip_vi_extension(name) if node_type in (None, NodeType.VI) else name
        return ModulePlace(
            tuple(module_part(f) for f in folders if f != "."), module_part(stem)
        )

    def place_beside(self, key: str, sibling_key: str) -> ModulePlace:
        """``key`` (a polymorphic wrapper with no file) in the package of the
        variant ``sibling_key``."""
        sibling = self.places.get(sibling_key) or self._shared[sibling_key]
        stem = strip_vi_extension(self._graph.vi_display_name(key).split(":")[-1])
        place = ModulePlace(sibling.packages, module_part(stem))
        self.places[key] = place
        return place

    def packages_of(self, key: str) -> tuple[str, ...]:
        """The packages that hold the file ``key`` (a folder, a library or a
        class file): where its members' modules are looked for."""
        tokens = _path_tokens(key)
        if tokens is None:
            return (NAMELESS_PACKAGE,)
        if os.path.isabs(key):
            tokens = PurePosixPath(os.path.relpath(key, self._root)).parts
        return tuple(module_part(f) for f in tokens[:-1] if f != ".")

    def _check_unique(self) -> None:
        owner: dict[tuple[str, ...], str] = {}
        for key, place in self.places.items():
            if place.parts in owner:
                raise ModuleCollisionError(
                    f"{owner[place.parts]!r} and {key!r} both generate the module "
                    f"{'.'.join(place.parts)}."
                )
            owner[place.parts] = key
        for key, place in self.places.items():
            for depth in range(1, len(place.parts)):
                other = owner.get(place.parts[:depth])
                if other is not None:
                    raise ModuleCollisionError(
                        f"{other!r} generates the module "
                        f"{'.'.join(place.parts[:depth])}, which is also the "
                        f"package of {key!r}."
                    )
