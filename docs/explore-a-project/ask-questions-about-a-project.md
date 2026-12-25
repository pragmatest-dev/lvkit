# Ask questions about a project

LVKit can read every VI in a project into an index, a small database, and answer questions with SQL. Use it for questions that would mean opening VI after VI. For one VI, [describe it](../understand-a-vi/describe-a-vi.md).

## Build the index

```bash
lvkit index .
```

```text
{"vis": 491, "loaded_alone": 0, "controls": 39, "ms": 52618, "status": "Complete", "problems": [], "notes": […]}
Complete
22 file(s) loaded from the VI search path, not from the path their caller records (--format json lists them)
101 control(s) record no label and are named control_<uid> (--format json lists them)
20 VI(s) and a class or library disagree on whether the VI is its member (--format json lists them)
```

This project took under a minute. Later queries read only the files that changed. The index is kept in LVKit's [cache](../reference/cache.md), not in your project.

## See what you can ask

```bash
lvkit query . --schema
```

It lists the tables (called views) and every column. `vi`, `node`, `terminal` and `constant` answer most questions.

## Which VIs do the most depend on?

```bash
lvkit query . "SELECT qualified_name, callers_count, impact_score FROM vi ORDER BY impact_score DESC LIMIT 5"
```

```text
qualified_name                                                       callers_count  impact_score
-------------------------------------------------------------------  -------------  ------------
Clear All Errors__jki_lib_error_handling -- VI Tester.vi             13             79
Filter Error Codes (Array)__jki_lib_error_handling -- VI Tester.vi   2              70
…
```

`callers_count` is direct callers. `impact_score` also counts their callers, and so on up.

## Are error outputs named consistently?

```bash
lvkit query . "SELECT name, COUNT(*) AS n FROM terminal WHERE type_descriptor='Error' AND direction='output' GROUP BY name ORDER BY n DESC LIMIT 4"
```

```text
name         n
-----------  ---
error out    400
control_101  3
…
```

## Which VIs take a given class as input?

```bash
lvkit query . "SELECT DISTINCT v.qualified_name FROM terminal t JOIN vi v ON v.path=t.vi_path WHERE t.type_descriptor='TestResult.lvclass' AND t.direction='input' ORDER BY 1 LIMIT 3"
```

```text
qualified_name
-----------------------------
TestCase.lvclass:run.vi
TestResult.lvclass:CleanUp.vi
…
```

## How is reentrancy set?

```bash
lvkit query . "SELECT reentrancy, COUNT(*) AS n FROM vi GROUP BY reentrancy"
```

```text
reentrancy          n
------------------  ---
non_reentrant       404
preallocated_clone  84
shared_clone        3
```

## Empty answers and mistakes

A query with no matches says so:

```text
qualified_name
--------------
note: the query returned no rows
```

A wrong column name exits with code 2:

```text
query error: no such column: nme
```

Queries can only read. Anything but `SELECT` or `WITH` is refused.

## Good to know

- **Select `qualified_name`, not `path`.** `path` is the full path on your computer.
- **`--format json`** gives the rows to a script.

## Next

- [What breaks if I change this?](what-breaks-if-i-change-this.md)
- [query](../reference/query.md)
