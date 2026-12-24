# When something goes wrong

Find what you see, then the fix.

| You see | Cause | Fix |
|---|---|---|
| Your shell says `lvkit` is not found | It is not installed, or its folder is not on `PATH` | [Install it](../get-started/install.md). `python -m lvkit` works where the package is installed |
| VS Code: `lvkit executable not found.` | `lvkit.path` points at nothing, or there is no bundled copy and none on `PATH` | Clear `lvkit.path`, or set it to your `lvkit` |
| `Error: Path not found: …` | The path is wrong | Check it; put quotes around names with spaces |
| `Error: expected a VI file …` | The input is not a file LVKit reads | Give a `.vi`, `.ctl`, class, library or folder |
| `pylabview could not read the file` | The file is damaged, or is not a VI | Get a good copy. If LabVIEW opens it, [report it](https://github.com/pragmatest-dev/lvkit/issues) |
| `no block diagram could be read` | The VI was saved without its diagram, or it could not be unpacked | Use the source VI |
| A subVI is a plain box, or only a name | LVKit does not have that file | [Give the library folder](where-lvkit-looks-for-subvis.md) |
| `was not found at the path its caller records` | The same, during `generate` | `--userlib`, `--vilib` or `--instrlib` |
| Exit code `3` | Some of it could not be done | Read the list of warnings. See [When something is missing](when-something-is-missing.md) |
| `was not found in the index` | The VI name does not match one in that project | Give the path from the project folder, such as `Classes/TestCase/fail.vi` |
| `pyvis is not installed` | `visualize` needs it | `pip install pyvis` |
| Your assistant lists no LVKit tools | The server did not start, or the client was not restarted | Run `lvkit mcp --selftest` |
| `MCP selftest FAILED: …` | The server cannot start in this install | Upgrade or reinstall LVKit; report the message |

## A result looks out of date

LVKit notices a changed file by its contents, so saving a VI is enough. Check these:

- `--no-refresh` answers from the stored index as it is. Leave it off.
- The VI must be saved. LVKit reads the disk.
- VS Code, a terminal and an assistant may run different LVKit versions. Compare `lvkit --version`.
- `git diff` set up with `--git-textconv` caches its text in git. After upgrading LVKit, run `git update-ref -d refs/notes/textconv/lvkit` to have it made again.

## The first run is slow, or gets killed

The first run on a project unpacks every VI it touches. Later runs reuse that work. Behaviour-monitoring antivirus on managed Windows machines may end a program that writes files that fast. Set `LVKIT_CACHE_DIR` to one folder and ask IT to exclude it. See [The lvkit cache](../reference/cache.md).

## Still stuck

Open an [issue](https://github.com/pragmatest-dev/lvkit/issues) with the command, the whole warning and `lvkit --version`. Do not attach a confidential VI.

## Next

[When something is missing](when-something-is-missing.md) · [Problems and exit codes](../reference/problems.md)
