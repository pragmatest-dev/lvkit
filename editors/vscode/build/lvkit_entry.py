"""PyInstaller entry point for the bundled lvkit CLI (VS Code extension)."""
import multiprocessing

from lvkit.cli import main

if __name__ == "__main__":
    # The MCP server and the multi-VI commands start worker processes; in a
    # frozen build each one starts by running this entry point, which must hand
    # control to the worker instead of starting another CLI.
    multiprocessing.freeze_support()
    main()
