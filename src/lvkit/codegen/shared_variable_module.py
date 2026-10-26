"""Python module for the Shared Variables of a generated package.

A Shared Variable holds one value for everything that reads or writes it, as a
global variable does, and belongs to a project library, so it is named by the
library and the variable. The package gets a module, ``shared_variables``, that
holds each as a module-level name set to the variable's type default, and a
``<name>_timestamp`` set to ``0.0``; a VI that reads or writes the variable
imports the module and uses the attribute, so every VI that names the same
library and variable reaches the same value. A write also sets the timestamp to
``time.time()``.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

from lvkit.graph.models import AnyGraphNode

from .ast_utils import to_var_name, unique_names
from .errors import CodeGenError

SHARED_VARIABLES_MODULE = "shared_variables"


@dataclass(frozen=True)
class SharedVariableAttributes:
    """The names a shared variable has in the ``shared_variables`` module."""

    value: str
    timestamp: str


@dataclass
class SharedVariables:
    """The shared variables the VIs of one package use, in the order they were
    first used: each one's attributes and the source of its default value."""

    _attributes: dict[tuple[str, str], SharedVariableAttributes] = field(
        default_factory=dict
    )
    _defaults: dict[tuple[str, str], str] = field(default_factory=dict)

    def declare(
        self,
        library: str,
        variable: str,
        default: str,
        node: AnyGraphNode | None = None,
    ) -> SharedVariableAttributes:
        """The attributes of ``variable`` of ``library``, defining it on first use
        with ``default`` (source of the type's default value). A later use that
        gives another default means the variable has two types, which stops code
        generation."""
        key = (library, variable)
        if key not in self._attributes:
            taken = [name for a in self._attributes.values() for name in (a.value,)]
            value = unique_names([*taken, to_var_name(f"{library}_{variable}")])[-1]
            self._attributes[key] = SharedVariableAttributes(
                value, f"{value}_timestamp"
            )
            self._defaults[key] = default
        elif self._defaults[key] != default:
            raise CodeGenError(
                f"Shared Variable '{variable}' of '{library}' is used as two "
                f"types (defaults {self._defaults[key]} and {default}); it is "
                "defined once, in the shared_variables module",
                node,
            )
        return self._attributes[key]

    def build_module(self) -> str | None:
        """Module source defining every declared variable; None when there is
        none."""
        if not self._attributes:
            return None
        body: list[ast.stmt] = [
            ast.ImportFrom(
                module="__future__", names=[ast.alias(name="annotations")], level=0
            ),
            ast.ImportFrom(module="typing", names=[ast.alias(name="Any")], level=0),
        ]
        for key, attributes in self._attributes.items():
            body.append(
                ast.AnnAssign(
                    target=ast.Name(id=attributes.value, ctx=ast.Store()),
                    annotation=ast.Name(id="Any", ctx=ast.Load()),
                    value=ast.parse(self._defaults[key], mode="eval").body,
                    simple=1,
                )
            )
            body.append(
                ast.AnnAssign(
                    target=ast.Name(id=attributes.timestamp, ctx=ast.Store()),
                    annotation=ast.Name(id="float", ctx=ast.Load()),
                    value=ast.Constant(value=0.0),
                    simple=1,
                )
            )
        module = ast.Module(body=body, type_ignores=[])
        ast.fix_missing_locations(module)
        return ast.unparse(module)
