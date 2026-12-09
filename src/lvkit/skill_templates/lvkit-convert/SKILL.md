---
name: lvkit-convert
description: Use when the user wants to convert, port, or translate a LabVIEW VI (or a whole .lvclass/.lvlib) to Python or another language. Hand-writes an idiomatic port by understanding the VI's dataflow, then verifies it against lvkit's deterministic `lvkit generate` oracle. Teaches the LabVIEW-to-code gotchas an AI gets wrong by default (parallel branches, errors as values, value-copy semantics, loop/case defaults).
allowed-tools: Bash, Read, Write, Edit, Glob, Grep
---

# Convert a VI

**Understand the VI first, then write the port yourself — don't reach for
`lvkit generate` as the primary path.** Prefer MCP `read_vi(vi_path)` when
the lvkit MCP server is connected; otherwise its CLI twin:

```bash
lvkit describe "<vi-path>" --format json
```

Both return the identical structured netlist (see "Getting the facts"
below). Write `<vi-path>.py` by hand from those facts, applying the
guardrails below.

`lvkit generate` — CLI-only, no MCP tool — runs lvkit's own deterministic
AST pipeline. Use it as a **verification oracle**, not the primary
conversion path: an AI that just calls it and stops hasn't converted
anything, it's re-run a tool. Run it to get a second implementation to diff
your hand-written port against:

```bash
lvkit generate "<vi-path>" -o outputs
```

```
  vilib: 3
  ast:   12
Complete: 12 VIs generated, no gaps
```

Run both your hand-written port and `outputs/<vi>/<vi>.py` with the same
inputs and diff the results — behavioral equivalence, not a source-code
comparison. Any target language works this way; Python is the worked
example below because it's the only language `lvkit generate` emits today.

## Getting the facts

**MCP `read_vi(vi_path)`, else CLI `lvkit describe <vi-path> --format
json`** — both return the identical netlist in one call:
`{format, vi, inputs, outputs, components, body, properties, health, ...}`
(`docs/reference/schemas/vi.schema.json` is its JSON Schema).
Boundary `inputs`/`outputs` and every terminal carry the FAITHFUL LabVIEW
type as an object (`{"kind": "Error"}`, `{"kind": "Class", "class": {"name":
"TestCase.lvclass"}}`, `{"kind": "Enum", "items": [...]}`), never a Python
annotation. Each `output` also carries a `source` — the wire that drives that
indicator (`{node, name, terminal, index}`, or `null` if unwired) — so read
the VI's return wiring from there; don't infer which producer feeds an output
by type or position. `body` is a `kind`-tagged tree of nodes and structures —
structures (loops, cases, sequences) nest their frames' bodies, and wiring is
expressed by each input's `net`, not source order. `components` lists each
distinct subVI/primitive's typed port interface once. This one call gives you
everything — operations, wiring, structures, and constants — in one structured
tree instead of five separate reads.
`lvkit describe <vi-path> --format lvnet` (MCP: `read_vi(vi_path,
format="lvnet")`) prints the same facts as lvnet text, one item per line;
read the lvnet reading guide (MCP resource `lvkit://lvnet-guide`, or
https://pragmatest.com/lvkit/docs/reference/lvnet) before interpreting it.

**A structure's output is a named net, not a plain wire.** A value leaving a
structure depends on which case ran or which iteration it was, so the facts
give the structure's terminal a name and a consumer references that name: in
JSON `{structure, structure_kind, kind, direction, ordinal}` (`{"structure":
"139", "structure_kind": "case-structure", "kind": "tunnel", "direction":
"out", "ordinal": 0}`), in lvnet `<structure>#<uid>::<terminal>`. The kinds,
each with its own port:
- a **case output tunnel** (`structure_kind` `case-structure`, `kind`
  `tunnel`, `direction` `out`): the structure's `outputs` entry lists each
  case's source; port the `if/elif/else` (or `match`) on the selector. A case
  that leaves it unwired passes the type default (`0`/`False`/`""`), never
  `None`.
- a **shift register** (`kind` `shift-register`): an accumulator carried
  across iterations (initialized from its outside wire, each iteration writes
  the next value).
- a **loop output tunnel** (`structure_kind` `for-loop` or `while-loop`,
  `kind` `tunnel`, `direction` `out`): with `mode` `indexing` it builds a list
  one element per iteration (a comprehension); with no `mode` it passes only
  the final iteration's value.
- A **Feedback Node**: loop-carried state like a shift register, delayed by
  its `delay` setting.

`lvkit render <vi-path> -o <vi>.svg` (CLI-only, no MCP twin) gives the
faithful block-diagram picture when the netlist alone is ambiguous.

For facts about how OTHER VIs call this one, or what a typedef's fields are
project-wide, use `/lvkit-query` (`query` over the `node` view's
`callee_path` — cross-VI facts `read_vi` doesn't carry, since it's scoped to
one VI).

## The guardrails

Any agent can turn a dataflow graph into a function. What it gets wrong,
reliably, is the LabVIEW-isms below — that's the value of this skill.

**Wiring is truth, not source order.** LabVIEW has no statement order;
`body`'s `port -> source.net` bindings ARE the execution order. Two
operations with no wire between them ran in parallel in LabVIEW — don't
invent a sequence.

**Independent branches.** Branches with no wire between them may run in any
order in LabVIEW; one after the other is a valid order, and it is what
`lvkit generate` writes. Use real concurrency only where the VI needs it
(timing, waits that must overlap) — and watch for branches that DO share a
hidden dependency (a global, a reference, a queue) the wiring alone won't show
you.

**Errors are values, as on the wire.** An error cluster is a value: no error,
an error (`status` TRUE) or a warning (`status` FALSE with a code). A node
skips its work when an error came in on its error in, and its error out passes
that error on; a warning does not skip. A failure on one branch therefore does
not stop another branch, and Merge Errors gives the first error in input order.
`lvkit generate` writes exactly that: each VI takes `error_in` and returns a
result object with `error_out`; `None` is no error, `LabVIEWError` (in the
package's `errors.py`) is an error or warning; a guarded node is
`if err is None or not err.status:`.

```python
def my_vi(x, error_in=None):
    if error_in is None or not error_in.status:
        a = step_a(x=x, error_in=error_in)        # the called VI decides
        b = step_b(x=x, error_in=error_in)        # another branch, same error in
    ...
    merged = next((e for e in (a.error_out, b.error_out)
                   if e is not None and e.status), None)
    return MyViResult(result=..., error_out=merged)
```

Turning a VI into plain exceptions is a later, idiomatic step, and is safe
only where the VI just passes its error along; keep the values wherever the
diagram reads, merges or clears an error.

**Value-copy at a wire branch — the aliasing trap.** LabVIEW arrays and
clusters are value semantics: branching a wire to two consumers copies the
value, so one consumer mutating "its" copy never affects the other. Python
is reference semantics — the same object handed to two consumers aliases,
and an in-place mutation in one leaks into the other. This only bites where
your target language does in-place mutation (array-subset replace, in-place
element update, etc.); copy at the branch point whenever a downstream
consumer mutates, and don't blindly copy every branch (read-only branches
can share). **`lvkit generate`'s own oracle has this same gap** — it's
patched at exactly one site (the Formula Node backend copies its array
args), not generally. Don't trust the oracle blindly on a VI with array/
cluster branches feeding an in-place-mutating operation; verify by
executing both and asserting the source isn't mutated.

**Loops.** A shift register (above) is an accumulator carried
across iterations — its initial value comes from the outer wire if present,
else the type default. An auto-indexing loop output tunnel builds one array element per iteration — port to a comprehension /
indexed iteration, not a manual list-append you invented. A loop output tunnel that is not
auto-indexing passes only the final iteration through, not every value. For-loop iteration count is `min(len(array), ..., N)` across
every auto-indexed input plus the `N` terminal if wired; a while loop's stop
terminal has a polarity (stop-if-true vs. continue-if-true) — read it, don't
assume. A For Loop's optional conditional terminal (LabVIEW 2012+) is
tested at the END of each iteration — the stopping iteration still
contributes its output.

**Case default + unwired-tunnel default.** An unwired output tunnel on a
case frame doesn't mean "no value" — LabVIEW emits that terminal's TYPE
default (`0`/`False`/`""`/...) for any frame that doesn't wire it. Port a
default value, not `None`. A case structure's `Default` frame is a real
fallback branch, not a placeholder to drop.

**Coercion → explicit casts.** LabVIEW silently coerces numeric types at a
wire junction (marked with a coercion dot on the receiving terminal in the
diagram). Python has no implicit numeric coercion — where `read_vi`
shows a wire's producer and consumer typed differently (e.g. `I32` into a
`DBL` terminal), insert the explicit cast LabVIEW performed silently.

**Clusters/typedefs → dataclasses.** A LabVIEW cluster (and a strict
typedef control) is a fixed set of named, typed fields — port it to a
dataclass with the same field names and faithful types, not a bare dict
(`class_fact.private_data` from `/lvkit-query` gives you a class's full
field list, inherited fields included).

## Unknowns are data, not errors

A query-driven port never stops on an unknown — an unknown primitive or vi.lib
VI is a gap that only `lvkit generate`, the deterministic oracle, reports. In the facts (`read_vi`/`describe`),
an unresolved primitive shows as `[prim N]` and an unmapped vi.lib VI shows
as its bare filename. Identify it inline the same way `/lvkit-resolve` does
— the primitive's full terminal signature (every terminal, wired or not,
with its type) plus public NI documentation — and either write the correct
code or leave a clearly marked `# TODO: unresolved [prim N]` and move on.

`lvkit unresolved <path>` batch-collects every resolution gap in a VI or
library up front (each unknown primitive's terminal signature, each
unmapped vi.lib VI's caller context) — run it before converting a large
library instead of hitting gaps one at a time. `/lvkit-resolve` is the
*optional* path for persisting a mapping to `.lvkit/` so it's resolved for
every future VI, not a required step in this loop.

## Cleaning up existing generated code

If you're starting from `lvkit generate`'s mechanical output instead of
writing from facts, the same guardrails apply as edits, plus:

**Safe to change (cosmetic):** variable names (`daqmx_create_task_task_out`
→ `task`), garbled-encoding artifacts, unused imports, docstrings, literal
simplification (`500 / 1000` → `0.5`), context managers for resource
lifecycle, list comprehensions for clear loops.

**Never change (behavioral):** operation order, parallel branches, loop
structure, function parameters (front-panel controls — don't change types
or defaults), return values (front-panel indicators — don't drop outputs),
the error flow (which nodes skip on an error, what each error out carries).

## The oracle with gaps

`lvkit generate` writes a `raise NotImplementedError("<reason>")` at each node
it cannot convert and prints a warning for it — so the oracle is there to diff
against even when it isn't complete yet.

## Related

- `/lvkit-query` — cross-VI facts (callers, typedef fields, project-wide search)
- `/lvkit-resolve` — persist a primitive/vi.lib mapping so it never recurs
- `/lvkit-document` — generate a documentation site instead of code
