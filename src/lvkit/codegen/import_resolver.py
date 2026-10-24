"""The import statements a generated module needs for other generated modules."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class ModuleImport:
    """An import of a whole generated module: the statement and the name the
    module is bound to."""

    statement: str
    alias: str


@dataclass(frozen=True)
class NameImport:
    """An import of a generated class or function: the statement (empty when
    the module defines the name itself) and the name the module spells it as.
    Two imports of one module that derive the same name are told apart by an
    ``as`` alias."""

    statement: str
    name: str


class ImportResolver:
    """Resolves how a generated module refers to another generated module.

    ``function`` gives the import of a VI's function (a subVI call). ``module``
    gives the statement importing the VI's whole module (a Global VI, whose controls are
    the module's attributes), plus the name the module is bound to.
    ``type_import`` gives the statement importing the class generated for a
    LabVIEW class or typedef a VI names; ``node_import`` the one importing the
    class generated for a known class or typedef node. ``registry`` gives the
    import of the module that lists the generated VIs a VI can open by path or
    name (Open VI Reference).
    """

    def __init__(
        self,
        function_import: Callable[[str], NameImport],
        module_import: Callable[[str], ModuleImport],
        type_import: Callable[[str], NameImport | None],
        node_import: Callable[[str], NameImport],
        registry_import: Callable[[], ModuleImport],
    ) -> None:
        self._function_import = function_import
        self._module_import = module_import
        self._type_import = type_import
        self._node_import = node_import
        self._registry_import = registry_import

    def function(self, vi_name: str) -> NameImport:
        """The import of the VI's function and the name the module calls it by;
        an empty statement when the VI is the module being generated (a VI that
        calls itself defines the function it calls)."""
        return self._function_import(vi_name)

    def module(self, vi_name: str) -> ModuleImport:
        return self._module_import(vi_name)

    def type_import(self, type_ref: str) -> NameImport | None:
        """The statement importing the class of the LabVIEW class or typedef
        named ``type_ref``; None when the calling VI has no loaded dependency of
        that name."""
        return self._type_import(type_ref)

    def node_import(self, key: str) -> NameImport:
        """The statement importing the class generated for the class or typedef
        loaded at dependency key ``key``."""
        return self._node_import(key)

    def registry(self) -> ModuleImport:
        """The import of the module listing the generated VIs, bound to a name."""
        return self._registry_import()
