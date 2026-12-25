# Agent skills

A skill is a written instruction file that tells an AI coding assistant how to do one job with `lvkit`. `lvkit setup` puts them in your project for Claude Code, GitHub Copilot or Codex. Skip them if your assistant only needs to look things up: the [MCP server](connect-your-agent.md) does that alone.

Run it in your project folder:

```bash
lvkit setup . claude
```

```text
Initialized .lvkit/ store at …/.lvkit
Installed 7 Claude Code skill(s):
  …/.claude/skills/lvkit/SKILL.md
  …/.claude/skills/lvkit-describe/SKILL.md
  …/.claude/skills/lvkit-query/SKILL.md
  …/.claude/skills/lvkit-convert/SKILL.md
  …/.claude/skills/lvkit-document/SKILL.md
  …/.claude/skills/lvkit-review/SKILL.md
  …/.claude/skills/lvkit-resolve/SKILL.md
```

Use `copilot`, `codex` or `all` in place of `claude`. Leave it out and LVKit decides from the files in your project.

| Skill | Use it when you say |
|---|---|
| `lvkit` | something about a VI and it is not clear which skill fits |
| `lvkit-describe` | "what does this VI do?" |
| `lvkit-query` | "what calls this?", "which classes inherit from X?" |
| `lvkit-review` | "review this VI change" |
| `lvkit-document` | "document this library" |
| `lvkit-convert` | "port this VI to Python" (the assistant writes the port and checks it against `lvkit generate`) |
| `lvkit-resolve` | "make this unknown primitive work from now on" |

## Skills or MCP server?

| | Skills | MCP server |
|---|---|---|
| What it is | Instructions the assistant reads | Tools the assistant calls |
| Gives | A way of working through a job | Data from your VIs |
| Needs | `lvkit` installed, and an assistant that runs commands | A client that speaks MCP |

They work together: the skills use the MCP tools when those are connected, and commands such as `lvkit docs` exist only on the command line. The [Claude Code plugin](../get-started/install.md#claude-code-plugin) brings both.

## Good to know

- **`setup` also creates `.lvkit/`**, the folder where your project's own mappings for unknown primitives and `vi.lib` VIs go. Use `--no-skills` for the folder alone. See [Finish the gaps](../convert-to-python/finish-the-gaps.md).
- **A second run changes nothing** and prints `Claude Code skills already up to date.` If you edited a skill, `setup` stops and lists it; `--force` overwrites it.
- **Run `setup --force` again after upgrading LVKit** if you want the newer skill text.
- **`lvkit-resolve` lets the assistant search the web** to identify a primitive.

## Next

[setup reference](../reference/setup.md) · [Convert a VI](../convert-to-python/convert-a-vi.md)
