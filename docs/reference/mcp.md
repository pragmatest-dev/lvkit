# mcp

Start the lvkit MCP (Model Context Protocol) server over stdio, so an AI agent
can **index a VI repo once and then interrogate it like code** — project-wide
questions answered from a persisted graph, plus deep single-VI inspection on
demand.

## Synopsis

```bash
lvkit mcp
lvkit mcp --selftest   # initialize + list tools, exit non-zero on failure
```

`mcp` takes no arguments beyond `-h` / `--selftest`. It runs the same server as
the `lvkit-mcp` console script installed with the `lvkit` package.

## Setup

The server is **stdio** — your agent's runtime launches it and speaks to it; you
don't run `lvkit mcp` by hand. With [uv](https://docs.astral.sh/uv/) installed,
no separate lvkit install is needed:

```json
{ "mcpServers": { "lvkit": { "command": "uvx", "args": ["--from", "lvkit", "lvkit-mcp"] } } }
```

Or, for Claude Code, `claude mcp add lvkit -- uvx --from lvkit lvkit-mcp`.

Also available one-click, with no config file to write: the Claude Desktop
`.mcpb`, the Claude Code plugin, and the zero-config [VS Code extension](vscode-extension.md).
For every install path — the one-click bundles, and hand-written config for
Claude Code, VS Code, Codex, Copilot CLI, and Cursor — see
**[Installing the MCP server](install.md)**.

## Tools

The server exposes exactly 9 tools. Seven only read: `list_projects`, `index`
(which writes the project's index), `query`, `query_schema`, `read_vi`,
`read_ctl` and `unresolved`. `render` and `diff` each write one self-contained
HTML file and return its path. The other artifacts (a Python package, an HTML
docs site, a pyvis dependency graph) are CLI-only: [generate](generate.md),
[docs](docs.md), [visualize](visualize.md). An agent converts a VI by
understanding it with `read_vi`/`query` and writing idiomatic Python itself;
`lvkit generate`'s deterministic AST pipeline is a reference to verify against,
not something the agent calls through MCP.

### Project index — whole-repo questions in one call

`index` builds a persisted, **path-keyed** facts index for the enclosing project
(so same-named VIs like `setUp.vi` ×17 never collide); the rest read it in sub-ms.
All take a `project` path (any file/dir inside the repo). `index` and `query` also
take `vilib`, `userlib` and `instrlib` (the folders a recorded `<vilib>`/`<userlib>`/
`<instrlib>` dependency path starts from); a call with other folders rebuilds only the VIs
that call into a library folder, are found on the VI Search Path, or have a dependency that
is not found. Every tool that takes `vilib` finds an installed LabVIEW's folders when it is
not given, like the command line; `no_auto_vilib` turns that off.

| Tool | Description |
|------|-------------|
| `list_projects` | The project roots the server can answer for: `client_roots` (what the client provided) and `configured_roots` (set at install). Pass one as a tool's `project`; when exactly one root is active it is used automatically. |
| `index` | Build/refresh the index for a repo (VIs and `.ctl` controls). A full build returns the VI count, `controls`, `loaded_alone` (VIs loaded on their own because the whole-project load did not produce them), and ms; `refresh=true` returns `rebuilt`, `deleted`, `total`, `controls` and ms. |
| `query` | Run one read-only SQL `SELECT`/`WITH` over the index and get back just the answer (a `GROUP BY` histogram, not a row dump). Queries the curated views `vi`, `terminal`, `constant`, `node`, `type_use`, `type`, `type_field`, `type_item`, `vi_used_type`, `typedef`, `typedef_field`, `typedef_ref`, `typedef_use`, `typedef_type`, `class_fact`, `lvproj`. |
| `query_schema` | List the views and their columns, so a query uses real column names. |

Reads of terminals, constants, symbols, and type-uses go through `query` (e.g.
`SELECT * FROM terminal WHERE …`). `node` is one row per block-diagram node (a
primitive, SubVI call, structure, constant, …) — it's grep for VI code
(`kind`, `prim_id`, `qualified_name`, structural `parent_uid`/`frame`), not
wiring; find a pattern there, then `read_vi` the matching VI for its actual
dataflow.

**Call graph and change impact are `query` over `node`, not a separate tool.**
Direct callers of a VI: `SELECT DISTINCT vi_path FROM node WHERE
callee_path='<abs path>'`. Direct callees: `SELECT callee_path FROM node WHERE
vi_path='<X>' AND kind='vi'`. Transitive blast radius: a `WITH RECURSIVE` over
`callee_path`. `vi.callers_count` and `vi.impact_score` are precomputed columns
for the counts, so most impact questions don't need the CTE at all. The CLI's
[`callers`/`callees`/`blast-radius`](callers.md) commands answer the same
questions as one-shot commands instead of SQL — there's no MCP tool twin for
them; run the SQL above from the agent, or shell out to the CLI command.

The same SQL is available on the CLI as [`lvkit query`](query.md).

### Deep single-VI — load one VI live, on demand

Each takes the path of a real `.vi` — or, for `read_ctl` and `render`, a `.ctl`
control — and loads it live (XML already cached) — no `load`/`clear` session state.
A path may be written as lvkit prints it (`<userlib>/…`, `<vilib>/…`, or a VI inside an
`.llb`); it is found in the tool's `vilib`, `userlib` and `instrlib` folders.

| Tool | Description |
|------|-------------|
| `read_vi` | The VI's netlist: `{vi, inputs, outputs, components, body}`, faithful type labels, a `kind`-tagged instance/scope body. `format="lvnet"` returns `{"lvnet": "<text>"}` instead ([below](#read_vi-and-read_ctl-formats)). |
| `read_ctl` | A `.ctl` typedef / custom control as `{format, path, typedef, type, uses, owned_by, status, default}` — the control's own type (enum items and cluster fields in place) and its saved default as a JSON value of that type (nested clusters, arrays and saved values included). `format="lvnet"` returns `{"lvnet": "<text>"}` instead. `render` on the same path draws its front panel. |
| `render` | Writes one VI's block diagram, its front panel, or both (a `.ctl`: its front panel) to an interactive HTML viewer. `view` is `"block-diagram"`, `"front-panel"`, `"combined"` (default for a VI) or `"both"` (two files). Returns `{render_path, bytes, vi_name, vi_path, status, problems}`; `both` adds `render_paths`. See [render](render.md). |
| `diff` | Writes a visual HTML diff of `before_vi` and `after_vi`. Returns `{diff_path, bytes, before, after, status, problems}`. See [diff](diff.md). |

#### `read_vi` and `read_ctl` formats

| Argument | Values | Effect |
|----------|--------|--------|
| `format` | `"json"` (default), `"lvnet"` | `"json"` returns the structured dict. `"lvnet"` returns `{"lvnet": "<text>"}`, the text `lvkit describe --format lvnet` prints; for `read_ctl` it is the control's `control-file` document. Any other value is an error. |
| `verbose` | `false` (default), `true` | With `"lvnet"` (`read_vi`): each direct subVI's connector-pane terminals under `uses:`, every stored setting, and every named type the VI reaches in `types:`. With `"json"`: `read_vi` makes the JSON lossless: it adds `language`, `dependencies` and each connector-pane terminal's `wiring_rule`, `class` and uids; `read_ctl` has no extra keys. Same meaning as `-v` on [`lvkit describe`](describe.md). |

Both tools also take `vilib`, `userlib`, `instrlib`, `search_path`, `no_auto_vilib`
(see [SubVI & vi.lib resolution](subvi-resolution.md)) and `timeout` (seconds; default
120, or the environment variable `LVKIT_MCP_TIMEOUT_S`; `0` is no limit).

The server also serves the resource **`lvkit://lvnet-guide`** (`text/markdown`): the
[lvnet](lvnet.md) reading guide, the same page. The server's instructions tell an agent to
read it before interpreting lvnet text.

### Resolution gaps — triage before converting

| Tool | Description |
|------|-------------|
| `unresolved` | Every gap under a target (a VI, library, class, or directory): the same list `lvkit generate` warns about, collected in one pass. Returns `{items, status, problems}`; `items` is a list of `{kind, identifier, name, count, vi_names}` (`kind` is `unknown_primitive` / `placeholder_primitive` / `unsupported_node` / `unmapped_vilib` / `terminal_mapping` / `unknown_default` / `missing_vi` / `unsupported_vi`). See [SubVI & vi.lib resolution](subvi-resolution.md). |

## Example — the project-understanding demo

Against JKI VI Tester (487 VIs):

1. `index(project="…/source")` → `{vis: 491, loaded_alone: 0, ms: …}`.
2. `query(project, sql="SELECT name, COUNT(*) AS n FROM terminal WHERE
   type_descriptor='Error' AND direction='output' GROUP BY name ORDER BY n DESC")` →
   *"what does this project call its error indicators?"* as a small histogram, in
   one call. (`query` builds/refreshes the index on first use, so step 1 is
   optional.)
3. `query(project, sql="SELECT DISTINCT vi_path FROM node WHERE
   callee_path='…/fail.vi'")` → *"does this VI have callers?"*
4. `query(project, sql="SELECT name, impact_score FROM vi WHERE
   path='…/fail.vi'")` → *"what breaks if I change it?"* — the precomputed
   transitive-dependent count, no CTE needed.

## Notes

- The index is **project-scoped** (keyed by project root) — an agent can work
  across several repos in one session without a shared global graph to clear.
- The index is stored under `~/.lvkit/cache/index/projects/<slug>/index.db`
  (SQLite/WAL), rebuilt cheaply from the content-hash-keyed extraction cache.
- Before each call that knows a path, the server re-resolves the project's
  `.lvkit/` store (see [setup](setup.md)), so saved primitive/vi.lib mappings apply.
- The server runs on **both** `mcp` 1.x and 2.0. mcp 2.0 renamed the decorator
  server `FastMCP` → `MCPServer` (moving it from `mcp.server.fastmcp` to
  `mcp.server.mcpserver`) with an otherwise identical API; the server imports
  whichever the installed SDK ships. `--selftest` and CI guard against a silent
  API break on either major.

## See also

- [describe](describe.md) — the equivalent one-shot CLI query for a single VI.
- [generate](generate.md) — the equivalent one-shot CLI conversion.
- [setup](setup.md) — install AI-agent skills that pair with this server.
- [vscode-extension](vscode-extension.md) — the VS Code extension that auto-registers this server with no config file.


## Problems in every result

Every tool returns its result plus `status` (`Complete`, `Partial` or `Stopped`)
and `problems`, the full list of VIs that could not be read or were left out, the
same list the command line prints (see [problems](problems.md)). A call fails
only for a bad argument; if the one VI a tool is about cannot be read, the answer
is `status: "Stopped"` and the problem that says why.
