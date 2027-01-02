"""JSON written into a page's ``<script>`` block."""

from __future__ import annotations

import json


def script_json(value: object) -> str:
    """``value`` as JSON that is safe inside an HTML ``<script>`` element.

    ``<`` is written as ``\\u003c``, so a string in ``value`` can neither close
    the script block nor open an HTML comment in it. The parsed value is the
    same. In JSON, ``<`` occurs only inside strings, so replacing it in the
    encoded text changes nothing else.
    """
    return json.dumps(value).replace("<", "\\u003c")
