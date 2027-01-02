"""VI page rendering mixin for HTMLDocGenerator.

Methods: _render_diagram, _render_vi_page, _render_controls_table,
_render_indicators_table, _render_dependencies_section,
_render_type_definitions_section, _render_callers_section,
_render_polymorphic_section, _render_access_badge, _render_method_overrides_section.
"""

from __future__ import annotations

from collections.abc import Callable
from html import escape
from pathlib import Path
from typing import TYPE_CHECKING, Any

from lvkit.docs.page_names import PageName
from lvkit.graph.models import MethodAccessInfo, MethodOverrideInfo
from lvkit.render.script_json import script_json

from .panel_section import front_panel_section
from .typedef_page import TypedefPage


class ViPageMixin:
    """Mixin providing VI page rendering methods."""

    # These attributes are defined on HTMLDocGenerator in core.py
    doc_title: str
    doc_type: str
    all_vis: set[str]
    typedef_pages: dict[str, TypedefPage]
    page_names: dict[str, PageName]

    if TYPE_CHECKING:
        # Stubs for methods defined on other mixins, resolved via MRO
        def _extract_library_group(self, vi_name: str) -> str: ...
        def _vi_short_label(self, vi_name: str) -> str: ...
        def _vi_name_to_filename(self, vi_name: str) -> str: ...
        def _class_name_to_filename(self, classname: str) -> str: ...

    def _render_diagram(
        self,
        diagram_svg: str,
        subvi_nodes: dict[str, str],
        relative_link: Callable[[str], str],
    ) -> str:
        """Embed the SVG block diagram and attach click-to-navigate behaviour to
        its subVI nodes.

        Navigation lives HERE in the doc layer, keyed on the ``data-node`` ids
        the renderer already emits — the renderer itself stays navigation-free.
        Only subVIs that have their own documented page become links."""
        nav = {
            node_id: relative_link(target)
            for node_id, target in subvi_nodes.items()
            if target in self.all_vis
        }
        nav_script = ""
        if nav:
            nav_script = (
                "<script>/*<![CDATA[*/(function(){"
                f"var NAV={script_json(nav)};"
                "document.querySelectorAll('.diagram-container [data-node]')"
                ".forEach(function(g){"
                "var u=NAV[g.getAttribute('data-node')];if(!u)return;"
                "g.style.cursor='pointer';g.setAttribute('tabindex','0');"
                "g.addEventListener('click',function(){location.href=u;});"
                "});})();/*]]>*/</script>"
            )
        return (
            '<div class="diagram-container" style="overflow:auto">'
            f"{diagram_svg}</div>{nav_script}"
        )

    def _render_vi_page(self, vi_data: dict[str, Any]) -> str:
        """Render VI page HTML."""
        vi_name = vi_data["vi_name"]
        controls = vi_data.get("controls", [])
        indicators = vi_data.get("indicators", [])
        off_pane_controls = vi_data.get("off_pane_controls", [])
        off_pane_indicators = vi_data.get("off_pane_indicators", [])
        dependencies = vi_data.get("dependencies", {})
        callers = vi_data.get("callers", [])
        type_definitions = vi_data.get("type_definitions", {})
        is_poly = vi_data.get("is_polymorphic", False)
        variant_params = vi_data.get("variant_params", [])
        icon_path = vi_data.get("icon_path")
        owning_class = vi_data.get("owning_class")
        method_access = vi_data.get("method_access")
        method_overrides = vi_data.get("method_overrides")

        # Create a relative link function for this VI's directory
        current_lib = self._extract_library_group(vi_name)

        def relative_link(target_vi_name: str) -> str:
            target_path = self._vi_name_to_filename(target_vi_name)
            target_lib = self._extract_library_group(target_vi_name)
            # If same library, use just the filename
            if target_lib == current_lib:
                return (
                    target_path.split("/", 1)[1] if "/" in target_path else target_path
                )
            # Otherwise use relative path from subdirectory
            return "../" + target_path

        # Build sections with relative links
        controls_html = self._render_controls_table(controls)
        indicators_html = self._render_indicators_table(indicators)
        front_panel_html = front_panel_section(
            vi_data.get("front_panel_svg"),
            vi_data.get("front_panel_note"),
            self._render_off_pane_tables(off_pane_controls, off_pane_indicators),
        )
        dependencies_html = self._render_dependencies_section(
            dependencies, relative_link
        )
        callers_html = self._render_callers_section(callers, relative_link)

        def typedef_link(key: str) -> str | None:
            page = self.typedef_pages.get(key)
            return "../" + page.filename if page is not None else None

        type_definitions_html = self._render_type_definitions_section(
            type_definitions, typedef_link
        )
        diagram_svg = vi_data.get("diagram_svg")
        if diagram_svg:
            dataflow_html = self._render_diagram(
                diagram_svg, vi_data.get("subvi_nodes", {}), relative_link
            )
        else:
            dataflow_html = (
                '<div class="diagram-note">Block diagram unavailable — '
                "no diagram geometry for this VI.</div>"
            )

        # Polymorphic section if applicable
        poly_html = ""
        if is_poly and variant_params:
            poly_html = self._render_polymorphic_section(variant_params, relative_link)

        # Class hierarchy: breadcrumb link back to the owning class, an
        # access-scope badge, and an Overrides/Overridden-by section.
        breadcrumb_class_html = ""
        # A VI that is a file is shown by its file name, never its path.
        shown_name = Path(vi_name).name if vi_name in self.page_names else vi_name
        display_vi_name = shown_name
        if owning_class:
            class_href = "../" + self._class_name_to_filename(owning_class)
            breadcrumb_class_html = (
                f'<a href="{escape(class_href)}">{escape(owning_class)}</a> / '
            )
            display_vi_name = shown_name.rsplit(":", 1)[-1]
        access_badge_html = self._render_access_badge(method_access)
        overrides_html = self._render_method_overrides_section(
            method_overrides, relative_link
        )

        # Pre-compute values used inside the HTML f-string
        icon_html = (
            f'<img src="{icon_path}" alt="VI Icon" class="vi-icon">'
            if icon_path
            else ""
        )
        vi_type_label = (
            f"{'Polymorphic ' if is_poly else ''}{self.doc_type.capitalize()}"
        )
        if is_poly:
            summary_text = f"Polymorphic VI with {len(variant_params)} variant(s)"
        else:
            summary_text = (
                f"Takes {len(controls)} input(s), returns {len(indicators)} output(s)"
            )

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{escape(shown_name)} - {escape(self.doc_title)}</title>
    <link rel="stylesheet" href="../style.css">
</head>
<body>
    <nav class="breadcrumb">
        <a href="../index.html">{escape(self.doc_title)}</a> /
        {breadcrumb_class_html}<span>{escape(display_vi_name)}</span>
    </nav>

    <header>
        <div class="vi-header">
            {icon_html}
            <div class="vi-header-text">
                <h1>{escape(shown_name)}{access_badge_html}</h1>
                <p class="vi-type">{vi_type_label}</p>
            </div>
        </div>
    </header>

    <main>
        <section id="summary">
            <h2>Summary</h2>
            <p>{summary_text}</p>
        </section>

        {poly_html}

        {overrides_html}

        <section id="inputs">
            <h2>Inputs (Controls)</h2>
            {controls_html}
        </section>

        <section id="outputs">
            <h2>Outputs (Indicators)</h2>
            {indicators_html}
        </section>

        {front_panel_html}

        <section id="dataflow">
            <h2>Block Diagram (Dataflow)</h2>
            {dataflow_html}
        </section>

        <section id="dependencies">
            <h2>Dependencies (Calls)</h2>
            {dependencies_html}
        </section>

        {type_definitions_html}

        <section id="callers">
            <h2>Used By</h2>
            {callers_html}
        </section>
    </main>

    <footer>
        <p>Generated by lvkit generate_documents</p>
        <p class="trademark">LabVIEW, NI, and National Instruments are trademarks of
        National Instruments Corporation. lvkit is an independent project, not
        affiliated with, authorized by, endorsed by, or sponsored by NI.</p>
    </footer>
</body>
</html>
"""

    def _render_controls_table(self, controls: list[dict[str, Any]]) -> str:
        """Render inputs table."""
        if not controls:
            return "<p>No inputs</p>"

        rows = []
        for ctrl in controls:
            default_val = ctrl.get("default_value")
            if default_val is None:
                default_val = "—"
            rows.append(
                f"""
            <tr>
                <td>{escape(str(ctrl["name"]))}</td>
                <td><code>{escape(str(ctrl["type"]))}</code></td>
                <td>{escape(str(default_val))}</td>
            </tr>
            """
            )

        return f"""
        <table>
            <thead>
                <tr>
                    <th>Name</th>
                    <th>Type</th>
                    <th>Default</th>
                </tr>
            </thead>
            <tbody>
                {"".join(rows)}
            </tbody>
        </table>
        """

    def _render_off_pane_tables(
        self, controls: list[dict[str, Any]], indicators: list[dict[str, Any]]
    ) -> str:
        """Tables of the front-panel controls and indicators that are not on the
        connector pane; empty when there are none."""
        parts: list[str] = []
        if controls:
            parts.append("<h3>Controls not on the connector pane</h3>")
            parts.append(self._render_controls_table(controls))
        if indicators:
            parts.append("<h3>Indicators not on the connector pane</h3>")
            parts.append(self._render_indicators_table(indicators))
        return "\n".join(parts)

    def _render_indicators_table(self, indicators: list[dict[str, Any]]) -> str:
        """Render outputs table."""
        if not indicators:
            return "<p>No outputs</p>"

        rows = []
        for ind in indicators:
            rows.append(
                f"""
            <tr>
                <td>{escape(str(ind["name"]))}</td>
                <td><code>{escape(str(ind["type"]))}</code></td>
            </tr>
            """
            )

        return f"""
        <table>
            <thead>
                <tr>
                    <th>Name</th>
                    <th>Type</th>
                </tr>
            </thead>
            <tbody>
                {"".join(rows)}
            </tbody>
        </table>
        """

    def _render_dependencies_section(
        self, dependencies: dict[str, str], link_fn: Callable[[str], str]
    ) -> str:
        """Render dependencies with links.

        Args:
            dependencies: Dict mapping QUALIFIED VI names to descriptions
            link_fn: Function to generate link paths from qualified names
        """
        if not dependencies:
            return "<p>No SubVI calls</p>"

        items = []
        for qualified_name, description in dependencies.items():
            # Display the short name but link using qualified name
            display_name = escape(self._vi_short_label(qualified_name))

            summary = f" - {escape(description)}" if description else ""

            # Only create link if this VI has a documentation page
            if qualified_name in self.all_vis:
                link = escape(link_fn(qualified_name))
                items.append(
                    f"""
            <li>
                <a href="{link}"><code>{display_name}</code></a>{summary}
            </li>
            """
                )
            else:
                # Just show the name without a link for vilib VIs or external deps
                items.append(
                    f"""
            <li>
                <code>{display_name}</code>{summary}
            </li>
            """
                )

        return f"""
        <ul class="dependency-list">
            {"".join(items)}
        </ul>
        """

    def _render_type_definitions_section(
        self,
        type_definitions: dict[str, str],
        link_fn: Callable[[str], str | None],
    ) -> str:
        """The type definitions (``.ctl``) this VI uses, each linked to its page
        when one exists. Empty string (no section) when it uses none.

        Args:
            type_definitions: Dict mapping a typedef's PATH key to its display
                name.
            link_fn: Function giving a typedef's page link from its path key, or
                None when it has no page (a stub).
        """
        if not type_definitions:
            return ""
        items = []
        for key, display_name in sorted(
            type_definitions.items(), key=lambda kv: (kv[1], kv[0])
        ):
            name = f"<code>{escape(display_name)}</code>"
            href = link_fn(key)
            if href is not None:
                items.append(f'<li><a href="{escape(href)}">{name}</a></li>')
            else:
                items.append(f"<li>{name}</li>")
        return (
            '<section id="type-definitions"><h2>Type Definitions</h2>'
            f'<ul class="dependency-list">{"".join(items)}</ul></section>'
        )

    def _render_callers_section(
        self, callers: list[str], link_fn: Callable[[str], str]
    ) -> str:
        """Render reverse links (who calls this VI).

        Args:
            callers: List of QUALIFIED VI names that call this VI
            link_fn: Function to generate link paths from qualified names
        """
        if not callers:
            return "<p>Not called by any VI in this documentation</p>"

        items = []
        for qualified_name in callers:
            # Display the short name but link using qualified name
            display_name = escape(self._vi_short_label(qualified_name))
            link = escape(link_fn(qualified_name))
            items.append(
                f"""
            <li><a href="{link}"><code>{display_name}</code></a></li>
            """
            )

        return f"""
        <ul class="caller-list">
            {"".join(items)}
        </ul>
        """

    def _render_polymorphic_section(
        self, variant_params: list[dict], link_fn: Callable[[str], str]
    ) -> str:
        """Render polymorphic variants section with parameter comparison.

        Args:
            variant_params: List of dicts with variant info (name, inputs, outputs)
            link_fn: Function to generate links to other VIs
        """
        if not variant_params:
            return ""

        # Collect all parameter names across all variants
        all_input_names = set()
        all_output_names = set()
        for variant in variant_params:
            for inp in variant["inputs"]:
                all_input_names.add(inp["name"])
            for out in variant["outputs"]:
                all_output_names.add(out["name"])

        # Check which params are common to ALL variants
        common_inputs = set(all_input_names)
        common_outputs = set(all_output_names)
        for variant in variant_params:
            variant_input_names = {inp["name"] for inp in variant["inputs"]}
            variant_output_names = {out["name"] for out in variant["outputs"]}
            common_inputs &= variant_input_names
            common_outputs &= variant_output_names

        # Build variant links
        variant_links = []
        for variant in variant_params:
            name = f"<code>{escape(self._vi_short_label(variant['name']))}</code>"
            if variant["name"] in self.all_vis:
                link = escape(link_fn(variant["name"]))
                variant_links.append(f'<li><a href="{link}">{name}</a></li>')
            else:
                variant_links.append(f"<li>{name}</li>")

        # Build parameter comparison table
        param_rows = []

        # Input parameters
        for param_name in sorted(all_input_names):
            is_common = param_name in common_inputs
            present_in = []
            for variant in variant_params:
                if any(inp["name"] == param_name for inp in variant["inputs"]):
                    present_in.append("✓")
                else:
                    present_in.append("—")

            common_badge = (
                '<span class="param-common">All</span>'
                if is_common
                else '<span class="param-some">Some</span>'
            )
            cells = "".join(f"<td>{mark}</td>" for mark in present_in)
            param_rows.append(
                f"<tr><td><strong>{escape(param_name)}</strong> (input)</td>"
                f"<td>{common_badge}</td>{cells}</tr>"
            )

        # Output parameters
        for param_name in sorted(all_output_names):
            is_common = param_name in common_outputs
            present_in = []
            for variant in variant_params:
                if any(out["name"] == param_name for out in variant["outputs"]):
                    present_in.append("✓")
                else:
                    present_in.append("—")

            common_badge = (
                '<span class="param-common">All</span>'
                if is_common
                else '<span class="param-some">Some</span>'
            )
            cells = "".join(f"<td>{mark}</td>" for mark in present_in)
            param_rows.append(
                f"<tr><td><strong>{escape(param_name)}</strong> (output)</td>"
                f"<td>{common_badge}</td>{cells}</tr>"
            )

        # Build table header with variant names
        variant_headers = "".join(
            f"<th>{escape(self._vi_short_label(v['name']))}</th>"
            for v in variant_params
        )

        return f"""
        <section id="polymorphic-variants" class="poly-section">
            <h2>⚡ Polymorphic Variants</h2>
            <p>This VI has {len(variant_params)} implementation variant(s):</p>
            <ul class="variant-list">
                {"".join(variant_links)}
            </ul>

            <h3>Parameter Comparison</h3>
            <table class="param-comparison">
                <thead>
                    <tr>
                        <th>Parameter</th>
                        <th>Availability</th>
                        {variant_headers}
                    </tr>
                </thead>
                <tbody>
                    {"".join(param_rows)}
                </tbody>
            </table>
        </section>
        """

    def _render_access_badge(self, access: MethodAccessInfo | None) -> str:
        """Render a small access-scope badge (+ accessor kind, if any)."""
        if access is None or not access.scope:
            return ""
        html = f' <span class="scope-badge scope-{access.scope}">{access.scope}</span>'
        if access.is_accessor and access.accessor_type:
            html += f' <span class="accessor-badge">{access.accessor_type}</span>'
        return html

    def _render_method_overrides_section(
        self,
        overrides: MethodOverrideInfo | None,
        link_fn: Callable[[str], str],
    ) -> str:
        """Render the Overrides / Overridden-by hierarchy section for a method page.

        Returns "" when there is no override relationship to show.
        """
        if overrides is None:
            return ""

        parts: list[str] = []
        if overrides.overrides:
            parts.append(
                f"<p><strong>Overrides:</strong> "
                f'<a href="{escape(link_fn(overrides.overrides))}">'
                f"<code>{escape(self._vi_short_label(overrides.overrides))}</code>"
                "</a></p>"
            )
        if overrides.overridden_by:
            items = "".join(
                f'<li><a href="{escape(link_fn(v))}">'
                f"<code>{escape(self._vi_short_label(v))}</code></a></li>"
                for v in overrides.overridden_by
            )
            parts.append(
                f"<p><strong>Overridden by:</strong></p>"
                f'<ul class="override-list">{items}</ul>'
            )

        if not parts:
            return ""

        return f"""
        <section id="hierarchy">
            <h2>Class Hierarchy</h2>
            {"".join(parts)}
        </section>
        """
