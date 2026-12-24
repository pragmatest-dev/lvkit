# Make documentation

`lvkit docs` writes a website of linked pages for a VI, class, library or folder. Use it to hand a code base to someone without LabVIEW, or to publish it from a build. For one VI's picture, [render](view-a-block-diagram.md) is enough.

## Generate it

```bash
lvkit docs source/Classes/TestCase/TestCase.lvclass docs-site
```

```text
…
Generated documentation for TestCase (class)
Output directory: …/docs-site
Total VIs documented: 86
Type definitions documented: 19
Index page: docs-site/index.html
Complete
7 control(s) record no label and are named control_<uid> (--format json lists them)
```

The lines before the summary, marked `[TIMING]`, report progress.

Open `docs-site/index.html` in a browser. The files are plain HTML, so you can also copy the folder to a file share or web server.

The class has 31 methods, but 86 VIs are documented: the subVIs they call, and what those call, get pages too. To document only the files you named, add `--load-mode none`. Calls to other VIs are then listed without links.

## What is on a VI's page

| Section | Shows |
|---|---|
| Summary | How many inputs and outputs |
| Inputs, Outputs | Names, types and defaults |
| Front Panel | The panel, drawn |
| Block Diagram | The diagram, drawn |
| Dependencies (Calls) | SubVIs it calls, linked |
| Type Definitions | The type definitions it uses |
| Used By | VIs in this set that call it |

The site also has a page for each class and type definition.

## Files that can't be read

A damaged file is skipped, reported, and counted in the summary. The rest of the site is written and the exit code is 3:

```text
warning: junk.vi: extract: pylabview could not read the file: Could not read RSRC 0 Header.
…
Total VIs documented: 1
…
Partial: 1 problem(s)
  warning: junk.vi: extract: pylabview could not read the file: Could not read RSRC 0 Header.
```

In a build script, treat 3 as "site written, check the list". If nothing could be loaded, the exit code is 1. See [When something is missing](../fundamentals/when-something-is-missing.md).

## Good to know

- **SubVIs from `vi.lib` or `user.lib` get pages only if LVKit finds them.** Name the folders with `--vilib` and `--userlib`.
- **`Used By` covers only what you documented.** Point `docs` at the whole project for a complete list, or [ask the index](../explore-a-project/what-breaks-if-i-change-this.md).

## Next

- [Explore a class or library](explore-a-class-or-library.md)
- All options: [docs](../reference/docs.md)
