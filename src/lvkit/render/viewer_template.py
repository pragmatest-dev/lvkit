"""Fill a viewer page's packaged template (``render/templates/*.html``)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from importlib.resources import files

# A template's markers, e.g. ``__TITLE__``.
_MARKER = re.compile(r"__[A-Z]+(?:_[A-Z]+)*__")


def viewer_page(template_name: str, markers: Mapping[str, str]) -> str:
    """The standalone page of template ``template_name``, each marker replaced by
    its HTML, in one pass over the template: a VI's own string that spells a marker
    stays that string. Prefixed with a doctype and charset meta tag, which an
    extension's CSP injection looks for."""
    template = (files("lvkit.render") / "templates" / template_name).read_text(
        encoding="utf-8"
    )
    html = _MARKER.sub(lambda m: markers.get(m[0], m[0]), template)
    return "<!doctype html>\n<meta charset='utf-8'>\n" + html
