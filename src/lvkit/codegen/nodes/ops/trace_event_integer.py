"""Generate User-Defined Trace Event: NI gives no default for ``trace integer``,
which the function only reports beside the trace string, so an unwired one is
reported as not given (``None`` on the log record)."""

from __future__ import annotations

from lvkit.terminal_default import DefaultBehavior

from . import register_op_behaviors

register_op_behaviors("prim:2250", {DefaultBehavior.NOT_GIVEN: "None"})
