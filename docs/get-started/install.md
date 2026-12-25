# Install LVKit

LVKit reads your VI files on your own computer. LabVIEW does not have to be installed. Pick one way in, by how you want to work.

| You want to | Install | Needs |
|---|---|---|
| Click a `.vi` and see its block diagram, or diff it | [VS Code extension](#vs-code-extension) | VS Code. No Python |
| Run `lvkit` in a terminal, a script or CI | [Command line](#command-line) | Python 3.11 or newer |
| Let Claude Code read VIs | [Claude Code plugin](#claude-code-plugin) | Claude Code. No Python |

## VS Code extension

```bash
code --install-extension pragmatest.lvkit
```

Or search **LVKit** in the Extensions view. The extension carries its own copy of `lvkit`. It is built for Linux x64, Windows x64, macOS Intel and macOS Apple silicon, and there is a browser build for hosted editors such as vscode.dev. It needs VS Code 1.84 or newer; handing LVKit's tools to VS Code's agent mode needs 1.101. See [VS Code extension](../reference/vscode-extension.md).

## Command line

Use one of these:

```bash
pipx install lvkit
uv tool install lvkit
pip install lvkit
```

`pipx` and `uv` put `lvkit` in its own environment, so it cannot clash with your other Python packages. With `pip`, use a virtual environment. Check the result:

```bash
lvkit --version
```

```text
lvkit 0.9.3
```

`lvkit visualize` needs `pyvis` as well (`pip install lvkit[visualize]`). Running a generated front panel needs `pip install lvkit[panel]`.

## Claude Code plugin

```bash
claude plugin marketplace add pragmatest-dev/claude-plugins
claude plugin install lvkit-<platform>@pragmatest
```

`<platform>` is `mac-arm64`, `mac-intel`, `windows` or `linux`. The plugin brings the `lvkit` program, its tools and its [skills](../work-with-ai-agents/agent-skills.md). For other assistants, see [Connect your agent](../work-with-ai-agents/connect-your-agent.md). For every download, see [Installing](../reference/install.md).

## Upgrade or remove

| Installed with | Upgrade | Remove |
|---|---|---|
| pipx | `pipx upgrade lvkit` | `pipx uninstall lvkit` |
| uv | `uv tool upgrade lvkit` | `uv tool uninstall lvkit` |
| pip | `pip install -U lvkit` | `pip uninstall lvkit` |
| VS Code | Update it in the Extensions view | `code --uninstall-extension pragmatest.lvkit` |

## Good to know

- **LVKit keeps a cache outside your project**, in `~/.lvkit/cache` (Windows: `%USERPROFILE%\.lvkit\cache`). Uninstalling leaves it. You can delete the folder at any time. See [The lvkit cache](../reference/cache.md).
- **Behaviour-monitoring antivirus can stop a first run**, because it writes many files quickly. The same page says what to exclude.

## Next

[Quickstart](quickstart.md) · [What leaves your computer](../fundamentals/what-leaves-your-computer.md)
