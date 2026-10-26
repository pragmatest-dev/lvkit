"""The modules a generated package defines for state that VIs share: the named
queues and the Shared Variables."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path

from .ast_utils import unique_names
from .queue_module import QUEUES_MODULE, NamedQueues
from .shared_variable_module import SHARED_VARIABLES_MODULE, SharedVariables


@dataclass
class PackageModules:
    """What the VIs of one package declare as they are generated, and the file
    stems of the modules that define it at the package root. The stems differ
    from the library folders (``reserved``) and from each other."""

    reserved: Collection[str] = ()
    queues: NamedQueues = field(default_factory=NamedQueues)
    shared_variables: SharedVariables = field(default_factory=SharedVariables)

    def __post_init__(self) -> None:
        held = sorted(self.reserved)
        stems = unique_names([*held, QUEUES_MODULE, SHARED_VARIABLES_MODULE])
        self.queues_stem, self.shared_variables_stem = stems[len(held) :]

    def write(self, folder: Path) -> list[Path]:
        """Write each module that has a declaration into ``folder``; the files
        written."""
        written: list[Path] = []
        for stem, source in (
            (self.queues_stem, self.queues.build_module()),
            (self.shared_variables_stem, self.shared_variables.build_module()),
        ):
            if source is not None:
                path = folder / f"{stem}.py"
                path.write_text(source, encoding="utf-8")
                written.append(path)
        return written
