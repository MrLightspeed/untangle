"""Shared positioning, text and grouping rules for both views."""

from __future__ import annotations

import html
import textwrap
from collections import defaultdict
from typing import Any


FEATURE_COLORS = (
    "#4cc9f0", "#f4a261", "#a78bfa", "#34d399", "#f472b6", "#facc15",
    "#60a5fa", "#fb7185", "#2dd4bf", "#c084fc", "#a3e635", "#f97316",
    "#38bdf8", "#e879f9", "#4ade80", "#fda4af", "#818cf8", "#fbbf24",
)


def _escape(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _truncate(value: str, limit: int) -> str:
    flat = " ".join(value.split())
    if len(flat) <= limit:
        return flat
    return flat[: max(0, limit - 1)].rstrip() + "…"


def _file_label(path: str, limit: int) -> str:
    if len(path) <= limit:
        return path
    # Long sibling paths can share a truncated directory prefix. Show the
    # filename first; the node title and inventory retain the exact full path.
    return _truncate(path.rsplit("/", 1)[-1], limit)


def _feature_indices(features: list[dict[str, str]]) -> dict[str, int]:
    return {feature["id"]: index for index, feature in enumerate(features)}


def _union_groups(before: dict[str, Any], after: dict[str, Any] | None) -> tuple[list[dict[str, Any]], bool]:
    """Choose one shared file/folder grouping and order for both panels."""
    ordered: list[str] = []
    seen: set[str] = set()
    for snapshot in (before, after):
        if snapshot is None:
            continue
        for path in snapshot["files"]:
            if path not in seen:
                seen.add(path)
                ordered.append(path)
    grouped = len(ordered) > 18
    if not grouped:
        return ([{"key": path, "label": path, "members": [path]} for path in ordered], False)

    by_parent: dict[str, list[str]] = defaultdict(list)
    for path in ordered:
        parent = path.rpartition("/")[0] or "(repository root)"
        by_parent[parent].append(path)
    directory_keys = list(by_parent)
    if len(directory_keys) > 18:
        by_top: dict[str, list[str]] = defaultdict(list)
        for path in ordered:
            parts = path.split("/")
            key = parts[0] if len(parts) > 1 else "(repository root)"
            by_top[key].append(path)
        directory_keys = list(by_top)
        by_parent = by_top
        suffix = "/…" if any("/" in path for path in ordered) else ""
        labels = {key: ("repository root" if key == "(repository root)" else key + suffix) for key in directory_keys}
    else:
        labels = {key: ("repository root" if key == "(repository root)" else key + "/") for key in directory_keys}

    if len(directory_keys) > 18:
        keep = directory_keys[:17]
        overflow = directory_keys[17:]
        groups = [{"key": "dir:" + key, "label": labels[key], "members": by_parent[key]} for key in keep]
        overflow_members = [path for key in overflow for path in by_parent[key]]
        groups.append({
            "key": "other-directories",
            "label": f"Other directories ({len(overflow)} dirs)",
            "members": overflow_members,
        })
    else:
        groups = [{"key": "dir:" + key, "label": labels[key], "members": by_parent[key]} for key in directory_keys]
    return groups, True


def _positions(count: int, top: float, bottom: float) -> list[float]:
    if count <= 0:
        return []
    if count == 1:
        return [(top + bottom) / 2]
    step = (bottom - top) / (count - 1)
    return [top + step * index for index in range(count)]


def _svg_text(x: float, y: float, value: str, size: float = 12, color: str = "#dce6f2", weight: str = "400", extra: str = "") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="Arial, sans-serif" font-size="{size:g}" '
            f'font-weight="{weight}" fill="{color}" {extra}>{_escape(value)}</text>')


def _comparison_knots(data: dict[str, Any]) -> list[dict[str, Any]]:
    priority = {"high": 0, "medium": 1, "low": 2}
    return sorted((knot for knot in data["knots"] if "comparison" in knot),
                  key=lambda knot: (priority[knot["severity"]], knot["id"]))


def _wiring_delta(data: dict[str, Any]) -> str:
    if data["after"] is None:
        return "After not run; no completed change is inferred."
    before = {(edge["feature"], edge["file"]) for edge in data["before"]["edges"]}
    after = {(edge["feature"], edge["file"]) for edge in data["after"]["edges"]}
    if before == after:
        return f"Feature/file connections unchanged: {len(before)} before, {len(after)} after."
    return f"Feature/file connections: {len(before & after)} retained, {len(after - before)} added, {len(before - after)} removed."


def _wrapped_svg(x: int, y: float, value: str, *, width: int = 62, size: int = 21,
                 color: str = "#dce6f2", code: bool = False) -> tuple[list[str], float]:
    parts = []
    if code:
        value = textwrap.dedent(value)
    for source_line in value.splitlines() or [""]:
        lines = textwrap.wrap(source_line, width, replace_whitespace=False,
                              drop_whitespace=not code, expand_tabs=True) or [""]
        for line in lines:
            extra = 'style="font-family:Consolas,monospace" xml:space="preserve"' if code else ""
            parts.append(_svg_text(x, y, line, size, color, extra=extra))
            y += size + 9
    return parts, y


def _path_location(node: dict[str, Any], side: dict[str, Any]) -> str:
    source = side["snippets"][node["snippet"] - 1]
    return f'{source["path"]}:{source["line"]}'


def _path_nodes(path: dict[str, Any]) -> list[dict[str, Any]]:
    return [path["from"], *path.get("via", []), path["to"]]
