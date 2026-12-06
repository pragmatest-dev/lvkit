"""``RenderView`` — which picture of a file ``render`` draws.

A standalone, dependency-free leaf module so the CLI's argparse setup and the
output cache can name the pictures WITHOUT importing the render stack. A VI has
two pictures, its block diagram and its front panel; a ``.ctl`` control has only
its front panel. ``combined`` is both pictures in one file, switched by a tab.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path


class Picture(StrEnum):
    """One of a VI's two pictures: what a change is in, what a tab shows."""

    BLOCK_DIAGRAM = "block-diagram"
    FRONT_PANEL = "front-panel"


class RenderView(StrEnum):
    """What ``render`` draws of a file: one picture, or both in one tabbed file."""

    BLOCK_DIAGRAM = Picture.BLOCK_DIAGRAM.value
    FRONT_PANEL = Picture.FRONT_PANEL.value
    COMBINED = "combined"


# What ``--view`` / the MCP ``view`` argument accepts: either picture, the two
# pictures in one tabbed file, or the two pictures as two files.
BOTH = "both"
VIEW_CHOICES = (
    RenderView.BLOCK_DIAGRAM.value,
    RenderView.FRONT_PANEL.value,
    RenderView.COMBINED.value,
    BOTH,
)


def is_control(path: Path) -> bool:
    """Whether ``path`` is a ``.ctl`` control, which has no block diagram."""
    return path.suffix.lower() == ".ctl"


def views_for(path: Path, requested: str | None, fmt: str) -> tuple[RenderView, ...]:
    """The pictures ``requested`` (``None`` for the default) asks of ``path`` drawn
    to ``fmt`` (``"html"`` or ``"svg"``), in the order they are drawn. A VI's
    default is its tabbed page (``combined``) as HTML and its block diagram as
    SVG; ``both`` is the two pictures as two files. A control has only its front
    panel, so every request for it is that one picture. Raises ``ValueError`` for
    a request that is not one of ``VIEW_CHOICES``."""
    if requested is not None and requested not in VIEW_CHOICES:
        raise ValueError(
            f"view must be one of {', '.join(VIEW_CHOICES)}, not {requested!r}"
        )
    if is_control(path):
        return (RenderView.FRONT_PANEL,)
    if requested is None:
        return (RenderView.COMBINED if fmt == "html" else RenderView.BLOCK_DIAGRAM,)
    if requested == RenderView.BLOCK_DIAGRAM.value:
        return (RenderView.BLOCK_DIAGRAM,)
    if requested == RenderView.FRONT_PANEL.value:
        return (RenderView.FRONT_PANEL,)
    if requested == RenderView.COMBINED.value:
        return (RenderView.COMBINED,)
    return (RenderView.BLOCK_DIAGRAM, RenderView.FRONT_PANEL)
