"""Render the wiring overview and static comparison."""

from __future__ import annotations

import re
import textwrap
from collections import defaultdict
from typing import Any

from .focus import build_focus, prepend_focus
from .layout import (
    FEATURE_COLORS, _comparison_knots, _escape, _feature_indices, _file_label,
    _function_traces, _path_location, _path_nodes, _positions, _svg_text, _truncate, _union_groups,
    _wiring_delta, _wrapped_svg,
)
from .manifest import STATUSES
from .routes import render_path_comparison_svg


def _marker_span(knot_ids: set[int], large: bool) -> int:
    return min(3, len(knot_ids)) * (36 if large else 29) - 2 if knot_ids else 0


def _svg_knot_markers(
    knot_ids: set[int], knots: dict[int, dict[str, Any]], after: bool, paths: set[str],
    x: float, y: float, large: bool = False,
) -> str:
    if not knot_ids:
        return ""
    priority = {"high": 0, "medium": 1, "low": 2}
    ordered = sorted(knot_ids, key=lambda knot_id: (priority[knots[knot_id]["severity"]], knot_id))
    visible = ordered[:2]
    details = []
    for knot_id in visible:
        knot = knots[knot_id]
        phase = "after" if after else "before"
        snippets = knot["comparison"][phase]["snippets"] if "comparison" in knot else []
        anchors = {}
        for origin, locations in (("after" if after else "baseline", snippets), ("baseline", knot["locations"])):
            for loc in locations:
                if loc["path"] in paths:
                    anchors.setdefault((loc["path"], loc["line"]), origin)
        locations = [
            f'{origin} {_file_label(path, 64)}:{_truncate(str(line), 12)}'
            for (path, line), origin in list(anchors.items())[:2]
        ]
        if len(anchors) > 2:
            locations.append(f"+{len(anchors) - 2} more locations")
        state = knot["status"] if after else "baseline knot"
        detail = f'#{_truncate(str(knot_id), 16)} {_truncate(knot["title"], 72)} · {state}'
        details.append(" · ".join([detail, ", ".join(locations)]) if locations else detail)
    remainder = len(ordered) - len(visible)
    if remainder:
        details.append(f"+{remainder} more knots")
    tooltip = "\n".join(details)
    result = [f'<g class="svg-knot-badge" data-knot-ids="{" ".join(str(knot_id) for knot_id in ordered)}">',
              f'<title>{_escape(tooltip)}</title>']
    cursor = x
    badge_width, badge_height = (34, 24) if large else (27, 15)
    font_size = 14 if large else 7.5
    baseline = 5 if large else 2.7
    step = 36 if large else 29
    for knot_id in visible:
        knot = knots[knot_id]
        resolved = after and knot["status"] == "fixed"
        fill = "#278355" if resolved else "#d94a57"
        identifier = f'#{knot_id}' if len(str(knot_id)) <= (2 if large else 4) else "#…"
        result.append(f'<rect x="{cursor:.1f}" y="{y - badge_height / 2:.1f}" width="{badge_width}" height="{badge_height}" rx="4" fill="{fill}"/>')
        result.append(_svg_text(cursor + badge_width / 2, y + baseline, identifier, font_size, "#ffffff", "700", 'text-anchor="middle"'))
        cursor += step
    if remainder:
        result.append(f'<rect x="{cursor:.1f}" y="{y - badge_height / 2:.1f}" width="{badge_width}" height="{badge_height}" rx="4" fill="#536174"/>')
        result.append(_svg_text(cursor + badge_width / 2, y + baseline, f"+{remainder}", font_size, "#ffffff", "700", 'text-anchor="middle"'))
    result.append("</g>")
    return "".join(result)


def _render_panel(
    snapshot: dict[str, Any] | None,
    title: str,
    x: int,
    data: dict[str, Any],
    file_groups: list[dict[str, Any]],
    feature_lookup: dict[str, int],
    *,
    width: int = 780,
) -> str:
    wide = width > 780
    readable = (
        len(file_groups) <= (10 if wide else 8)
        and len(data["features"]) <= (10 if wide else 8)
    )
    if snapshot is None:
        status_x = x + width - 196
        return (
            '<g class="snapshot-status" aria-label="After snapshot not run">'
            '<title>No final snapshot supplied</title>'
            f'<rect x="{status_x}" y="139" width="178" height="28" rx="6" fill="#111a28" stroke="#536174" stroke-dasharray="5 3"/>'
            + _svg_text(status_x + 89, 157, "AFTER NOT RUN", 11, "#c4d0de", "700", 'text-anchor="middle" letter-spacing="1"')
            + "</g>"
        )

    panel_y = 128
    parts = [f'<g class="snapshot-panel" aria-label="{_escape(title)} snapshot">',
             f'<rect x="{x}" y="{panel_y}" width="{width}" height="530" rx="14" fill="#0c1420" stroke="#243247"/>']
    parts.append(_svg_text(x + 18, 154, title.upper(), 13, "#97abc3", "700", 'letter-spacing="1.5"'))

    parts.append(_svg_text(x + 18, 180, "Revision: " + _truncate(snapshot["revision"], 82), 11, "#dce6f2", "500"))
    parts.append(f'<title>{_escape(snapshot["revision"])}</title>')
    parts.append(_svg_text(x + 18, 201, "Coverage: " + _truncate(snapshot["coverage"], 94), 10, "#96a6ba"))
    parts.append(f'<title>{_escape(snapshot["coverage"])}</title>')
    evidence_count = sum(len(edge["evidence"]) for edge in snapshot["edges"])
    count_line = f'{len(snapshot["files"])} files · {len(snapshot["edges"])} feature/file pairs · {evidence_count} source evidence records'
    parts.append(_svg_text(x + 18, 222, count_line, 11, "#b0bed0", "600"))

    graph_top, graph_bottom = (258.0 if readable else 244.0), 624.0
    feature_ys = _positions(len(data["features"]), graph_top, graph_bottom)
    feature_node_height = 48 if readable else 20
    file_node_height = 36 if readable else 20
    if wide:
        feature_pitch = (graph_bottom - graph_top) / max(1, len(feature_ys) - 1)
        file_pitch = (graph_bottom - graph_top) / max(1, len(file_groups) - 1)
        feature_node_height = min(40 if readable else 20, feature_pitch - 4)
        file_node_height = min(32 if readable else 20, file_pitch - 4)
    active_files = set(snapshot["files"])
    visible_group_members = [
        [path for path in group["members"] if path in active_files]
        for group in file_groups
    ]
    visible_group_ids = [index for index, members in enumerate(visible_group_members) if members]
    all_group_ys = _positions(len(file_groups), graph_top, graph_bottom)
    group_y = {index: y for index, y in enumerate(all_group_ys)}
    group_for_file = {path: index for index, group in enumerate(file_groups) for path in group["members"]}
    after = title.lower().startswith("after")
    phase = "after" if after else "before"
    knot_lookup = {knot["id"]: knot for knot in data["knots"]}
    knot_file_ids: dict[int, set[int]] = defaultdict(set)
    knot_feature_fallbacks: dict[int, set[int]] = defaultdict(set)
    absent_paths: set[str] = set()
    for knot in data["knots"]:
        affected_paths = {location["path"] for location in knot["locations"]}
        if "comparison" in knot:
            affected_paths.update(snippet["path"] for snippet in knot["comparison"][phase]["snippets"])
        for path in affected_paths:
            if path in active_files:
                knot_file_ids[group_for_file[path]].add(knot["id"])
            else:
                absent_paths.add(path)
                for feature_id in knot["features"]:
                    knot_feature_fallbacks[feature_lookup[feature_id]].add(knot["id"])

    feature_x = x + 16
    feature_w = 310 if wide and readable else 196 if readable else 166
    file_w = 360 if wide and readable else 252 if readable else 180
    file_x = x + width - file_w - 18
    pair_counts: dict[tuple[int, int], int] = defaultdict(int)
    for edge in snapshot["edges"]:
        pair_counts[(feature_lookup[edge["feature"]], group_for_file[edge["file"]])] += 1
    other = data["before"] if after else data["after"]
    other_pairs = {(edge["feature"], edge["file"]) for edge in other["edges"]} if other is not None else None
    changed_pairs = set() if other_pairs is None else {
        (feature_lookup[edge["feature"]], group_for_file[edge["file"]])
        for edge in snapshot["edges"] if (edge["feature"], edge["file"]) not in other_pairs
    }

    for (feature_index, group_index), count in sorted(pair_counts.items()):
        fy = feature_ys[feature_index]
        gy = group_y[group_index]
        start_x, end_x = feature_x + feature_w, file_x
        curve_x = (start_x + end_x) / 2
        color = FEATURE_COLORS[feature_index]
        changed = (feature_index, group_index) in changed_pairs
        stroke_width = (3 if changed else 1.4) + min(1.8, (count - 1) * 0.24)
        change_style = 'stroke-dasharray="8 4"' if changed else ""
        parts.append(
            f'<g class="diagram-wire" data-feature-index="{feature_index}" data-file-group-index="{group_index}" data-edge-count="{count}">'
            f'<path class="edge" d="M {start_x} {fy:.1f} C {curve_x:.1f} {fy:.1f}, {curve_x:.1f} {gy:.1f}, {end_x} {gy:.1f}" '
            f'fill="none" stroke="{color}" stroke-width="{stroke_width:.1f}" stroke-opacity="0.85" {change_style}/>'
        )
        if count > 1:
            parts.append(_svg_text(curve_x, (fy + gy) / 2 - 3, f"x{count}", 9, color, "700", 'text-anchor="middle"'))
        parts.append("</g>")

    if not snapshot["edges"]:
        parts.append(_svg_text(x + width / 2, 430, "No observed feature/file pairs supplied", 12, "#7f8da0", "500", 'text-anchor="middle"'))

    for feature_index, (feature, y) in enumerate(zip(data["features"], feature_ys, strict=True)):
        color = FEATURE_COLORS[feature_index]
        label = _truncate(feature["label"], 23)
        parts.append(f'<g class="diagram-feature" data-feature-index="{feature_index}"><title>{_escape(feature["label"])}</title>')
        parts.append(f'<rect x="{feature_x}" y="{y - feature_node_height / 2:.1f}" width="{feature_w}" height="{feature_node_height:g}" rx="5" fill="#152435" stroke="{color}" stroke-width="1.4"/>')
        parts.append(f'<circle cx="{feature_x + 9}" cy="{y:.1f}" r="3.2" fill="{color}"/>')
        if knot_feature_fallbacks[feature_index]:
            reserved = _marker_span(knot_feature_fallbacks[feature_index], readable)
            limit = max(5, int((feature_w - reserved - 28) / (8.25 if readable else 5.5)))
            label = _truncate(feature["label"], limit)
        if readable and not knot_feature_fallbacks[feature_index]:
            wrap_width = 28 if wide else 20
            label_width = 54 if wide else 38
            lines = textwrap.wrap(_truncate(feature["label"], label_width), width=wrap_width)
            if len(lines) > 2:
                lines = [lines[0], _truncate(" ".join(lines[1:]), wrap_width)]
            if wide and feature_node_height < 38:
                parts.append(_svg_text(feature_x + 17, y + 5, _truncate(feature["label"], 34), 16, "#edf4fb", "600"))
            else:
                first_y = y + 5 if len(lines) == 1 else y - 3
                for line_index, line in enumerate(lines):
                    parts.append(_svg_text(feature_x + 17, first_y + 18 * line_index, line, 17 if wide else 15, "#edf4fb", "600"))
        else:
            parts.append(_svg_text(feature_x + 17, y + (5 if readable else 3.6), label, 15 if readable else 10, "#edf4fb", "600"))
        parts.append("</g>")
        if knot_feature_fallbacks[feature_index]:
            marker_x = feature_x + feature_w - _marker_span(knot_feature_fallbacks[feature_index], readable) - 4
            parts.append(_svg_knot_markers(
                knot_feature_fallbacks[feature_index], knot_lookup, after, absent_paths, marker_x, y, readable,
            ))

    for group_index in visible_group_ids:
        group = file_groups[group_index]
        members = visible_group_members[group_index]
        y = group_y[group_index]
        marker_width = _marker_span(knot_file_ids[group_index], readable)
        if knot_file_ids[group_index] and len(group["members"]) == 1 and not group["key"].startswith("dir:"):
            limit = max(5, int((file_w - marker_width - 20) / (9.35 if readable else 5.2)))
            label = _file_label(members[0], limit)
        elif knot_file_ids[group_index]:
            if wide and readable:
                limit = max(12, min(32, int((file_w - marker_width - 84) / 7)))
            else:
                limit = 12
            label = f'{_truncate(group["label"], limit)} · {len(members)} file' + ("s" if len(members) != 1 else "")
        elif len(group["members"]) == 1 and not group["key"].startswith("dir:"):
            label = _file_label(members[0], 44 if wide and readable else 29)
        else:
            limit = 38 if wide and readable else 23
            label = f'{_truncate(group["label"], limit)} · {len(members)} file' + ("s" if len(members) != 1 else "")
        parts.append(f'<g class="diagram-file" data-file-group-index="{group_index}"><title>{_escape("; ".join(members))}</title>')
        parts.append(f'<rect x="{file_x}" y="{y - file_node_height / 2:.1f}" width="{file_w}" height="{file_node_height:g}" rx="5" fill="#111d2b" stroke="#60738b" stroke-width="1"/>')
        parts.append(_svg_text(file_x + 8, y + (6 if readable else 3.5), label, 16 if wide and readable else 17 if readable else 9.5, "#cfdae7", "500"))
        parts.append("</g>")
        if knot_file_ids[group_index]:
            parts.append(_svg_knot_markers(
                knot_file_ids[group_index], knot_lookup, after, set(members), file_x + file_w - marker_width - 4, y, readable,
            ))

    parts.append("</g>")
    return "".join(parts)


def render_wiring_svg(data: dict[str, Any]) -> str:
    feature_lookup = _feature_indices(data["features"])
    file_groups, grouped = _union_groups(data["before"], data["after"], data["features"])
    read_only = data["after"] is None
    panel_width = 1568 if read_only else 780
    before_panel = _render_panel(
        data["before"], "Before · observed baseline", 16, data, file_groups, feature_lookup,
        width=panel_width,
    )
    after_panel = _render_panel(
        data["after"], "After · observed final state", 16 if read_only else 804, data,
        file_groups, feature_lookup, width=panel_width if read_only else 780,
    )
    status_counts = {status: sum(knot["status"] == status for knot in data["knots"]) for status in sorted(STATUSES)}
    status_line = "Knot status: " + " · ".join(f"{status} {count}" for status, count in status_counts.items())
    parts = [
        '<svg class="comparison" xmlns="http://www.w3.org/2000/svg" width="1600" height="760" viewBox="0 0 1600 760" role="img" aria-labelledby="svg-title svg-description">',
        f'<title id="svg-title">{_escape(data["title"])} · before and after wiring map</title>',
        f'<desc id="svg-description">{_escape(data["scope"])}. Feature-to-file pairs are colored by feature. The renderer validates evidence shape and references; it does not certify code truth.</desc>',
        '<rect width="1600" height="760" rx="18" fill="#070c14"/>',
        _svg_text(24, 36, data["title"], 22, "#f2f6fb", "700"),
        _svg_text(24, 56, _truncate(data["scope"], 170), 10, "#a5b4c7", "400"),
        _svg_text(24, 75, status_line, 9, "#c2cede", "500"),
        _svg_text(22, 94, "FEATURE COLORS", 8, "#8fa2b8", "700", 'letter-spacing="1"'),
    ]
    if not read_only:
        parts.append(_svg_text(500, 75, _wiring_delta(data), 13, "#83dafa", "700"))
    for index, feature in enumerate(data["features"]):
        row, column = divmod(index, 9)
        base_x = 124 + column * 163
        y = 94 + row * 17
        color = FEATURE_COLORS[index]
        parts.append(f'<circle cx="{base_x + 4}" cy="{y - 2.5}" r="3.5" fill="{color}"/>')
        parts.append(_svg_text(base_x + 12, y, _truncate(feature["label"], 20), 8, "#d2dce8", "500"))
    parts.extend([
        before_panel,
        after_panel,
        _svg_text(22, 675, "NUMBERED KNOTS / red = baseline or unresolved; green = recorded fixed status", 11, "#a5b4c7", "700"),
    ])
    severity_order = {"high": 0, "medium": 1, "low": 2}
    top_knots = sorted(data["knots"], key=lambda knot: (severity_order[knot["severity"]], knot["id"]))[:3]
    if not top_knots:
        parts.append(_svg_text(22, 698, "No knots recorded in the manifest.", 10, "#a5b4c7"))
    else:
        for index, knot in enumerate(top_knots):
            base_x = 22 + index * 520
            badge_fill = "#278355" if knot["status"] == "fixed" else "#d94a57"
            parts.append(f'<g class="svg-knot-badge" data-knot-ids="{knot["id"]}"><title>{_escape(knot["title"] + " · " + knot["remedy"])}</title>')
            parts.append(f'<rect x="{base_x}" y="682" width="39" height="19" rx="5" fill="{badge_fill}"/>')
            parts.append(_svg_text(base_x + 19.5, 695.5, f'#{knot["id"]}', 9, "#ffffff", "700", 'text-anchor="middle"'))
            parts.append("</g>")
            status_color = "#78d9a1" if knot["status"] == "fixed" else "#f28c96"
            label = f'{_truncate(knot["title"], 43)} · {knot["severity"]} · {knot["status"]}'
            parts.append(_svg_text(base_x + 47, 695.5, label, 9, status_color, "600"))
            first_location = knot["locations"][0]
            lower = f'{first_location["path"]}:{first_location["line"]} · {_truncate(knot["remedy"], 58)}'
            parts.append(_svg_text(base_x + 2, 715, lower, 8, "#a5b4c7", "400"))

    if grouped:
        footer = "Folder and feature groups count files per snapshot. Search the HTML for full paths and evidence."
    else:
        footer = "Full paths and evidence are in untangle.html. Coverage is supplied by the manifest; this renderer does not certify code truth or completeness."
    if not read_only:
        footer += " Dashed routes contain snapshot-specific connections."
    parts.append(_svg_text(22, 748, footer, 8, "#8796a8", "400"))
    parts.append("</svg>")
    return "\n".join(parts)


def _comparison_side_svg(side: dict[str, Any], label: str, x: int, top: float, color: str) -> tuple[list[str], float]:
    parts = [_svg_text(x + 24, top + 37, label, 22, color, "700")]
    body, y = _wrapped_svg(x + 24, top + 76, side["summary"])
    parts.extend(body)
    for snippet in side["snippets"]:
        y += 14
        block_top = y
        source, y = _wrapped_svg(x + 24, y + 26, f'{snippet["path"]}:{snippet["line"]}',
                                 size=18, color="#a9bed5")
        code, code_end = _wrapped_svg(x + 24, y + 6, snippet["code"], width=72, size=16,
                                      color="#edf5ff", code=True)
        parts.append(f'<rect x="{x + 12}" y="{block_top:.1f}" width="720" height="{code_end - block_top + 12:.1f}" rx="7" fill="#0a111d"/>')
        parts.extend(source)
        parts.extend(code)
        y = code_end + 13
    return parts, y + 8


def _path_height(path: dict[str, Any], side: dict[str, Any]) -> int:
    content_heights = []
    for endpoint in ("from", "to"):
        node = path[endpoint]
        labels = len(_wrapped_svg(0, 0, node["label"], width=18, size=24)[0])
        locations = len(_wrapped_svg(0, 0, _path_location(node, side), width=28, size=15)[0])
        content_heights.append(46 + labels * 33 + locations * 24)
    values = len(_wrapped_svg(0, 0, path["value"], width=16, size=20)[0])
    return max(126, *content_heights, 56 + values * 58)


def _path_node_svg(node: dict[str, Any], side: dict[str, Any], x: int, y: float, height: int) -> list[str]:
    location = _path_location(node, side)
    text, _ = _wrapped_svg(x + 14, y + 34, node["label"], width=18, size=24)
    lines = len(_wrapped_svg(0, 0, location, width=28, size=15)[0])
    references, _ = _wrapped_svg(x + 14, y + height - 20 - (lines - 1) * 24, location, width=28, size=15, color="#a9bed5")
    return [
        f'<g><title>{_escape(location + " · " + node["label"])}</title>',
        f'<rect x="{x}" y="{y:.1f}" width="248" height="{height}" rx="10" fill="#0a111d" stroke="#647d98" stroke-width="2"/>',
        *text, *references, '</g>',
    ]


def _comparison_paths_svg(side: dict[str, Any], label: str, x: int, top: float, color: str,
                          summary_height: int, heights: list[int]) -> tuple[list[str], float]:
    parts = [_svg_text(x + 24, top + 37, label, 22, color, "700")]
    body, _ = _wrapped_svg(x + 24, top + 76, side["summary"])
    parts.extend(body)
    y = top + 76 + summary_height + 12
    for path, height in zip(side["paths"], heights, strict=True):
        heading, y = _wrapped_svg(x + 24, y + 18, path["label"], width=62, size=18, color="#b9cde0")
        parts.extend(heading)
        y += 5
        parts.extend(_path_node_svg(path["from"], side, x + 24, y, height))
        parts.extend(_path_node_svg(path["to"], side, x + 472, y, height))
        middle = y + height / 2
        parts.append(f'<path d="M {x + 282} {middle:.1f} H {x + 459}" stroke="#7cb9d6" stroke-width="3"/>')
        parts.append(f'<path d="M {x + 451} {middle - 7:.1f} L {x + 464} {middle:.1f} L {x + 451} {middle + 7:.1f}" fill="none" stroke="#7cb9d6" stroke-width="3"/>')
        transfer, _ = _wrapped_svg(x + 292, middle + 30, path["value"], width=16, size=20, color="#a9d5e9")
        parts.extend(transfer)
        y += height + 24
    return parts, y


def _direct_route(knots: list[dict[str, Any]]) -> tuple[int, str] | None:
    """Find the fixed route that removes the most intermediate owners."""
    best = None
    most_removed = 0
    for knot in knots:
        if knot["status"] != "fixed":
            continue
        before, after = (knot["comparison"][phase] for phase in ("before", "after"))
        for previous, current in zip(before.get("paths", []), after.get("paths", []), strict=True):
            removed = len(previous.get("via", []))
            if removed <= most_removed or current.get("via"):
                continue
            old_ends = tuple(before["snippets"][previous[end]["snippet"] - 1]["path"] for end in ("from", "to"))
            new_ends = tuple(after["snippets"][current[end]["snippet"] - 1]["path"] for end in ("from", "to"))
            if old_ends == new_ends:
                best = (knot["id"], previous["id"])
                most_removed = removed
    return best


def _embed_route(knot: dict[str, Any], path_id: str, y: float) -> tuple[str, float]:
    svg = render_path_comparison_svg(knot, path_id)
    height = int(re.search(r'height="(\d+)"', svg).group(1))
    scaled_height = height * 1504 / 1120
    embedded = (svg.replace('<svg ', f'<svg x="48" y="{y}" ', 1)
                .replace('width="1120"', 'width="1504"', 1)
                .replace(f'height="{height}"', f'height="{scaled_height}"', 1))
    return embedded, y + scaled_height + 24


def render_svg(data: dict[str, Any]) -> str:
    """Lead with comparable changes and retain the complete wiring and call paths."""
    focus = build_focus(data)
    diagram = prepend_focus(data, _main_diagram(data, summarize=not focus.route), focus)
    counts, rows = _function_traces(data)
    if not rows:
        return diagram
    indices = _feature_indices(data["features"])
    top = int(diagram.split('height="', 1)[1].split('"', 1)[0])
    height = top + 100 + 154 * len(rows)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" class="comparison" width="1600" height="{height}" '
        f'viewBox="0 0 1600 {height}" role="img">',
        f'<title>{_escape(data["title"])} · Wiring and function paths</title>',
        f'<rect width="1600" height="{height}" fill="#070c14"/>',
        diagram,
        _svg_text(32, top + 40, "Function paths" if data["after"] is None else f"Function paths · {counts}", 26, "#f2f6fb", "700"),
        _svg_text(32, top + 68, "Only the supplied traces are shown. Paths match by feature, file and ordered function names. Lines point to declarations.", 17, "#bbcbdc"),
    ]
    for row, trace in enumerate(rows):
        path = trace.path
        index = indices[path["feature"]]
        color = FEATURE_COLORS[index]
        label = data["features"][index]["label"]
        y = top + 108 + row * 154
        parts.append(f'<g class="function-path"><title>{_escape(label)} · {_escape(path["file"])}</title>')
        heading = f'{trace.label}  /  {_truncate(label, 42)}  /  {_file_label(path["file"], 76)}'
        parts.append(_svg_text(32, y, heading, 18, color, "700"))
        stride = 1576 / len(path["steps"])
        width = stride - 40
        for i, step in enumerate(path["steps"]):
            x = 32 + stride * i
            if i:
                parts.append(_svg_text(x - 33, y + 69, "→", 26, color))
            parts.append(f'<g><title>{_escape(step["code"])}</title>')
            parts.append(f'<rect x="{x:.1f}" y="{y + 14}" width="{width:.1f}" height="96" rx="9" fill="#111d2b" stroke="#34445b"/>')
            limit = int((width - 26) / 10)
            name = _truncate(step["name"], 2 * limit)
            for line, start in enumerate(range(0, len(name), limit)):
                parts.append(_svg_text(x + 12, y + 42 + 21 * line, name[start:start + limit], 16,
                                       extra='style="font-family:Consolas,monospace"'))
            parts.append(_svg_text(x + 12, y + 93, f'Line {step["line"]}', 15, color))
            parts.append('</g>')
        parts.append('</g>')
    return "\n".join([*parts, "</svg>"])


def _source_preview(knot: dict[str, Any]) -> tuple[list[str], int]:
    """Show an inline change without fabricating a call in the earlier snapshot."""
    title = f'#{knot["id"]} · {knot["title"]}'
    parts = ['<g class="source-preview">', _svg_text(48, 46, _truncate(title, 78), 28, "#f2f6fb", "700")]
    bottom = 0
    for phase, x, color in (("before", 48, "#ffb17e"), ("after", 808, "#54ddbf")):
        label = "BEFORE" if phase == "before" else f'AFTER / {knot["status"]}'
        parts.append(_svg_text(x, 92, label, 19, color, "700"))
        lines, y = _wrapped_svg(x, 128, knot["comparison"][phase]["summary"], width=60, size=20)
        parts.extend(lines)
        bottom = max(bottom, int(y))
    parts.append("</g>")
    return parts, bottom + 18


def _main_diagram(data: dict[str, Any], *, summarize: bool) -> str:
    """Explain supplied source changes, falling back to the wiring map for legacy evidence."""
    comparisons = _comparison_knots(data)
    if not comparisons:
        svg = render_wiring_svg(data)
        if data["after"] is not None:
            notice = _svg_text(22, 733, "No source change explanations supplied; wiring alone does not explain the refactor.", 9, "#e7be8e")
            svg = svg.replace("</svg>", notice + "\n</svg>")
        return svg
    overview = (render_wiring_svg(data)
                .replace('id="svg-title"', 'id="wiring-title"')
                .replace('id="svg-description"', 'id="wiring-description"')
                .replace('aria-labelledby="svg-title svg-description"', 'aria-labelledby="wiring-title wiring-description"'))
    displayed = comparisons[:3]
    lead = _direct_route(displayed)
    parts = []
    overview_top = 0
    route_description = ""
    if lead:
        knot_id, path_id = lead
        knot = next(record for record in displayed if record["id"] == knot_id)
        for phase in ("before", "after"):
            path = next(record for record in knot["comparison"][phase]["paths"] if record["id"] == path_id)
            owners = " → ".join(node["label"] for node in _path_nodes(path))
            route_description += f"{phase.title()}: {owners}. "
        title, y = _wrapped_svg(48, 52, data["title"], width=80, size=32, color="#f2f6fb")
        parts.extend(title)
        parts.append(_svg_text(48, y + 4, f"DIRECT ROUTE · KNOT #{knot_id}", 19, "#f4a261", "700"))
        route, bottom = _embed_route(knot, path_id, y + 24)
        parts.append(route)
        parts.append(_svg_text(48, bottom + 12, "FULL FEATURE / FILE WIRING", 20, "#dce6f2", "700"))
        overview_top = int(bottom + 34)
    elif summarize:
        before, after = ({(e["feature"], e["file"]) for e in data[phase]["edges"]}
                         for phase in ("before", "after"))
        if before == after:
            preview, overview_top = _source_preview(displayed[0])
            parts.extend(preview)
    if overview_top:
        overview = overview.replace('<svg ', f'<svg y="{overview_top}" ', 1)
    parts.extend([overview, _svg_text(48, overview_top + 805, "WHAT WAS UNTIED", 26, "#f2f6fb", "700")])
    parts.append(_svg_text(48, overview_top + 840, _wiring_delta(data), 21, "#bbcbdc"))
    parts.append(_svg_text(48, overview_top + 872, f"Showing {len(displayed)} of {len(comparisons)} source-based knot explanations; all are in untangle.html.", 17, "#95a9c0"))
    parts.append(_svg_text(48, overview_top + 907, "Wire colors identify features. Green numbered badges mean a supplied fixed status, supported by verification records.", 17, "#a9bed5"))
    parts.append(_svg_text(48, overview_top + 934, "Required: an after snapshot, passing build, and passing tests or an explicit no-tests record. The renderer does not run them.", 17, "#a9bed5"))
    y = overview_top + 985
    for knot in displayed:
        comparison = knot["comparison"]
        status_color = "#7be3af" if knot["status"] == "fixed" else "#ff929a"
        parts.append(_svg_text(48, y, f'KNOT #{knot["id"]} / {knot["category"]} / {knot["status"]}', 18, status_color, "700"))
        heading, y = _wrapped_svg(48, y + 38, knot["title"], width=91, size=28, color="#f2f6fb")
        parts.extend(heading)
        if "paths" in comparison["before"]:
            parts.append(_svg_text(48, y + 4, "DATA FLOW / arrows label what crosses each source boundary; these are not module dependency edges.", 17, "#95a9c0"))
            y += 35
        top = y + 8
        after_color = status_color
        route_ids = [path["id"] for index, path in enumerate(comparison["before"].get("paths", []))
                     if path.get("via") or comparison["after"]["paths"][index].get("via")]
        for path_id in route_ids:
            if (knot["id"], path_id) == lead:
                parts.append(_svg_text(48, top + 14, "See the direct route at the top for the source handoffs.", 19, "#a9bed5"))
                top += 34
            else:
                route, top = _embed_route(knot, path_id, top)
                parts.append(route)
        card_sides = {phase: {**comparison[phase], "paths": [path for path in comparison[phase].get("paths", []) if path["id"] not in route_ids]}
                      for phase in ("before", "after")}
        if "paths" in comparison["before"]:
            summary_height = 30 * max(len(_wrapped_svg(0, 0, comparison[phase]["summary"])[0]) for phase in ("before", "after"))
            heights = [max(_path_height(before, card_sides["before"]), _path_height(after, card_sides["after"])) for before, after in zip(card_sides["before"]["paths"], card_sides["after"]["paths"], strict=True)]
            before_parts, before_end = _comparison_paths_svg(card_sides["before"], "BEFORE / observed baseline", 48, top, "#ff929a", summary_height, heights)
            after_parts, after_end = _comparison_paths_svg(card_sides["after"], f'AFTER / {knot["status"]}', 808, top, after_color, summary_height, heights)
        else:
            before_parts, before_end = _comparison_side_svg(comparison["before"], "BEFORE / observed baseline", 48, top, "#ff929a")
            after_parts, after_end = _comparison_side_svg(comparison["after"], f'AFTER / {knot["status"]}', 808, top, after_color)
        bottom = max(before_end, after_end)
        for x, side in ((48, before_parts), (808, after_parts)):
            parts.append(f'<rect x="{x}" y="{top:.1f}" width="744" height="{bottom - top:.1f}" rx="12" fill="#111e2e" stroke="#334960"/>')
            parts.extend(side)
        y = bottom + 36
        for label, value in (("WHY THIS HELPS", comparison["benefit"]), ("WHAT STAYED THE SAME", comparison["preserved"])):
            parts.append(_svg_text(48, y, label, 17, "#77cce6", "700"))
            body, y = _wrapped_svg(48, y + 31, value, width=132, size=21)
            parts.extend(body)
            y += 18
        checks = dict.fromkeys(f'{entry["kind"]}: {entry["result"]}' for entry in knot["verification"])
        check_label = "Recorded checks supporting fixed status: " if knot["status"] == "fixed" else "Recorded checks: "
        body, y = _wrapped_svg(48, y, check_label + ("; ".join(checks) or "none supplied"), width=139, size=18, color="#abc1d6")
        parts.extend(body)
        y += 47
    parts.append(_svg_text(48, y, "Paths and excerpts are supplied evidence. Inspect full source excerpts, revisions and verification records in untangle.html.", 17, "#95a9c0"))
    height = int(y + 35)
    return "\n".join([
        f'<svg class="comparison change-comparison" xmlns="http://www.w3.org/2000/svg" width="1600" height="{height}" viewBox="0 0 1600 {height}" role="img" aria-labelledby="svg-title svg-description">',
        f'<title id="svg-title">{_escape(data["title"])} · source changes before and after</title>',
        f'<desc id="svg-description">{_escape(route_description)}Source-referenced paths or matched excerpts, the reason for each change, preserved behavior and recorded checks. Full source excerpts remain in the HTML.</desc>',
        f'<rect width="1600" height="{height}" rx="18" fill="#070c14"/>',
        *parts, '</svg>',
    ])
