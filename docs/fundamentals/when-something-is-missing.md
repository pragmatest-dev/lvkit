# When something is missing

One unreadable or missing file does not stop LVKit. It does the rest, says what it could not do, and sets the exit code. Check that before you trust a result, above all in a script.

```bash
lvkit generate "source/Utilities/Create Test GUID.vi" -o out --fail-fast
```

```text
…
warning: Utilities/Create Test GUID.vi: generate: Random Number - Within Range__ogtk.vi: The VI 'Random Number - Within Range__ogtk.vi' (<userlib>/_OpenG.lib/numeric/numeric.llb/Random Number - Within Range__ogtk.vi) was not found at the path its caller records; … [missing_vi]
…
Stopped at the first problem (--fail-fast): the output is incomplete.
…
```

A warning names the VI, the stage and the reason.

## The summary

| It says | Exit | You have |
|---|---|---|
| `Complete` | `0` | Everything asked for |
| `Partial` | `3` | Results with holes; the list says where |
| `Stopped` | `1` | An incomplete result, or none |

A usage error (a bad flag, a path that does not exist) exits `2`. An LVKit fault in one VI is reported as such, the run goes on, and it exits `1`; please [report it](https://github.com/pragmatest-dev/lvkit/issues).

## What a hole looks like

| In | A missing or unreadable part shows as |
|---|---|
| A rendered diagram | A plain box where a subVI's details are unknown |
| `describe` | The subVI's name without terminals |
| Generated Python | `raise NotImplementedError(...)` |
| MCP tool results | `status` and `problems` |

## Stop early

Add `--fail-fast` to a command that processes many VIs to end at the first problem. It exits `1`, because the result is incomplete.

## Good to know

- **A subVI that LVKit did not need to open is not reported.** `describe` of one VI can say `Complete` while a dependency is only a name. `generate` needs the file, so it reports it. See the [before and after](where-lvkit-looks-for-subvis.md).
- **A note is not a problem.** "Loaded from the VI search path" or "records no label" leaves the run `Complete`.
- **An empty answer says why.** Asking about a VI that is not in the index is an error: `callers: '…' was not found in the index`.

## Next

[Problems and exit codes](../reference/problems.md) · [When something goes wrong](when-something-goes-wrong.md)
