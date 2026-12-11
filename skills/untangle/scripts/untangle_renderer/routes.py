"""SVG route renderers for paired source handoffs."""

from __future__ import annotations

import re
from typing import Any

from .layout import _escape, _path_location, _path_nodes, _svg_text, _wrapped_svg


def render_path_comparison_svg(knot: dict[str, Any], path_id: str) -> str:
    """Draw every supplied handoff, keeping source owners in the same positions."""
    comparison = knot["comparison"]
    paths = {phase: next(path for path in comparison[phase]["paths"] if path["id"] == path_id)
             for phase in ("before", "after")}
    owners: list[str] = []
    nodes = {}
    for phase, path in paths.items():
        nodes[phase] = [(comparison[phase]["snippets"][node["snippet"] - 1]["path"], node)
                        for node in _path_nodes(path)]
        for owner, _ in nodes[phase]:
            if owner not in owners:
                owners.append(owner)
    # The two diagonal handoffs cross when a four-owner detour is present.
    # The direct replacement runs across the top between the same endpoints.
    slots = [(0, 0), (1, 1), (0, 1), (1, 0), (0, 2), (1, 2), (0, 3), (1, 3)]
    if len(owners) == 2:
        slots = [(0, 0), (1, 0)]
    positions = dict(zip(owners, slots, strict=False))
    node_height = 112
    for phase in paths:
        for _, node in nodes[phase]:
            label_lines = len(_wrapped_svg(0, 0, node["label"], width=18, size=22)[0])
            source_lines = len(_wrapped_svg(0, 0, _path_location(node, comparison[phase]), width=23, size=17)[0])
            node_height = max(node_height, 28 + label_lines * 31 + source_lines * 26)
    for owner in owners:
        ghost_lines = len(_wrapped_svg(0, 0, owner, width=21, size=19)[0])
        node_height = max(node_height, 65 + ghost_lines * 28)
    rows = max(row for _, row in positions.values()) + 1
    title_lines, _ = _wrapped_svg(28, 40, paths["before"]["label"], width=65, size=29, color="#f2f6fb")
    header_extra = (len(title_lines) - 1) * 38
    value_lines = max(len(_wrapped_svg(0, 0, path["value"], width=48, size=18)[0]) for path in paths.values())
    graph_top = 190 + (value_lines - 1) * 27
    bottom = graph_top + rows * node_height + (rows - 1) * 116
    height = bottom + 105 + header_extra
    ordinal = next(index for index, path in enumerate(comparison["before"]["paths"]) if path["id"] == path_id)
    prefix = f'route-{knot["id"]}-{ordinal}'
    counts = {phase: len(nodes[phase]) - 1 for phase in paths}
    parts = [
        f'<svg class="path-comparison" xmlns="http://www.w3.org/2000/svg" width="1120" height="{height}" viewBox="0 0 1120 {height}" role="img" aria-labelledby="{prefix}-title {prefix}-description">',
        f'<title id="{prefix}-title">{_escape(paths["before"]["label"])}: {_escape(knot["title"])}</title>',
        f'<desc id="{prefix}-description">Every arrow is a supplied source-to-source handoff. The same owners keep their positions. Owners outside a route remain visible; crossings are layout, not extra connections.</desc>',
        f'<rect width="1120" height="{height}" rx="16" fill="#0a101b"/>',
        *title_lines,
        _svg_text(28, 73 + header_extra, "Follow the arrows. Numbers identify each source-to-source handoff.", 18, "#b9c9db"),
        f'<g transform="translate(0 {header_extra})">',
    ]
    for phase, offset, heading in (("before", 16, "BEFORE"), ("after", 576, "AFTER")):
        side = comparison[phase]
        active = dict(nodes[phase])
        count = counts[phase]
        marker_id = f'{prefix}-{phase}-arrow'
        parts.extend([
            f'<g class="route-phase" data-phase="{phase}" transform="translate({offset} 0)">',
            f'<rect x="0" y="100" width="528" height="{bottom - 78}" rx="12" fill="#101b2b" stroke="#35465d"/>',
            _svg_text(20, 134, f'{heading} / {count} handoff' + ("s" if count != 1 else ""), 23, "#f2f6fb", "700"),
            *_wrapped_svg(20, 164, paths[phase]["value"], width=48, size=18, color="#f4a261")[0],
            f'<defs><marker id="{marker_id}" viewBox="0 0 12 12" refX="10" refY="6" markerWidth="4" markerHeight="4" orient="auto-start-reverse"><path d="M 0 0 L 12 6 L 0 12 Z" fill="#f4a261"/></marker></defs>',
        ])
        for index, ((source, _), (target, _)) in enumerate(zip(nodes[phase], nodes[phase][1:]), 1):
            col_a, row_a = positions[source]
            col_b, row_b = positions[target]
            ax, ay = 20 + col_a * 270, graph_top + row_a * (node_height + 116)
            bx, by = 20 + col_b * 270, graph_top + row_b * (node_height + 116)
            outer_gutter = abs(row_a - row_b) > 1
            if row_a == row_b:
                sx, sy = ax + (218 if col_b > col_a else 0), ay + node_height / 2
                tx, ty = bx + (0 if col_b > col_a else 218), by + node_height / 2
                route = f'M {sx} {sy} L {tx} {ty}'
            elif outer_gutter:
                # Long row jumps leave each card at its outside edge. Same-column
                # links travel only in that outside gutter. Cross-column links
                # cross the clear band above the first card row.
                sx, sy = ax + (0 if col_a == 0 else 218), ay + node_height / 2
                tx, ty = bx + (0 if col_b == 0 else 218), by + node_height / 2
                source_gutter = 8 if col_a == 0 else 520
                target_gutter = 8 if col_b == 0 else 520
                if col_a == col_b:
                    route = (
                        f'M {sx} {sy} L {source_gutter} {sy} '
                        f'L {target_gutter} {ty} L {tx} {ty}'
                    )
                else:
                    gutter_y = graph_top - 12
                    route = (
                        f'M {sx} {sy} L {source_gutter} {sy} '
                        f'L {source_gutter} {gutter_y} '
                        f'L {target_gutter} {gutter_y} '
                        f'L {target_gutter} {ty} L {tx} {ty}'
                    )
            else:
                sx, sy = ax + 109, ay + (node_height if row_b > row_a else 0)
                tx, ty = bx + 109, by + (0 if row_b > row_a else node_height)
                mid = (sy + ty) / 2
                route = f'M {sx} {sy} C {sx} {mid} {tx} {mid} {tx} {ty}'
            layout_attr = ' data-layout="outer-gutter"' if outer_gutter else ''
            parts.append(f'<path d="{route}" fill="none" stroke="#101b2b" stroke-width="12"/>')
            parts.append(f'<path class="route-wire" data-from="{_escape(source)}" data-to="{_escape(target)}"{layout_attr} d="{route}" fill="none" stroke="#f4a261" stroke-width="4" marker-end="url(#{marker_id})"/>')
            # Number labels sit in the outer gutter for long jumps so they do
            # not cover an owner card or another handoff.
            if outer_gutter:
                label_x = 4 if col_a == 0 else 524
                label_y = (sy + ty) / 2 if col_a == col_b else (sy + graph_top - 12) / 2
            else:
                label_x, label_y = sx + (tx - sx) * .22, sy + (ty - sy) * .22
            parts.append(f'<circle cx="{label_x}" cy="{label_y}" r="13" fill="#f4a261" stroke="#101b2b" stroke-width="3"/>')
            parts.append(_svg_text(label_x, label_y + 5, str(index), 15, "#10131b", "700", 'text-anchor="middle"'))
        for owner in owners:
            col, row = positions[owner]
            x, y = 20 + col * 270, graph_top + row * (node_height + 116)
            is_active = owner in active
            parts.append(f'<g class="route-owner" data-file="{_escape(owner)}" data-active="{str(is_active).lower()}" transform="translate({x} {y})">')
            border = 'stroke="#7186a0"' if is_active else 'stroke="#435267" stroke-dasharray="5 5"'
            parts.append(f'<rect width="218" height="{node_height}" rx="9" fill="#0a101b" {border} stroke-width="2"/>')
            if is_active:
                node = active[owner]
                label, _ = _wrapped_svg(14, 31, node["label"], width=18, size=22)
                location = _path_location(node, side)
                lines = len(_wrapped_svg(0, 0, location, width=23, size=17)[0])
                source, _ = _wrapped_svg(14, node_height - 17 - (lines - 1) * 26, location, width=23, size=17, color="#b9c9db")
                parts.extend([*label, *source])
            else:
                label, _ = _wrapped_svg(14, 31, owner, width=21, size=19, color="#8495aa")
                parts.extend([*label, _svg_text(14, node_height - 19, "outside this route", 17, "#8495aa")])
            parts.append('</g>')
        parts.append('</g>')
    if counts["before"] != counts["after"]:
        takeaway = f'{counts["before"]} handoffs before → {counts["after"]} after. Wire color stays the same in both panels.'
    else:
        takeaway = "Compare what each file does and what it passes across the boundary."
    parts.append(_svg_text(28, bottom + 57, takeaway, 19, "#dce6f2"))
    parts.append(_svg_text(28, bottom + 87, "Positions stay fixed across panels. Only the supplied handoffs are drawn.", 17, "#a9bed5"))
    return "\n".join([*parts, '</g>', '</svg>'])


def render_knot_routes_svg(knot: dict[str, Any], path_ids: tuple[str, ...]) -> str:
    """Present related source routes together without changing their handoffs."""
    title = f'Knot #{knot["id"]} · {knot["title"]}'
    heading, bottom = _wrapped_svg(28, 45, title, width=66, size=30, color="#f2f6fb")
    top = int(bottom) + 12
    parts = list(heading)
    for path_id in path_ids:
        route = render_path_comparison_svg(knot, path_id)
        route_height = int(re.search(r'height="(\d+)"', route).group(1))
        parts.append(route.replace("<svg ", f'<svg y="{top}" ', 1))
        top += route_height + 12
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="{top}" viewBox="0 0 1120 {top}" role="img" aria-labelledby="knot-routes-title knot-routes-description">',
        f'<title id="knot-routes-title">{_escape(title)}</title>',
        f'<desc id="knot-routes-description">{_escape(knot["comparison"]["after"]["summary"])}</desc>',
        f'<rect width="1120" height="{top}" rx="16" fill="#070c14"/>',
        *parts,
        "</svg>",
    ])
