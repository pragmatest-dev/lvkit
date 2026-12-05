"""Read from Text File (primResID 8070).

NI ("Read from Text File Function", labview-api-ref,
``functions/read-from-text-file.html``): ``file`` "can be a refnum or absolute file
path. If it is a path, this function opens the file specified by the path";
``refnum out`` is the file that was read. The node's right-click options
(``data/function_options.json``) are Convert EOL, which turns the platform's end of
line into a line feed (a text file opened with Python's default newline handling),
and Read Lines, which makes ``text`` an array of strings, one per line, instead of
one string.
"""

from __future__ import annotations

import ast

from lvkit.function_options import option_is_on
from lvkit.graph.models import PrimitiveNode
from lvkit.graph.unwired_default import catalog_terminal_label, unwired_behavior

from ...ast_utils import build_assign
from ...context import CodeGenContext
from ...errors import UnknownDefault
from ...fragment import CodeFragment
from . import register_op_fragment
from ._flat_node import terminal
from ._regex_node import input_expression, string_variable


@register_op_fragment("READ_FROM_TEXT_FILE")
def read_from_text_file(
    node: PrimitiveNode, ctx: CodeGenContext
) -> CodeFragment | None:
    file_text = input_expression(ctx, node, 11)
    if file_text is None:
        file_term = terminal(node, "input", 11)
        behavior = (
            unwired_behavior(ctx.primitive_catalog, ctx.vilib_catalog, node, file_term)
            if file_term is not None
            else None
        )
        raise UnknownDefault(
            "Read from Text File",
            (
                catalog_terminal_label(
                    ctx.primitive_catalog, ctx.vilib_catalog, node, file_term
                )
                if file_term is not None
                else None
            )
            or "file",
            node,
            behavior,
        )
    statements: list[ast.stmt] = []
    file = string_variable(ctx, node, file_text, statements, "file")
    refnum_out = terminal(node, "output", 3)
    handle = (
        ctx.make_output_var("refnum_out", node.id, terminal_id=refnum_out.id)
        if refnum_out is not None
        else ctx.make_output_var("file_handle", node.id)
    )
    newline = (
        ""
        if option_is_on(node.prim_id, node.obj_flags, "convert-eol")
        else "newline='', "
    )
    lines = (
        ".splitlines()"
        if option_is_on(node.prim_id, node.obj_flags, "read-lines")
        else ""
    )
    source = (
        f"{handle} = {file} if hasattr({file}, 'read') "
        f"else open({file}, {newline}encoding='utf-8')"
    )
    statements.extend(ast.parse(source).body)
    bindings: dict[str, str] = {}
    if refnum_out is not None:
        bindings[refnum_out.id] = handle
    text_out = terminal(node, "output", 2)
    if text_out is not None:
        text = ctx.make_output_var("text", node.id, terminal_id=text_out.id)
        statements.extend(ast.parse(f"{text} = {handle}.read(){lines}").body)
        bindings[text_out.id] = text
    cancelled = terminal(node, "output", 1)
    if cancelled is not None:
        var = ctx.make_output_var("cancelled", node.id, terminal_id=cancelled.id)
        statements.append(build_assign(var, ast.Constant(False)))
        bindings[cancelled.id] = var
    return CodeFragment(statements=statements, bindings=bindings)
