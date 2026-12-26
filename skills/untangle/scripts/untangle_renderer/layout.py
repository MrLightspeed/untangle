"""Shared positioning, text and grouping rules for both views."""

from __future__ import annotations

import html
import textwrap
from collections import defaultdict
from typing import Any, NamedTuple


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


def _feature_subgroups(
    group: dict[str, Any],
    memberships: dict[str, tuple[str, ...]],
    feature_labels: dict[str, str],
    feature_order: dict[str, int],
    limit: int,
) -> list[dict[str, Any]] | None:
    """Split a large directory by its files' shared feature membership."""
    signatures: dict[tuple[str, ...], list[str]] = {}
    for path in group["members"]:
        signatures.setdefault(memberships.get(path, ()), []).append(path)
    if len(signatures) < 2 or limit < 2:
        return None

    parent = group["label"]
    if len(signatures) <= limit:
        result = []
        for signature, members in signatures.items():
            labels = [feature_labels[item] for item in signature]
            detail = " + ".join(labels) if labels else "Unconnected"
            if len(labels) > 1:
                detail = "Shared · " + detail
            result.append({
                "key": f'{group["key"]}:features:{"+".join(signature) or "unconnected"}',
                "label": f"{parent} · {detail}",
                "members": members,
            })
        return result

    # If exact membership signatures would create too many nodes, bucket each
    # file by its first declared feature and retain a visible shared marker.
    categories: dict[tuple[str, bool] | None, list[str]] = {}
    for path in group["members"]:
        signature = memberships.get(path, ())
        category = (signature[0], len(signature) > 1) if signature else None
        categories.setdefault(category, []).append(path)
    if len(categories) <= limit:
        selected = list(categories)
        overflow: list[str] = []
    else:
        ranked = sorted(
            categories,
            key=lambda item: (
                -len(categories[item]),
                feature_order.get(item[0], len(feature_order)) if item else len(feature_order),
            ),
        )
        selected = ranked[: limit - 1]
        overflow = [path for category in ranked[limit - 1 :] for path in categories[category]]

    result = []
    for category in selected:
        if category is None:
            detail = "Unconnected"
        else:
            feature, shared = category
            detail = feature_labels[feature]
            if shared:
                detail = "Shared · " + detail
        result.append({
            "key": f'{group["key"]}:feature:{category}',
            "label": f"{parent} · {detail}",
            "members": categories[category],
        })
    if overflow:
        result.append({
            "key": f'{group["key"]}:feature:other',
            "label": f"{parent} · Other feature groups",
            "members": overflow,
        })
    return result


def _union_groups(
    before: dict[str, Any],
    after: dict[str, Any] | None,
    features: list[dict[str, str]] | None = None,
) -> tuple[list[dict[str, Any]], bool]:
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

    if features and len(groups) < 18:
        feature_ids = [feature["id"] for feature in features]
        feature_labels = {feature["id"]: feature["label"] for feature in features}
        feature_order = {feature_id: index for index, feature_id in enumerate(feature_ids)}
        membership_sets: dict[str, set[str]] = {path: set() for path in ordered}
        for snapshot in (before, after):
            if snapshot is None:
                continue
            for edge in snapshot["edges"]:
                membership_sets[edge["file"]].add(edge["feature"])
        memberships = {
            path: tuple(feature_id for feature_id in feature_ids if feature_id in membership_sets[path])
            for path in ordered
        }
        # Split the biggest useful directories first, while retaining one
        # shared grouping for both snapshots and the 18-node display limit.
        for original in sorted(groups, key=lambda item: -len(item["members"])):
            if len(original["members"]) <= 18 or len(groups) >= 18:
                continue
            limit = 18 - len(groups) + 1
            subgroups = _feature_subgroups(original, memberships, feature_labels, feature_order, limit)
            if subgroups:
                index = groups.index(original)
                groups[index:index + 1] = subgroups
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


class _Trace(NamedTuple):
    phase: str
    path: dict[str, Any]
    label: str
    shared_names: tuple[str, ...]


def _function_traces(data: dict[str, Any]) -> tuple[str, list[_Trace]]:
    """Compare supplied name sequences. Declaration lines can move between revisions."""
    before, after = (
        {(path["feature"], path["file"], tuple(step["name"] for step in path["steps"])): path
         for path in (data[phase] or {}).get("function_paths", [])}
        for phase in ("before", "after")
    )
    shared = before.keys() & after.keys()
    counts = f"{len(before)} before · {len(after)} after"
    if before and after:
        counts = (f"{len(before) - len(shared)} before only · "
                  f"{len(after) - len(shared)} after only · {len(shared)} in both")

    rows = []
    for phase, paths in (("before", before), ("after", after)):
        for key, path in paths.items():
            label = phase.title()
            if before and after:
                label += " · in both" if key in shared else " only"
            rows.append(_Trace(phase, path, label, key[2] if key in shared else ()))
    # Keep each feature and file together without pairing unrelated paths by position.
    indices = _feature_indices(data["features"])
    rows.sort(key=lambda row: (indices[row.path["feature"]], row.path["file"], row.shared_names))
    return counts, rows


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
