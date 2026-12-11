"""Combine explicitly supplied subsystem views without truncating their evidence."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict

from .html import render_html
from .layout import _escape
from .manifest import InputError, serialize_manifest
from .svg import render_svg


def _identity(record: dict) -> str:
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _coverage(data: dict, phase: str) -> dict:
    snapshot = data[phase]
    files = set(snapshot["files"])
    pairs = {(edge["feature"], edge["file"]) for edge in snapshot["edges"]}
    citations = {(record["path"], record["line"]) for edge in snapshot["edges"]
                 for record in edge["evidence"]}
    result = {"files": files, "pairs": pairs, "citations": citations}
    if "function_paths" in snapshot:
        function_paths = {
            (path["feature"], path["file"], tuple(
                (step["name"], step["line"], step["code"]) for step in path["steps"]
            ))
            for path in snapshot["function_paths"]
        }
        result["function_paths"] = function_paths
        result["function_path_steps"] = {
            (path_identity, index)
            for path_identity in function_paths
            for index in range(len(path_identity[2]))
        }
    return result


def _totals(sets: dict) -> dict:
    connected = {path for _, path in sets["pairs"]}
    return {**{key: len(values) for key, values in sets.items()},
            "files_without_edges": len(sets["files"] - connected)}


def collect_views(views: list[dict], checked: set[str]) -> dict:
    """Require stable IDs, count overlaps once and retain each view's own limits."""
    features, knots = {}, {}
    union = {phase: defaultdict(set) for phase in ("before", "after")}
    revisions = {phase: snapshot["revision"] for phase in union if (snapshot := views[0][phase])}
    entries = []
    seen = set()
    for index, data in enumerate(views, 1):
        digest = _identity(data)
        if digest in seen:
            raise InputError(f"subsystem {index} repeats an identical manifest")
        seen.add(digest)
        for feature in data["features"]:
            if features.setdefault(feature["id"], feature["label"]) != feature["label"]:
                raise InputError(f"subsystem {index} has a conflicting feature label for {feature['id']}")
        for knot in data["knots"]:
            if knots.setdefault(knot["id"], knot) != knot:
                raise InputError(f"subsystem {index} has conflicting evidence for knot #{knot['id']}")
        phases = {}
        for phase in union:
            snapshot = data[phase]
            if (snapshot and snapshot["revision"]) != revisions.get(phase):
                raise InputError(f"subsystem {index} has a different {phase} revision or phase presence")
            if snapshot:
                sets = _coverage(data, phase)
                for key, members in sets.items():
                    union[phase][key].update(members)
                phases[phase] = {**_totals(sets), "coverage": snapshot["coverage"]}
        entries.append({
            "name": f"view-{index:03d}", "title": data["title"], "scope": data["scope"],
            "evidence_sha256": digest, "phases": phases,
            "feature_ids": [feature["id"] for feature in data["features"]],
            "knot_ids": [knot["id"] for knot in data["knots"]],
        })
    return {
        "schema_version": 1, "views": entries, "features": len(features), "knots": len(knots),
        "phases": {phase: {**_totals(union[phase]), "revision": revision,
                           "references_checked": phase in checked} for phase, revision in revisions.items()},
    }


def _counts(counts: dict) -> str:
    value = (f'{counts["files"]} files · {counts["pairs"]} feature/file pairs · '
             f'{counts["citations"]} distinct edge citations · '
             f'{counts["files_without_edges"]} files without edges')
    if "function_paths" in counts:
        value += f' · {counts["function_paths"]} function paths / {counts["function_path_steps"]} steps'
    return value


def render_overview(index: dict) -> str:
    sections = []
    for view in index["views"]:
        name = view["name"]
        phases = "".join(f'<p><b>{phase.title()}</b> · {_counts(counts)}<br>{_escape(counts["coverage"])}</p>'
                         for phase, counts in view["phases"].items())
        knots = ", ".join(f"#{key}" for key in view["knot_ids"]) or "none"
        sections.append(
            f'<section id="{name}"><h2><a href="{name}.html">{_escape(view["title"])}</a></h2>'
            f'<p>{_escape(view["scope"])}</p>{phases}'
            f'<p>{len(view["feature_ids"])} features · Knots {_escape(knots)}</p>'
            f'<a href="{name}.svg">Diagram</a> · <a href="{name}.json">Evidence</a>'
            f'<p><small>Evidence SHA-256 · {view["evidence_sha256"]}</small></p></section>'
        )
    totals = "".join(
        f'<p><b>{phase.title()}</b> · {_counts(counts)}<br>Declared revision {_escape(counts["revision"])} · '
        f'{"References checked" if counts["references_checked"] else "Schema only"}</p>'
        for phase, counts in index["phases"].items()
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Repository overview · Untangle</title><style>
body{{font:16px/1.55 system-ui;background:#070c14;color:#ecf4fb;margin:0 auto;max-width:68rem;padding:4vw;overflow-wrap:anywhere}}
h1,h2{{line-height:1.2}}a{{color:#83dafa}}a:focus-visible{{outline:3px solid #83dafa}}
section{{border-top:1px solid #35465d;margin-top:2em}}small{{color:#b6c7db}}
</style></head><body><main><h1>Repository overview</h1>
<p>{len(sections)} subsystems · {index["features"]} unique features · {index["knots"]} unique knots</p>
{totals}<p>Totals count overlaps once across supplied views. Coverage limits come from each author.
Reference checks do not establish revision identity or inventory completeness.</p>
<a href="overview.json">Coverage index</a>{"".join(sections)}</main></body></html>
"""


def overview_artifacts(views: list[dict], index: dict, checked: set[str]) -> dict[str, str]:
    artifacts = {"untangle.html": render_overview(index),
                 "overview.json": json.dumps(index, ensure_ascii=False, indent=2) + "\n"}
    for view, data in zip(index["views"], views, strict=True):
        name = view["name"]
        svg = render_svg(data)
        page = render_html(data, svg, checked=checked)
        back = f'<nav><a href="untangle.html#{name}">Back to repository overview</a></nav>'
        artifacts[name + ".html"] = page.replace("<main>", "<main>" + back, 1)
        artifacts[name + ".svg"] = svg + "\n"
        artifacts[name + ".json"] = serialize_manifest(data)
    return artifacts
