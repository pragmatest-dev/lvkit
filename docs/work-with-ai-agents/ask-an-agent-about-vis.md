# Ask an agent about your VIs

Once [your assistant is connected](connect-your-agent.md), ask in plain words. It picks a tool. Knowing which tool fits tells you whether the answer rests on your VIs or on a guess.

| Ask | Tool | Check it yourself with |
|---|---|---|
| "What does `run.vi` do?" | `read_vi` | `lvkit describe`, `lvkit render` |
| "What is in this type definition?" | `read_ctl` | `lvkit describe` on the `.ctl` |
| "Which classes inherit from TestCase?" | `query` (`query_schema` lists the columns) | `lvkit query` |
| "What breaks if I change `fail.vi`?" | `query` | `lvkit blast-radius` |
| "What changed between these two files?" | `diff` | `lvkit diff` |
| "Show me the block diagram." | `render` | `lvkit render` |
| "What stops this converting to Python?" | `unresolved` | `lvkit unresolved` |

The other two tools are `index`, which builds or refreshes the project index, and `list_projects`.

## What an answer rests on

The samples below come from the command that reads the same data as the tool, run on [JKI VI Tester](https://github.com/JKISoftware/JKI-VI-Tester). No assistant was run for this page, so judge your own assistant's wording against them.

"Who calls `fail.vi`?"

```bash
lvkit callers Classes/TestCase/fail.vi source
```

```text
Classes/TestCase/failIf.vi
Classes/TestCase/failIfEqual.vi
Classes/TestCase/failUnless.vi
…
```

"Which classes inherit from another one?"

```bash
lvkit query source "SELECT DISTINCT owning_class, parent FROM class_fact WHERE parent != '' ORDER BY parent, owning_class LIMIT 3"
```

```text
owning_class                                                             parent
-----------------------------------------------------------------------  ----------------
DoNotWaitOnTestComplete.lvclass                                          TestCase.lvclass
GenericClass.lvclass                                                     TestCase.lvclass
LocationOutsideClassRoot.lvclass                                         TestCase.lvclass
…
```

## Check an answer

1. Ask which tool it called and on which file. An answer with no tool call did not come from your VI.
2. Ask it to name the subVI, terminal or case frame it relies on, then find that in `lvkit describe` or the [rendered diagram](../understand-a-vi/view-a-block-diagram.md).
3. Look at `status` in the tool result. `Partial` means some VIs could not be read; `problems` lists them.
4. The description of what a VI is **for** is the assistant's reading of the diagram. LVKit supplies the structure, not the purpose.

## Good to know

- **A missing subVI does not make the answer Partial when LVKit only needs its name.** It shows by name, without terminals. See [When something is missing](../fundamentals/when-something-is-missing.md).
- **`render` and `diff` write an HTML file and return its path.** Open it yourself; it is the quickest check there is.

## Next

[Agent skills](agent-skills.md) · [Ask questions about a project](../explore-a-project/ask-questions-about-a-project.md)
