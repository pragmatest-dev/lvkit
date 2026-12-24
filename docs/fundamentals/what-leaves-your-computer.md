# What leaves your computer

VIs are often confidential. This page says where their contents go with each way of using LVKit.

| You use | Your VI's contents |
|---|---|
| The `lvkit` command | Stay on your computer |
| The VS Code extension on your computer | Stay on your computer |
| The VS Code extension in a browser | Are processed in your browser |
| An AI assistant with LVKit's tools | **Go to the assistant's provider**, as far as the assistant reads them |
| The upload box on pragmatest.com | **Are sent to a server**, and a copy stays there for a while |

## The command line

LVKit's commands read and write files on your computer. Its code for them opens no network connection, and has no usage reporting.

- LVKit keeps unpacked copies of your VIs and a project index in `~/.lvkit/cache`. Treat that folder like the VIs themselves. See [The lvkit cache](../reference/cache.md).
- Installing or upgrading downloads from the internet, and `uvx` may download LVKit when it starts.
- Rendered, diff and documentation pages have links to NI's documentation. A link contacts NI only if you click it.
- The graph page from `lvkit visualize` is made by the separate `pyvis` package and can load scripts and styles from public servers when you open it.
- Python you generate does whatever your VIs do, including any network communication they have.

## VS Code on your computer

The extension runs its own `lvkit` and `git` on your computer, and its code makes no network calls. If you set `lvkit.path`, it runs that program instead. VS Code itself and other extensions have their own policies.

## VS Code in a browser

In vscode.dev and other hosted editors, LVKit runs inside your browser. It downloads its program files from `cdn.jsdelivr.net`, `pypi.org` and `files.pythonhosted.org`, then reads your VI there. Its code sends no VI contents to them. The editor's host already has the files you open in it.

## AI assistants

The MCP server runs on your computer and talks only to the program that started it. What it answers with (names, types, wiring, constants, comments) goes to your assistant, and the assistant sends it to whoever runs its model. An assistant that runs commands can read your files in other ways too, and the `lvkit-resolve` [skill](../work-with-ai-agents/agent-skills.md) lets it search the web.

Check your provider's terms and your employer's rules before you point an assistant at confidential VIs.

## The upload box on pragmatest.com

The **Upload your own** box on the render page sends your file over the internet to a render service LVKit runs on Google Cloud Run.

- The uploaded file is written to a temporary folder and deleted when the request ends.
- **The unpacked contents** (block diagram, front panel, icon) **and an index of the VI are kept in that server's LVKit cache.** The service does not delete them. They last as long as that server instance does.
- The service accepts uploads from anyone, without sign-in.

**Do not upload a confidential VI.** Use the VS Code extension or `lvkit render`, which give you the same kind of picture on your own computer. The bundled examples on that page upload nothing of yours.

## Good to know

- **`.lvkit/` in your project** can hold information derived from your libraries. Decide whether it belongs in version control.
- **Generated code, documentation and rendered pages contain your VI's logic.** Share them as you would the VI.

## Next

[Connect your agent](../work-with-ai-agents/connect-your-agent.md) · [How LVKit reads a VI](how-lvkit-reads-a-vi.md)
