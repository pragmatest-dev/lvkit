# What LVKit is

LVKit reads LabVIEW files without LabVIEW. It opens the saved `.vi` file itself, so you can see a block diagram, compare two versions or search a whole project on a computer that has no LabVIEW, such as a reviewer's laptop or a build server.

You use it from the command line, from VS Code, or through an AI agent. All three read files in the same way.

## What it does

| You want to | Go to |
|---|---|
| See a VI's block diagram or front panel | [Understand a VI](../understand-a-vi/index.md) |
| See what changed between two versions | [Review changes](../review-changes/index.md) |
| Find who calls a VI, across a project | [Explore a project](../explore-a-project/index.md) |
| Let an AI agent read your VIs | [Work with AI agents](../work-with-ai-agents/index.md) |
| Get Python from a VI | [Convert to Python](../convert-to-python/index.md) |

It reads VIs (`.vi`, `.vim`, `.vit`), controls (`.ctl`), classes (`.lvclass`), libraries (`.lvlib`) and projects (`.lvproj`).

## What it doesn't do

- **It never changes a VI.** Every command writes its result to the screen or to a separate file.
- **It doesn't run a VI.** It can't tell you what a VI measured or how long it took.
- **It doesn't replace LabVIEW.** You still write, run and build VIs there.
- **Conversion to Python is experimental.** LVKit tells you which nodes it could not convert, and you finish those yourself. See [What you get](../convert-to-python/what-you-get.md).

## When something is missing

A VI often calls subVIs from `user.lib` or a toolkit that isn't on the computer you are using. LVKit shows what it can read, names what it could not find, and says at the end whether the result is complete. See [When something is missing](../fundamentals/when-something-is-missing.md).

## Where it comes from

LVKit is open source under the Apache 2.0 licence. It was built from public documentation and from VI files, without LabVIEW and without any NI source code or internal documents. [PROVENANCE.md](https://github.com/pragmatest-dev/lvkit/blob/main/PROVENANCE.md) has the details.

LVKit is an independent project. It is not affiliated with, authorized by, endorsed by, or sponsored by NI. LabVIEW, NI, and National Instruments are trademarks of National Instruments Corporation, used only to identify the file format LVKit reads.

## Next

[Install it](install.md), then do the [Quickstart](quickstart.md).
