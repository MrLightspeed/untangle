"""Show measured scope and a change in the supplied call paths before the file map."""

from __future__ import annotations

import textwrap
from collections import defaultdict
from typing import Any, NamedTuple

from .layout import _escape, _file_label, _svg_text, _truncate, _wiring_delta

_BEFORE = "#ffb17e"
_AFTER = "#54ddbf"
_INK = "#f3f7fc"
_MUTED = "#adbed3"


class _Route(NamedTuple):
    file: str
    caller: str
    helper: str
    via_after: bool
    destinations: tuple[str, ...]


def _by_endpoints(snapshot: dict[str, Any]) -> dict[tuple[str, ...], list]:
    paths = defaultdict(list)
    for path in snapshot.get("function_paths", []):
        steps = path["steps"]
        key = (path["feature"], path["file"], steps[0]["name"], steps[-1]["name"])
        paths[key].append(steps)
    return paths


def _changed_route(data: dict[str, Any]) -> _Route | None:
    """Pair unique endpoints, never positional rows or an absent trace."""
    before, after = (_by_endpoints(data[phase]) for phase in ("before", "after"))
    groups = defaultdict(dict)
    ambiguous = set()
    for key, previous in before.items():
        current = after.get(key, [])
        if len(previous) != 1 or len(current) != 1:
            continue
        left, right = previous[0], current[0]
        if {len(left), len(right)} != {2, 3}:
            continue
        _, file, caller, target = key
        middle = (left if len(left) == 3 else right)[1]
        helper = middle["name"]
        if len({caller, helper, target}) != 3:
            continue
        # A caller can serve multiple features. Group only identical declarations
        # within each phase, counting a shared destination once.
        group = (file, caller, helper, len(right) == 3, left[0]["line"], right[0]["line"], middle["line"])
        declarations = (left[-1]["line"], right[-1]["line"])
        if groups[group].setdefault(target, declarations) != declarations:
            ambiguous.add(group)
    candidates = [group for group in groups if group not in ambiguous]
    if not candidates:
        return None
    group = max(candidates, key=lambda key: len(groups[key]))
    file, caller, helper, via_after, *_ = group
    return _Route(file, caller, helper, via_after, tuple(groups[group]))


def _metric_label(label: str) -> str:
    """A static export cannot rely on tooltips to distinguish count scopes."""
    label = " ".join(label.split())
    if len(label) <= 26 and all(ord(c) < 256 for c in label):
        return _svg_text(20, 33, label, 18, _INK, "700", 'style="font-family:Consolas,monospace"')
    # At most 40 characters. Keep the entire label, including unbroken identifiers.
    width = 24 if label.isascii() else 20
    split = label.rfind(" ", max(0, len(label) - width), width + 1)
    if split < 1 or len(label) <= width:
        split = width
    lines = (label[:split], label[split:].lstrip())
    return "".join(_svg_text(20, 21 + 20 * i, line, 15, _INK, "700",
                             'style="font-family:Consolas,monospace"')
                   for i, line in enumerate(lines) if line)


def _metric(item: dict[str, Any], x: int, y: int) -> str:
    before, after = item["before"], item["after"]
    delta = after - before
    change = f"{delta:+,}".replace("-", "\u2212") if delta else "Unchanged"
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" class="measure" x="{x}" y="{y}" width="488" height="140" viewBox="0 0 488 140" role="img">',
        f'<title>{_escape(item["label"])} · {before:,} → {after:,} · {_escape(item["method"])}</title>',
        '<rect width="488" height="140" rx="12" fill="#0e1b2a" stroke="#2b4057"/>',
        _metric_label(item["label"]),
        _svg_text(468, 33, change, 18, _MUTED, "700", 'text-anchor="end"'),
    ]
    for label, value, top, color in (("Before", before, 58, _BEFORE), ("After", after, 101, _AFTER)):
        width = 216 * value / max(before, after, 1)
        parts.extend([
            _svg_text(20, top + 15, label, 17, color, "700"),
            f'<rect x="99" y="{top}" width="216" height="15" rx="3" fill="#24374a"/>',
            f'<rect class="value-bar" x="99" y="{top}" width="{width:.4f}" height="15" rx="3" fill="{color}"/>',
            _svg_text(468, top + 16, f"{value:,}", 21, _INK, "700", 'text-anchor="end"'),
        ])
    return "".join([*parts, "</svg>"])


def _node(x: int, mid: int, width: int, name: str, *, accent: str = "") -> str:
    """Keep full identifiers in the title and break visible names near separators."""
    limit = (width - 18) // 10
    words = " ".join(name.split())
    lines = textwrap.wrap(words.replace("_", "_ "), limit, break_on_hyphens=False)
    lines = [line.replace("_ ", "_") for line in lines]
    if len(lines) > 2:
        lines = [_truncate(words, limit), "…" + words[-(limit - 1):]]
    fill = "#102435" if accent else "#172638"
    parts = [f'<g><title>{_escape(name)}</title>',
             f'<rect x="{x}" y="{mid - 27}" width="{width}" height="54" rx="7" '
             f'fill="{fill}" stroke="{accent or "#405671"}"/>']
    for i, line in enumerate(lines):
        parts.append(_svg_text(x + width / 2, mid + 6 + i * 19 - (len(lines) - 1) * 9.5,
                               line, 16, accent or _INK, "700" if accent else "400",
                               'style="font-family:Consolas,monospace" text-anchor="middle"'))
    return "".join([*parts, "</g>"])


def _arrow(x1: int, x2: int, y1: int, y2: int, color: str, *, direct: bool) -> str:
    kind = "direct-call" if direct else "helper-call"
    bend = (x2 - x1) * .48
    return (f'<path class="{kind}" d="M{x1},{y1} C{x1 + bend},{y1} {x2 - bend},{y2} {x2 - 9},{y2}" '
            f'fill="none" stroke="{color}" stroke-width="{3 if direct else 2}"/>'
            f'<path d="M{x2 - 12},{y2 - 5}l10,5 -10,5z" fill="{color}"/>')


def _call_view(route: _Route, after: bool, height: int, y: int) -> str:
    phase, color = ("After", _AFTER) if after else ("Before", _BEFORE)
    via = after == route.via_after
    shown = route.destinations[:5]
    count = 1 if via else len(shown)
    heading = f"{count} direct target{'s' if count != 1 else ''}"
    mid = 102 + 34 * (len(shown) - 1)
    route_text = " → ".join([route.caller, *([route.helper] if via else []), ", ".join(shown)])
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" class="call-view" x="{808 if after else 48}" y="{y}" width="744" height="{height}" '
        f'viewBox="0 0 744 {height}" role="img"><title>{phase} · {_escape(route_text)}</title>',
        f'<rect width="744" height="{height}" rx="12" fill="#0e1b2a" stroke="#2b4057"/>',
        _svg_text(22, 40, phase.upper(), 18, color, "700"),
        _svg_text(720, 40, heading, 23, _INK, "700", 'text-anchor="end"'),
        '<path d="M22 58H722" stroke="#2b4057"/>',
        _node(18, mid, 192, route.caller),
    ]
    if via:
        parts.extend([_arrow(210, 254, mid, mid, color, direct=True),
                      _node(254, mid, 192, route.helper, accent=color)])
    for i, name in enumerate(shown):
        row = 102 + i * 68
        parts.append(_arrow(446 if via else 210, 493, mid, row,
                            "#8ea7c0" if via else color, direct=not via))
        parts.append(_node(493, row, 232, name))
    return "".join([*parts, "</svg>"])


class Focus(NamedTuple):
    measures: list[str]
    diagrams: list[str]
    route: _Route | None
    caption: str
    height: int


def build_focus(data: dict[str, Any]) -> Focus:
    measures = [_metric(item, 48 + i * 508, 88) for i, item in enumerate(data.get("measures", []))]
    route = _changed_route(data) if data["after"] else None
    top = 252 if measures else 88
    if not route:
        return Focus(measures, [], None, "", top)
    total = len(route.destinations)
    count = min(5, total)
    height = 82 + count * 68
    scope = f"{count} of {total}" if count < total else str(count)
    caption = f"{_file_label(route.file, 48)} · {scope} matched destination{'s' if count > 1 else ''} in the supplied paths"
    return Focus(measures, [_call_view(route, phase, height, top + 38) for phase in (False, True)],
                 route, caption, top + height + 64)


def prepend_focus(data: dict[str, Any], diagram: str, focus: Focus) -> str:
    """Retain the full-size original diagram below a compact comparison."""
    if not (focus.measures or focus.diagrams):
        return diagram
    offset = focus.height + 46
    height = offset + int(diagram.split('height="', 1)[1].split('"', 1)[0])
    top = [
        f'<svg class="comparison" xmlns="http://www.w3.org/2000/svg" width="1600" height="{height}" viewBox="0 0 1600 {height}" role="img">',
        f'<title>{_escape(data["title"])} · Change summary</title>',
        f'<rect width="1600" height="{height}" fill="#070c14"/>',
        _svg_text(48, 44, _truncate(data["title"], 78), 30, _INK, "700"),
    ]
    if focus.measures:
        top.append(_svg_text(48, 71, "Counts supplied by the author · Methods in the companion HTML map", 17, _MUTED))
        top.extend(focus.measures)
    if focus.route:
        top.append(_svg_text(48, 268 if focus.measures else 104, focus.caption, 20, _MUTED))
        top.extend(focus.diagrams)
    top.append(_svg_text(48, focus.height + 10, _wiring_delta(data), 21, _MUTED, "700"))
    top.append(diagram.replace("<svg ", f'<svg y="{offset}" ', 1))
    return "\n".join([*top, "</svg>"])
