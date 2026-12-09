---
name: lvkit-codegen-freeform
description: Generate idiomatic Python from a LabVIEW VI by feeding the graph as JSON context to the LLM. Bypasses lvkit's deterministic AST builder — output is non-deterministic and may vary between runs. Use for exploration or when the AST output is hard to clean up.
allowed-tools: Bash, Read, Write
---

# lvkit - Free-form Codegen from Graph JSON

Convert a LabVIEW VI to Python by reading its graph as JSON and writing the Python directly. Skips the deterministic AST builder used by `/lvkit-convert`.

**When to prefer this over `/lvkit-convert`:**
- You want cleaner output than the mechanical AST translation
- You're exploring what an LLM can do with the graph as raw context
- The AST output is too convoluted to clean up with `/lvkit-idiomatic`

**When to prefer `/lvkit-convert`:**
- You need reproducible output (this skill is non-deterministic)
- The VI is large and accuracy matters more than ergonomics
- You're producing code that will be tested against the LabVIEW source

## Workflow

Substitute placeholders below with the user's actual paths:
- `<vi-path>` — the .vi file
- `<output-dir>` — where the generated Python should land (use `outputs/`)
- `<search-path>` — additional search path for SubVIs (repeatable)

### Step 1: Describe the VI as JSON

```bash
lvkit describe "<vi-path>" --format json --verbose -o .tmp/vi.json \
    --search-path "<search-path>"
```

This writes the VI's lossless JSON (`"format": 2`). Its JSON Schema is `docs/reference/schemas/vi.schema.json`.

### Step 2: Read the JSON

Read `.tmp/vi.json`. Its top-level keys:

```
{
  "format": 2,
  "vi": "<project-relative path>",
  "inputs":  [{name, type, caption, ...}],   // the VI's controls on its connector pane
  "outputs": [{name, type, source, ...}],    // its indicators; `source` is the wire that drives each
  "connector_pane": {pattern, terminals: [...]},
  "body": [ ... ],                            // the block diagram, in order
  "dependencies": [ ... ]                     // verbose: every VI it calls, with its connector pane
}
```

**Important conventions:**
- **Types are objects.** Every `type` is `{"kind": <LabVIEW type word>, ...}`: `{"kind": "I32"}`, `{"kind": "Array", "element": T, "dimensions": n}`, `{"kind": "Cluster", "fields": [{"name", "type"}]}`, `{"kind": "Enum", "representation": "U16", "items": [{"name", "value"}]}`. A named type also has `typedef: {name, path}`.
- **Values are JSON values of their type.** A numeric constant is a number, a Boolean `true`/`false`, a string a string, an Enum its item name, a cluster an object keyed by field name, an array a nested list.
- **A wire is a reference to where its value comes from:** `{"node": "<uid>", "terminal": "<name>", "index": n}`, `{"structure": "<uid>", "kind": "<border word>", "ordinal": n}` for a structure's terminal, or `{"control": "<label>"}`. A constant carries its `value` and `type` in place.
- **Body items carry a `kind`.** A node's `kind` is its kind (`function`, `subvi`, `property-node`, `invoke-node`, ...); a structure's is its structure kind (`case`, `while`, `for`, `sequence`, ...) with `frames`, each frame holding its own `body`. Other items: `feedback-node`, `constant`, `indicator-write`, `control-read`.
- **Unset values are `null`; an unset setting is an absent key.**

Edges are the references: every node input has a `net` naming its source, or `null` when unwired (with a `default` that records what the callee holds for it).

### Step 3: Translate to Python

Apply LabVIEW semantics:

**Dataflow execution.** Nodes execute when all input wires have a value. The graph is a DAG within a frame. Walk it topologically. Free-form generation: collapse intermediates into expressions where it improves readability, but preserve the topological order between observable side effects.

**Signature.**
- `signature.inputs` → function parameters (use the input's `name` for the parameter name and its `type` for the type hint)
- `signature.outputs` → return values. Multiple outputs return a tuple.

**Constants.** Inline directly. Use the constant's `value` literally; use its `type` to choose representation (e.g., enum value → enum name).

**Functions.** A body item of kind `function` is a LabVIEW primitive: its `name` and `primitive_id` say which. Its `settings` and `options` carry the mode it was set to (Compound Arithmetic's `mode`, a function's options keyed by NI's word).
- Arithmetic → operators (`Divide` → `/`, `Add` → `+`, ...)
- `Index Array` → subscript
- String primitives → `str` methods or f-strings
- `Bundle` / `Unbundle By Name` → cluster field access by the field names in the input's `type`
- `Property Node` / `Invoke Node` → `obj.prop` / `obj.method(...)` using `properties` / `method_name`

**SubVI calls.** Emit a function call by `qualified_name` (or `name` if there is none). Each input's `name` is the parameter; each output is a return value. Two layers of info to draw on, in this order:
1. **The `dependencies` entry for the SubVI** (verbose): its `interface` is the callee's connector pane, with each terminal's name, direction and `type`.
2. **Else fall back to terminal types and names.** The node's inputs and outputs carry types from the caller's wiring even when the callee is unknown.

**Polymorphic VIs.** A call to a polymorphic VI names its chosen variant in the `dependencies` entry's `pattern` and `type_specializations`. Translate as the variant's function.

**Class fields and inheritance.** Class nodes in `deps` carry both `fields` (own only) and `fields_with_inheritance` (full chain). Use the latter when generating attribute access on instances.

**Generation order.** The top-level `generation_order` field gives a topological order over all loaded entities (typedefs first, then VIs callee-before-caller). When translating multiple VIs to a Python package, follow this order so the file you're writing only references things that already exist.

**Structures.**
- `caseSelect` → `if/elif/else`. Selector wire feeds the condition. Each `CaseFrame` holds nodes that run in that case.
- `whileLoop` → `while True: ... if stop: break` (or refactor to a cleaner Python loop if the stop condition is obvious)
- `forLoop` → `for i in range(N):`
- `flatSequence` / `stackedSequence` → sequential statements, one block per frame
- `inPlaceElement` → unwrap. Python objects are mutable references; IPES is a no-op structurally.

**Error clusters & parallel branches.** If `has_parallel_branches: true` AND error terminals are present, use the **held-error model** (see `CLAUDE.md` for the canonical pattern): each branch is wrapped in `try/except LabVIEWError`, errors are stored in `_held_error`, and the first error is re-raised at the merge point. If no parallel branches or no error clusters, just let exceptions propagate normally.

**Naming.** Use a terminal's `name` and a constant's `label` when they're meaningful. Convert "Some Control Name" → `some_control_name`. Strip LV cruft (`__ogtk`, `.vi`, etc.).

### Step 4: Write Python

Write the result to `<output-dir>/<vi_module_name>.py`. The module name should be a snake_case version of `vi_root` without the `.vi` suffix.

Example skeleton:

```python
def my_vi(input_a: float, input_b: int) -> tuple[float, str]:
    """<one-line description inferred from the VI's purpose>."""
    # ... generated body ...
    return result, status
```

### Step 5: Verify (signature only)

We don't have a LabVIEW runtime, so only check that the module imports and the function signature matches expectations:

```bash
python -c "
import sys
sys.path.insert(0, '<output-dir>')
import <module_name>
import inspect
print(inspect.signature(<module_name>.<fn>))
"
```

## Notes

- This is **non-deterministic**. Two runs may produce different Python. If you want reproducibility, use `/lvkit-convert`.
- The JSON is `"format": 2`. If `format` is different, the schema may have changed — re-read this skill.
- Describe each SubVI you want translated the same way (`lvkit describe` on its path) and translate it in its own module.

## Related Skills

- `/lvkit-convert` — Deterministic AST-based generation (preferred for accuracy)
- `/lvkit-describe` — Quick read-only summary of a VI's graph
- `/lvkit-idiomatic` — Rewrite mechanical AST output to idiomatic Python
