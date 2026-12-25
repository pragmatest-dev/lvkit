# How LVKit reads a VI

LVKit opens the saved file and works from what is stored in it. LabVIEW is not involved, and the VI is never run. This explains why some answers are possible and others are not.

```bash
lvkit describe source/Utilities/"Get LVClass Name from Data String.vi"
```

```text
# Utilities/Get LVClass Name from Data String.vi

  get_lvclass_name_from_data_string(LVClass Data String: String, error in: Error) -> LVClass Name: String, error out: Error

## Properties
  lock_state: unlocked
  lv_version: 13.0.0
…
```

## What it reads

- Files: `.vi`, `.vim`, `.vit`, `.ctl`, `.lvclass`, `.lvlib`, `.llb`, and folders or projects holding them.
- From a VI: the block diagram, front panel, connector pane, VI properties and the paths of the files it uses.

## What it cannot tell you

- **Anything that happens at run time**: values on wires, timing, which VI a computed path opens.
- **What is inside a file you do not have.** A missing subVI is a name. See [Where LVKit looks for subVIs](where-lvkit-looks-for-subvis.md).
- **Changes you have not saved.** LVKit sees the file on disk.

## Your files are not changed

LVKit opens a VI for reading only. It never saves or upgrades it. It unpacks a copy into its [cache](../reference/cache.md) and writes results where you ask.

## When a file cannot be read

```text
warning: bad.vi: describe: pylabview could not read the file: Could not read RSRC 0 Header.
Stopped: 1 problem(s)
  warning: bad.vi: describe: pylabview could not read the file: Could not read RSRC 0 Header.
```

That file was not a VI at all. When many VIs are processed, the others continue; see [When something is missing](when-something-is-missing.md).

## Good to know

- **The block diagram must be in the file.** A VI saved without one has nothing to read, and LVKit reports `no block diagram could be read`. Use the original source.
- **A part LVKit does not know is reported, not invented.** It can draw as a plain box, or be a [gap](../convert-to-python/finish-the-gaps.md) in a conversion.
- **LVKit is an independent project**, not affiliated with NI. What it knows about the file format and about functions can be incomplete. When a result looks wrong, check it against the VI and [report it](https://github.com/pragmatest-dev/lvkit/issues).

## Next

[Where LVKit looks for subVIs](where-lvkit-looks-for-subvis.md) · [Describe a VI](../understand-a-vi/describe-a-vi.md)
