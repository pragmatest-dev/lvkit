# verify

Use a versioned JSON manifest as a repeatable migration test. Record expected
behavior from a LabVIEW diagram, trace, or independent reference calculation.
The command reruns LVKit and emits a JSON result for each check.

```bash
lvkit verify migration.json --no-auto-vilib
lvkit verify migration.json --no-auto-vilib --run-python
```

Paths are absolute or relative to the manifest. Each artifact has a `path` and
`sha256`. Optional `evidence` lists reviewed screenshots or other artifacts in
that same format. Capture a screenshot's claims as expected rows or cases.
The command checks the screenshot's digest. Diagram interpretation is manual.
List the dependencies and local mappings that must stay fixed under
`evidence`. The loader uses the current search paths and does not infer a lock
file for all loaded dependencies. A self-contained VI makes the smallest fixture.

```json
{
  "version": 1,
  "checks": [
    {
      "name": "Read sites for a panel value",
      "kind": "query",
      "sources": [
        {"path": "Example.vi", "sha256": "<64 hex digits>"}
      ],
      "evidence": [
        {"path": "Diagram.png", "sha256": "<64 hex digits>"}
      ],
      "sql": "SELECT count(*) FROM node WHERE kind = 'local_variable'",
      "rows": [[2]]
    }
  ]
}
```

| Kind | Inputs and expected result |
|---|---|
| `query` | `sources` lists the VIs in the test index. `sql` uses the normal read-only views. `rows` gives the exact result. Use `ORDER BY` when row order matters. Optional `load_mode` defaults to `minimal`. |
| `archive` | `source` names an LLB. `members` maps every member filename to its SHA-256. Missing, extra, or unreadable members fail the check. |
| `python` | `source` names a VI to generate. Each `cases` item has keyword `inputs` and the expected `output`. Optional `writes` lists exact ordered panel writes as `[control, value]` pairs, using the generated enum's value for the control. |

Use JSON objects for named Python results and arrays for lists. Encode a tuple
as `{"$tuple": [1, 2]}` and a nonfinite float as `{"$float": "nan"}`,
`{"$float": "inf"}`, or `{"$float": "-inf"}`.

The index has absolute path columns. For portable checks, select counts,
names, or VI-local identifiers. For example, select
`substr(uid, length(vi_path)+3)` from `node` to compare a local UID.

The usual `--vilib`, `--userlib`, `--instrlib`, and `--search-path` options
control dependency resolution. `--project-root` selects the local LVKit
project store for query projection and generation. `--load-mode` selects generation depth for
Python checks. It defaults to `full`.

Python checks run only with `--run-python`. Use that flag with trusted VIs
appropriate for execution on the current host. The generated module runs in a
separate Python interpreter with normal host permissions. Cases for one VI
run in order in that interpreter and can observe retained state.
`timeout_seconds` limits the whole execution step for that VI, with a default
of 30 seconds. The recording adapter observes panel writes. External device
or library calls require suitable test doubles from the caller's environment.

Exit codes are `0` for all passed, `1` for any failed, `2` for an invalid
manifest, and `3` when Python execution was skipped and all other checks passed.
