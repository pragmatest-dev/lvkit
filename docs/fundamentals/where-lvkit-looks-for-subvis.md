# Where LVKit looks for subVIs

A VI records where each file it uses was saved. LVKit looks there. Files inside your project need nothing from you; files in LabVIEW's library folders need you to say where those folders are.

## Without the folder

```bash
lvkit describe source/Classes/TestCase/shortDescription.vi
```

```text
…
## Dependencies
  Multi-line String to Array__ogtk.vi
  Trim Whitespace (String)__ogtk.vi: (Remove (leading and trailing): enum{leading, trailing, both}, String in: String) -> (String out: String) -- Remove leading/trailing whitespace
…
```

The first dependency is only a name: LVKit does not have the file.

## With it

```bash
lvkit describe source/Classes/TestCase/shortDescription.vi --userlib path/to/user.lib
```

```text
…
## Dependencies
  Multi-line String to Array__ogtk.vi: (string: String) -> (lines: [String])
  Trim Whitespace (String)__ogtk.vi: (String in: String, Remove (leading and trailing): enum{leading, trailing, both}) -> (String out: String) -- Remove leading/trailing whitespace
…
```

Now it has terminals and types.

## Which flag

| The missing path starts with | Give |
|---|---|
| `<vilib>` | `--vilib` (LabVIEW's `vi.lib`) |
| `<userlib>` | `--userlib` (`user.lib`: OpenG and other toolkits) |
| `<instrlib>` | `--instrlib` (`instr.lib`: instrument drivers) |
| none of these | Put the file where the caller expects it, or add a `--search-path` |

Each flag can be given more than once. On a computer with LabVIEW, LVKit looks for its folders itself; `lvkit detect` shows what it finds. A copy of the folders from another machine works too.

In VS Code, set `lvkit.vilib`, `lvkit.userlib` and `lvkit.instrlib`. An MCP tool call takes `vilib`, `userlib` and `instrlib`.

## Good to know

- **A file that has moved can still be found.** LVKit searches the project and the given folders for the end of the recorded path. The summary says how many files were found that way; `--format json` lists them.
- **Two equally good matches are not guessed between.** They are reported as ambiguous.
- **A same-named VI from another class or library is not used.**
- **In CI, add `--no-auto-vilib`** so a LabVIEW install on one machine cannot change the result.

## Next

[SubVI and vi.lib resolution](../reference/subvi-resolution.md) · [When something is missing](when-something-is-missing.md)
