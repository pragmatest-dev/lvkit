# Connect your agent

LVKit includes an MCP server: a small program your AI assistant starts on your computer, so it can read your VIs. Without it, a `.vi` file is binary and the assistant cannot search or read it. You do not need it if you only run `lvkit` yourself. Before you connect one, read [What leaves your computer](../fundamentals/what-leaves-your-computer.md): what the assistant reads goes to its provider.

## Without a config file

- **VS Code**: install the [LVKit extension](../reference/vscode-extension.md). On VS Code 1.101 or newer it registers the server for agent mode.
- **Claude Code**: install the [plugin](../get-started/install.md#claude-code-plugin).

## With a config file

The configs below run the server with [uv](https://docs.astral.sh/uv/), which downloads LVKit on first use. If you [installed the command line](../get-started/install.md#command-line), use `lvkit` as the command and `["mcp"]` as the arguments instead.

**Claude Code**

```bash
claude mcp add lvkit -- uvx --from lvkit lvkit-mcp
```

**Cursor**, and other clients that use `mcpServers`

```json
{
  "mcpServers": {
    "lvkit": { "command": "uvx", "args": ["--from", "lvkit", "lvkit-mcp"] }
  }
}
```

**VS Code** by hand, in `.vscode/mcp.json`

```json
{
  "servers": {
    "lvkit": { "type": "stdio", "command": "uvx", "args": ["--from", "lvkit", "lvkit-mcp"] }
  }
}
```

**GitHub Copilot CLI**, in `~/.copilot/mcp-config.json`

```json
{
  "mcpServers": {
    "lvkit": { "type": "local", "command": "uvx", "args": ["--from", "lvkit", "lvkit-mcp"] }
  }
}
```

**Codex**, in `.codex/config.toml`

```toml
[mcp_servers.lvkit]
command = "uvx"
args = ["--from", "lvkit", "lvkit-mcp"]
```

## Check it

```bash
lvkit mcp --selftest
```

```text
MCP selftest OK: server initialized, 9 tools listed.
```

With uv and nothing installed, run `uvx --from lvkit lvkit mcp --selftest`. Then restart your assistant and ask it which LVKit tools it has.

## Good to know

- **Open your project folder in the assistant.** A question that names no project is answered for the folder the client has open. A client that does not say which folder is open gets the folders you list after `lvkit mcp`, else `LVKIT_PROJECT_ROOT`, else the folder the server started in.
- **OpenG and other toolkit subVIs need their folder.** Tell the assistant where your `user.lib` is; the tools take it as `userlib`. See [Where LVKit looks for subVIs](../fundamentals/where-lvkit-looks-for-subvis.md).
- **A long call is stopped after 120 seconds** and reported as a problem. Set `LVKIT_MCP_TIMEOUT_S` to change that; `0` removes the limit.

## Next

[Ask an agent about VIs](ask-an-agent-about-vis.md) · [MCP tools](../reference/mcp.md)
