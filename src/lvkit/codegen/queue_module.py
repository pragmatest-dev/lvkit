"""Python module for the named queues of a generated package.

Every Obtain Queue whose name is a constant refers to the one queue of that name.
The package gets a module, ``queues``, that defines each as a module-level
``queue.Queue``; a VI that obtains the queue imports the module and reads the
attribute, so every VI that names the same queue reaches the same object.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

from lvkit.graph.models import AnyGraphNode

from .ast_utils import to_var_name, unique_names
from .errors import CodeGenError

QUEUES_MODULE = "queues"


@dataclass
class NamedQueues:
    """The named queues the VIs of one package obtain, in the order they were
    first obtained: each queue's attribute in the ``queues`` module and its
    maximum size (0 is unbounded)."""

    _max_sizes: dict[str, int] = field(default_factory=dict)
    _attributes: dict[str, str] = field(default_factory=dict)
    _uses_by_name: bool = False
    _uses_obtained: bool = False

    def use_obtained(self) -> str:
        """Define ``obtained``, the set of constant names an Obtain Queue has
        already obtained; the attribute it is."""
        self._uses_obtained = True
        return "obtained"

    def use_by_name(self) -> str:
        """Define ``by_name``, the dict of queues whose name is computed at run
        time; the attribute it is."""
        self._uses_by_name = True
        return "by_name"

    def declare(
        self, name: str, max_size: int, node: AnyGraphNode | None = None
    ) -> str:
        """The attribute of the queue called ``name``, defining it on first use.
        A later Obtain Queue that gives the queue another maximum size stops code
        generation: one module defines one queue."""
        if name not in self._max_sizes:
            taken = list(self._attributes.values())
            self._attributes[name] = unique_names([*taken, to_var_name(name)])[-1]
            self._max_sizes[name] = max_size
        elif self._max_sizes[name] != max_size:
            raise CodeGenError(
                f"Queue '{name}' is obtained with maximum sizes "
                f"{self._max_sizes[name] or -1} and {max_size or -1}; a named "
                "queue is defined once, in the queues module",
                node,
            )
        return self._attributes[name]

    def build_module(self) -> str | None:
        """Module source defining every declared queue; None when there is none."""
        if not (self._attributes or self._uses_by_name or self._uses_obtained):
            return None
        body: list[ast.stmt] = [
            ast.ImportFrom(
                module="__future__", names=[ast.alias(name="annotations")], level=0
            ),
            ast.ImportFrom(module="queue", names=[ast.alias(name="Queue")], level=0),
        ]
        if self._uses_obtained:
            body.append(
                ast.AnnAssign(
                    target=ast.Name(id="obtained", ctx=ast.Store()),
                    annotation=ast.parse("set[str]", mode="eval").body,
                    value=ast.Call(
                        func=ast.Name(id="set", ctx=ast.Load()), args=[], keywords=[]
                    ),
                    simple=1,
                )
            )
        if self._uses_by_name:
            body.append(
                ast.AnnAssign(
                    target=ast.Name(id="by_name", ctx=ast.Store()),
                    annotation=ast.parse("dict[str, Queue]", mode="eval").body,
                    value=ast.Dict(keys=[], values=[]),
                    simple=1,
                )
            )
        for name, attribute in self._attributes.items():
            body.append(
                ast.AnnAssign(
                    target=ast.Name(id=attribute, ctx=ast.Store()),
                    annotation=ast.Name(id="Queue", ctx=ast.Load()),
                    value=ast.Call(
                        func=ast.Name(id="Queue", ctx=ast.Load()),
                        args=[],
                        keywords=[
                            ast.keyword(
                                arg="maxsize",
                                value=ast.Constant(value=self._max_sizes[name]),
                            )
                        ],
                    ),
                    simple=1,
                )
            )
        body.insert(
            0,
            ast.Expr(
                value=ast.Constant(
                    value="Named queues shared by the package. Releasing a queue "
                    "shuts it down (queue.ShutDown), which needs Python 3.13 or later."
                )
            ),
        )
        module = ast.Module(body=body, type_ignores=[])
        ast.fix_missing_locations(module)
        return ast.unparse(module)
