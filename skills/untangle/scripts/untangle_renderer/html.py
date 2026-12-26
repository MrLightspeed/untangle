"""Render the self-contained interactive map and source evidence."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .focus import build_focus
from .layout import (
    FEATURE_COLORS, _Trace, _comparison_knots, _escape, _feature_indices, _function_traces,
    _path_nodes, _truncate, _union_groups, _wiring_delta,
)
from .manifest import SEVERITIES, STATUSES
from .routes import render_path_comparison_svg
from .svg import render_wiring_svg


def _paths_html(side: dict[str, Any]) -> str:
    paths = []
    for path in side.get("paths", []):
        nodes = []
        for node in _path_nodes(path):
            source = side["snippets"][node["snippet"] - 1]
            nodes.append(f'<div class="flow-node"><strong>{_escape(node["label"])}</strong><code>{_escape(source["path"])}:{source["line"]}</code></div>')
        transfer = f'<div class="flow-transfer"><span aria-hidden="true">→</span><small>{_escape(path["value"])}</small></div>'
        chain_class = " chained" if path.get("via") else ""
        paths.append(f'<div class="flow-path"><h5>{_escape(path["label"])}</h5><div class="flow-route{chain_class}">{transfer.join(nodes)}</div></div>')
    return "".join(paths)


def _focus_html(data: dict[str, Any], changed: set[tuple[str, str]]) -> str:
    """Keep the scope visible but let changed calls and paired counts lead."""
    if data["after"] is None:
        return ""
    focus = build_focus(data)
    comparisons = _comparison_knots(data)
    if not (focus.measures or focus.route or (comparisons and not changed)):
        return ""
    chunks = ['<section id="refactor-focus" aria-label="Before and after summary">']
    if focus.measures:
        methods = "".join(f'<li><b>{_escape(m["label"])}</b> · {_escape(m["method"])}</li>'
                          for m in data["measures"])
        chunks.append(f'<div class="measure-row">{"".join(focus.measures)}</div>'
                      '<details class="measure-notes"><summary>How the counts were measured</summary>'
                      f'<ul>{methods}</ul>Each pair shares a scale. Counts come from the report author. '
                      'Source checks do not recalculate them.</details>')
    route = focus.route
    if route:
        count = len(route.destinations)
        action = "now goes through" if route.via_after else "previously went through"
        heading = f"One destination {action} a helper"
        if count > 1:
            heading = (f"{count} destinations now share a helper" if route.via_after
                       else f"{count} destinations now have direct calls")
        names = "".join(f'<li><code>{_escape(name)}</code></li>' for name in route.destinations[:5])
        caller, helper = _escape(route.caller), _escape(route.helper)
        target = f"{count} destination{'s' if count > 1 else ''}"
        direct = f'<code>{caller}</code> → {target}'
        via = f'<code>{caller}</code> → <strong><code>{helper}</code></strong> → {target}'
        left, right = (direct, via) if route.via_after else (via, direct)
        chunks.append(
            f'<div class="focus-heading"><h2>{heading}</h2><span>{_escape(focus.caption)} '
            '<a id="focus-traces" href="#function-paths">View call evidence</a></span></div>'
            f'<div class="call-pair">{"".join(focus.diagrams)}</div>'
            '<div class="compact-calls">'
            f'<div><b>Before</b> {left}</div><div><b>After</b> {right}</div>'
            f'<ul aria-label="Matched destinations">{names}</ul></div>'
        )
    chunks.append(f'<p class="focus-scope">{_escape(_wiring_delta(data))}</p>')
    if comparisons and not changed:
        chunks.append('<div class="decision-list">')
        for knot in comparisons[:3]:
            row = knot["comparison"]
            chunks.append(
                f'<div class="decision" data-change="{knot["id"]}">'
                f'<a href="#change-{knot["id"]}">#{knot["id"]} {_escape(knot["title"])}</a>'
                f'<div><b>Before</b> {_escape(row["before"]["summary"])}</div>'
                f'<div><b>After</b> {_escape(row["after"]["summary"])}</div></div>'
            )
        chunks.append("</div>")
    return "".join([*chunks, "</section>"])


def _comparison_html(data: dict[str, Any]) -> str:
    comparisons = _comparison_knots(data)
    if not comparisons:
        message = ("After not run. The map shows the baseline; no completed change is inferred." if data["after"] is None
                   else "No source change explanations supplied. Wiring alone does not explain what moved or why.")
        return f'<section class="change-intro"><h2>What changed</h2><p>{_escape(message)}</p></section>'
    chunks = ['<section class="change-intro"><h2 id="source-changes">What changed</h2>'
              '<p>Wire colors identify features and stay stable. Green numbered badges show a supplied fixed status: an after snapshot, passing build, and passing tests or an explicit no-tests record. The renderer validates those records; it does not execute the checks.</p></section>']
    for knot in comparisons:
        comparison = knot["comparison"]
        route_diagrams = "".join(render_path_comparison_svg(knot, path["id"])
                                 for index, path in enumerate(comparison["before"].get("paths", []))
                                 if path.get("via") or comparison["after"]["paths"][index].get("via"))
        if route_diagrams:
            route_diagrams = f'<div class="route-scroll" tabindex="0" role="region" aria-label="Scrollable handoffs">{route_diagrams}</div>'
        sides = []
        for phase in ("before", "after"):
            side = comparison[phase]
            snippets = "".join(
                f'<div class="source-excerpt"><p class="source-location">{_escape(snippet["path"])}:{snippet["line"]}</p>'
                f'<pre><code>{_escape(snippet["code"])}</code></pre></div>' for snippet in side["snippets"]
            )
            label = "Before / observed baseline" if phase == "before" else f'After / {knot["status"]}'
            resolved = " fixed" if phase == "after" and knot["status"] == "fixed" else ""
            if "paths" in side:
                snippets = f'<details class="change-source-details"><summary>View exact source excerpts ({len(side["snippets"])})</summary>{snippets}</details>'
            sides.append(f'<section class="change-side {phase}{resolved}"><h4>{_escape(label)}</h4><p>{_escape(side["summary"])}</p>{_paths_html(side)}{snippets}</section>')
        checks = "; ".join(dict.fromkeys(f'{entry["kind"]}: {entry["result"]}' for entry in knot["verification"])) or "none supplied"
        check_label = "Recorded checks supporting fixed status" if knot["status"] == "fixed" else "Recorded checks"
        chunks.append(
            f'<article class="change-record" data-knot-id="{knot["id"]}"><h3 id="change-{knot["id"]}">#{knot["id"]} {_escape(knot["title"])}</h3>'
            f'<p class="muted">{_escape(knot["category"])} · {_escape(knot["status"])}</p>{route_diagrams}<div class="change-sides">{"".join(sides)}</div>'
            f'<div class="change-reason"><h4>Why this helps</h4><p>{_escape(comparison["benefit"])}</p>'
            f'<h4>What stayed the same</h4><p>{_escape(comparison["preserved"])}</p><p class="muted">{check_label}: {_escape(checks)}</p></div></article>'
        )
    missing = len(data["knots"]) - len(comparisons)
    if missing:
        chunks.append(f'<p class="muted">{missing} knot(s) have no source change explanation; inspect their full evidence in the knot register.</p>')
    return "".join(chunks)


def _feature_filter_html(features: list[dict[str, str]]) -> str:
    chunks = []
    for index, feature in enumerate(features):
        color = FEATURE_COLORS[index]
        chunks.append(
            f'<span class="feature-choice"><button type="button" class="feature-filter" data-feature-index="{index}" aria-pressed="true">'
            f'<span class="feature-dot" style="--feature-color:{color}" aria-hidden="true"></span>{_escape(feature["label"])}'
            f'</button><button type="button" class="isolate" data-feature-index="{index}" '
            f'aria-label="Show only {_escape(feature["label"])}">Only</button></span>'
        )
    return "".join(chunks)


def _knot_html(knot: dict[str, Any], feature_labels: dict[str, str]) -> str:
    state_class = "resolved" if knot["status"] == "fixed" else "unresolved"
    feature_html = ", ".join(_escape(feature_labels[feature_id]) for feature_id in knot["features"])
    locations = "".join(
        f'<li><code>{_escape(location["path"])}</code><span> line {location["line"]}</span></li>'
        for location in knot["locations"]
    )
    verifications = "".join(
        "<li>"
        f'<span class="verify-kind">{_escape(entry["kind"])}</span> · <code>{_escape(entry["command"])}</code> · '
        f'<span class="verify-result result-{_escape(entry["result"])}">{_escape(entry["result"])}</span>'
        + (f'<p>{_escape(entry["note"])}</p>' if "note" in entry else "")
        + "</li>"
        for entry in knot["verification"]
    ) or '<li class="muted">No verification entries supplied.</li>'
    return (
        f'<details class="knot-record" data-knot-id="{knot["id"]}">'
        f'<summary data-severity="{knot["severity"]}" data-status="{knot["status"]}"><span class="knot-badge {state_class}">#{knot["id"]}</span>'
        f'<span class="knot-title">{_escape(knot["title"])}</span>'
        f'<span class="knot-meta">{_escape(knot["severity"])} · {_escape(knot["status"])}</span></summary>'
        '<div class="knot-body">'
        f'<p><b>Category:</b> {_escape(knot["category"])} · <b>Features:</b> {feature_html}</p>'
        f'<p><b>Evidence:</b> {_escape(knot["evidence"])}</p>'
        f'<p><b>Remedy:</b> {_escape(knot["remedy"])}</p>'
        f'<h4>Baseline locations</h4><ul>{locations}</ul>'
        f'<h4>Verification records</h4><ul>{verifications}</ul>'
        '</div></details>'
    )


def _edge_html(snapshot_name: str, snapshot: dict[str, Any], features: dict[str, dict[str, str]],
               feature_lookup: dict[str, int], changed: set[tuple[str, str]], groups: dict[str, int]) -> str:
    chunks = []
    for edge in snapshot["edges"]:
        feature = features[edge["feature"]]
        feature_index = feature_lookup[edge["feature"]]
        evidence = "".join(
            '<li><code>' + _escape(item["path"]) + f':{item["line"]}</code> '
            + f'<span class="evidence-kind">{_escape(item["kind"])}</span>'
            + f'<p>{_escape(item["note"])}</p></li>'
            for item in edge["evidence"]
        )
        delta = (edge["feature"], edge["file"]) in changed
        wire = f'{snapshot_name}-{feature_index}-{groups[edge["file"]]}'
        chunks.append(
            f'<li class="edge-record" data-feature-index="{feature_index}" data-snapshot="{snapshot_name.lower()}" data-file-path="{_escape(edge["file"])}" data-wire="{wire}" data-changed="{int(delta)}">'
            '<details><summary>'
            f'<span class="snapshot-label">{_escape(snapshot_name)}</span>'
            f'<span class="feature-chip" style="--feature-color:{FEATURE_COLORS[feature_index]}">{_escape(feature["label"])}</span>'
            '<span class="edge-arrow" aria-label="to">→</span>'
            f'<code>{_escape(edge["file"])}</code>'
            f'<span class="evidence-count">{len(edge["evidence"])} evidence</span>'
            f'</summary><ol>{evidence}</ol></details></li>'
        )
    return "".join(chunks)


def _file_inventory_html(data: dict[str, Any]) -> str:
    groups, _ = _union_groups(data["before"], data["after"], data["features"])
    group_for_file = {path: group["label"] for group in groups for path in group["members"]}
    chunks = []
    for snapshot_name in ("before", "after"):
        snapshot = data[snapshot_name]
        if snapshot is None:
            continue
        pair_counts: dict[str, int] = defaultdict(int)
        for edge in snapshot["edges"]:
            pair_counts[edge["file"]] += 1
        for path in snapshot["files"]:
            count = pair_counts[path]
            reachability = f"{count} supplied proven feature/file pair(s)" if count else "No supplied proven feature/file pair"
            chunks.append(
                f'<li class="file-record" data-snapshot="{snapshot_name}" data-file-path="{_escape(path)}">'
                f'<span class="snapshot-label">{snapshot_name.upper()}</span> <code>{_escape(path)}</code>'
                f'<p>Overview group: {_escape(group_for_file[path])} · {reachability}</p></li>'
            )
    return "".join(chunks)


def _function_paths_html(data: dict[str, Any], indices: dict[str, int], checked: set[str],
                         changed: set[tuple[str, str]], traces: list[_Trace]) -> str:
    if not traces:
        return ""
    groups = defaultdict(lambda: defaultdict(list))
    for trace in traces:
        phase, path = trace.phase, trace.path
        index = indices[path["feature"]]
        delta = (path["feature"], path["file"]) in changed
        label = data["features"][index]["label"]
        proof = "Declaration lines checked" if phase in checked else "Schema only"
        steps = "".join(
            f'<li><code>{_escape(step["name"])}</code><small>Line {step["line"]}</small></li>'
            for step in path["steps"]
        )
        lines = "".join(
            f'<li><code>{step["line"]}  {_escape(step["code"])}</code></li>'
            for step in path["steps"]
        )
        groups[path["feature"], path["file"], trace.shared_names][phase].append(
            f'<article class="function-path" data-feature-index="{index}" data-snapshot="{phase}" data-file-path="{_escape(path["file"])}" data-changed="{int(delta)}" data-shared="{int(bool(trace.shared_names))}" style="--route:{FEATURE_COLORS[index]}">'
            f'<h3>{trace.label} · {_escape(label)} · <code>{_escape(path["file"])}</code></h3>'
            f'<ol>{steps}</ol><details><summary>{proof} · View source lines</summary>'
            f'<ul>{lines}</ul></details></article>'
        )
    panels = []
    for sides in groups.values():
        columns = "".join(f'<div class="trace-column">{"".join(sides[phase])}</div>'
                          for phase in ("before", "after") if phase in sides)
        panels.append(f'<div class="trace-group">{columns}</div>')
    toggle = ""
    if {bool(trace.shared_names) for trace in traces} == {True, False}:
        toggle = '<label><input type="checkbox" id="hide-shared"> Hide paths shown in both snapshots</label>'
    return ('<section id="function-paths"><h2>Function paths</h2>'
            '<p class="muted">Arrows follow calls traced by the author. Source checks match declaration lines. '
            'Paths match by feature, file and ordered function names. A missing trace alone cannot prove a call disappeared.</p>'
            + toggle + '<p id="no-traces" hidden>No function paths match these filters.</p>' + "".join(panels) + '</section>')


def _comparison_nav(data: dict[str, Any], counts: str, traces: list[_Trace]) -> str:
    if data["after"] is None:
        return ""
    items = [f'<strong>{_escape(_wiring_delta(data))}</strong>']
    comparisons = _comparison_knots(data)
    if comparisons:
        items.append(f'<a href="#source-changes" id="jump-source">Compare source ({len(comparisons)})</a>')
    if traces:
        items.append(f'<a href="#function-paths" id="jump-paths">Function paths · {counts}</a>')
    return '<div class="comparison-nav">' + "".join(items) + '</div>'


def render_html(data: dict[str, Any], svg: str, *, checked: set[str] | None = None) -> str:
    checked = checked or set()
    feature_lookup = _feature_indices(data["features"])
    feature_by_id = {feature["id"]: feature for feature in data["features"]}
    feature_labels = {feature["id"]: feature["label"] for feature in data["features"]}
    groups, grouped = _union_groups(data["before"], data["after"], data["features"])
    group_ids = {path: i for i, group in enumerate(groups) for path in group["members"]}
    pairs = [{(edge["feature"], edge["file"]) for edge in data[phase]["edges"]}
             for phase in ("before", "after") if data[phase]]
    changed = pairs[0] ^ pairs[1] if len(pairs) == 2 else set()
    before_evidence = sum(len(edge["evidence"]) for edge in data["before"]["edges"])
    before_meta = f'<li><b>Before revision:</b> {_escape(data["before"]["revision"])}<br><b>Coverage:</b> {_escape(data["before"]["coverage"])}</li>'
    if data["after"] is None:
        after_meta = '<li><b>After:</b> not run; after is null in the evidence manifest.</li>'
        after_edges = '<li class="inventory-empty">No after snapshot was supplied, so no after edges are inferred.</li>'
    else:
        after_meta = f'<li><b>After revision:</b> {_escape(data["after"]["revision"])}<br><b>Coverage:</b> {_escape(data["after"]["coverage"])}</li>'
        after_edges = _edge_html("AFTER", data["after"], feature_by_id, feature_lookup, changed, group_ids)

    coverage = []
    for phase in ("before", "after"):
        snapshot = data[phase]
        if snapshot is None:
            coverage.append("<p><b>After</b> · No final snapshot supplied.</p>")
            continue
        verification = "Source references checked" if phase in checked else "Schema only"
        uncovered = len(snapshot["files"]) - len({edge["file"] for edge in snapshot["edges"]})
        coverage.append(
            f'<p><b>{phase.title()}</b> · {verification} · {len(snapshot["files"])} files · '
            f'{uncovered} without proven connections<br>{_escape(snapshot["coverage"])}</p>'
        )
    knot_records = "".join(_knot_html(knot, feature_labels) for knot in data["knots"])
    before_edges = _edge_html("BEFORE", data["before"], feature_by_id, feature_lookup, changed, group_ids)
    edge_count = len(data["before"]["edges"]) + (len(data["after"]["edges"]) if data["after"] else 0)
    evidence_count = before_evidence + (sum(len(edge["evidence"]) for edge in data["after"]["edges"]) if data["after"] else 0)
    knots_by_status = {status: sum(knot["status"] == status for knot in data["knots"]) for status in sorted(STATUSES)}
    status_summary = " · ".join(f"{status} {count}" for status, count in knots_by_status.items())
    grouping_note = "Large folders can split by feature. Group positions are shared. Counts reflect each snapshot." if grouped else "Files are shown individually in the overview."
    file_inventory = _file_inventory_html(data)
    change_explanations = _comparison_html(data)
    baseline = data["after"] is None
    counts, traces = _function_traces(data)
    function_diagrams = _function_paths_html(data, feature_lookup, checked, changed, traces)
    focus = _focus_html(data, changed)
    fold_wiring = bool(focus and not changed)
    if _comparison_knots(data) or function_diagrams or focus:
        svg = render_wiring_svg(data)
    svg = svg.replace('role="img"', 'role="group"', 1)
    statuses = "".join(f'<option value="{value}">{value.capitalize()}</option>' for value in sorted(STATUSES))
    severities = "".join(f'<option value="{value}">{value.capitalize()}</option>'
                         for value in ("high", "medium", "low") if value in SEVERITIES)
    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_escape(data["title"])} · Untangle wiring map</title>
<style>
:root{{--bg:#070c14;--panel:#0c1420;--panel2:#111d2b;--line:#26354a;--text:#edf3fb;--muted:#9aabc0;--accent:#72d3ef;--red:#e24d5b;--green:#50c78b}}
*{{box-sizing:border-box}}
body{{margin:0;background:radial-gradient(ellipse at 20% -10%,#142238 0,transparent 40%),var(--bg);color:var(--text);font:15px/1.5 Arial,Helvetica,sans-serif}}
main{{max-width:1640px;margin:0 auto;padding:22px clamp(16px,2vw,32px) 50px}}
a{{color:#83dafa}}
header{{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px 24px;align-items:end;margin:0 2px 8px}}
.eyebrow{{color:#77cce6;font-size:11px;font-weight:700;letter-spacing:.14em;text-transform:uppercase}}
h1{{font-size:clamp(25px,3vw,39px);line-height:1.1;margin:3px 0 0;overflow-wrap:anywhere}}
.scope{{color:#bbc8d8;max-width:1000px;margin:6px 0 0}}
.totals{{text-align:right;color:#c0cddd;font-size:12px;white-space:nowrap}}
.totals strong{{display:block;font-size:22px;color:#fff}}
.toolbar{{display:flex;align-items:flex-start;gap:14px;flex-wrap:wrap;margin:14px 0 9px}}
.search-box{{flex:1 1 340px;min-width:230px}}
label{{display:block;color:#aebdd0;font-size:12px;font-weight:700;margin-bottom:5px}}
input[type=search]{{width:100%;border:1px solid #34445b;border-radius:8px;background:#0b1320;color:#f3f7fc;padding:10px 12px;font:inherit;outline:none}}
input[type=search]:focus,button:focus-visible,summary:focus-visible{{outline:2px solid #6fd5f1;outline-offset:2px}}
details.control,details.panel{{border:1px solid var(--line);border-radius:9px;background:#0b1320}}
details.control{{flex:0 1 auto;min-width:215px;max-width:100%;padding:9px 12px}}
summary{{cursor:pointer}}
details.control>summary{{font-size:13px;font-weight:700;color:#e1e9f3}}
.feature-filters{{display:flex;flex-wrap:wrap;gap:7px;margin-top:11px;max-width:700px}}
.feature-filter{{display:inline-flex;gap:7px;align-items:center;border:1px solid #34445b;border-radius:999px;background:#101b29;color:#d9e4ef;padding:6px 9px;font:inherit;font-size:12px;cursor:pointer}}
.feature-filter[aria-pressed=false]{{opacity:.45;text-decoration:line-through}}
.feature-dot{{width:9px;height:9px;border-radius:50%;background:var(--feature-color);flex:none}}
.filter-help,.result-count{{font-size:11px;color:#94a5ba;margin:9px 0 0}}
figure{{margin:0;border:1px solid #233249;border-radius:13px;background:#090f19;padding:8px;overflow:hidden}}
figcaption{{padding:4px 8px 9px;color:#b4c6da;font-size:13px}}
figcaption summary{{color:var(--accent);margin-top:4px}}
.diagram-scroll{{overflow:auto;overscroll-behavior-inline:contain}}
.comparison{{display:block;width:100%;height:auto;max-height:calc(100vh - 290px);min-width:0;object-fit:contain}}
.edge{{transition:opacity .15s}}
.is-dim{{opacity:.16}}
.diagram-wire.is-highlight .edge{{stroke-width:4px;stroke-opacity:1;filter:drop-shadow(0 0 3px #fff)}}
.diagram-feature.is-highlight rect,.diagram-file.is-highlight rect{{stroke:#fff;stroke-width:2}}
.svg-knot-badge rect.selected-knot{{stroke:#fff;stroke-width:1.8}}
.details-panel{{margin-top:12px}}
details.panel>summary{{padding:12px 15px;font-weight:700;color:#e7eef7}}
.panel-body{{border-top:1px solid var(--line);padding:15px;display:grid;grid-template-columns:minmax(280px,.85fr) minmax(0,1.4fr);gap:18px}}
.source-coverage{{grid-column:1/-1;min-width:0;overflow-wrap:anywhere}}
.details-grid{{grid-column:1/-1;display:grid;grid-template-columns:minmax(280px,.85fr) minmax(0,1.4fr);gap:18px}}
.details-grid,.details-grid>section{{min-width:0;overflow-wrap:anywhere}}
h2{{font-size:17px;margin:0 0 7px}}
h3{{font-size:14px;margin:18px 0 8px}}
h4{{font-size:12px;margin:13px 0 3px;color:#afc0d5}}
.muted,.disclaimer{{color:#9baabe}}
.knot-list,.edge-list{{list-style:none;padding:0;margin:0;display:grid;gap:7px}}
.knot-record,.edge-record{{border:1px solid #25354a;border-radius:8px;background:#0b1320;overflow:hidden}}
.knot-record>summary,.edge-record summary{{display:flex;align-items:center;gap:9px;padding:9px 10px;list-style:none}}
summary::-webkit-details-marker{{display:none}}
.knot-record>summary::after{{content:'+';margin-left:auto;color:#8fa2b7;font-weight:700}}
.knot-record[open]>summary::after{{content:'-'}}
.knot-badge{{display:inline-flex;min-width:37px;height:25px;align-items:center;justify-content:center;border-radius:6px;background:#c93e4b;color:#fff;font-size:11px;font-weight:800;flex:none}}
.knot-badge.resolved{{background:#278355;border:1px solid #50c78b;color:#fff}}
.knot-title{{font-weight:700;overflow-wrap:anywhere}}
.knot-meta{{margin-left:auto;color:#a4b3c5;font-size:11px;white-space:nowrap}}
.knot-body{{padding:0 12px 12px;color:#d0d9e4;font-size:13px;overflow-wrap:anywhere}}
.knot-body p{{margin:8px 0}}
.knot-body ul,.edge-record ol{{padding-left:22px;margin:5px 0}}
.knot-body li,.edge-record li{{margin:6px 0}}
code{{font:12px/1.45 Consolas,'Courier New',monospace;color:#d6e6f5;overflow-wrap:anywhere}}
.snapshot-label{{color:#8496ad;font-size:10px;font-weight:800;letter-spacing:.08em;min-width:45px}}
.feature-chip{{display:inline-flex;align-items:center;gap:6px;color:#ecf4fb;font-size:12px;font-weight:600;max-width:190px;overflow-wrap:anywhere}}
.feature-chip::before{{content:'';width:8px;height:8px;border-radius:50%;background:var(--feature-color);flex:none}}
.edge-arrow{{color:#8ca0b7}}
.evidence-count{{margin-left:auto;color:#8fa1b6;font-size:10px;white-space:nowrap}}
.edge-record>details>ol{{border-top:1px solid #1e2b3d;padding:7px 12px 5px 34px;margin:0;color:#cfdae7;font-size:12px}}
.edge-record p{{margin:4px 0 10px;color:#acbacc;white-space:pre-wrap}}
.evidence-kind,.verify-kind{{color:#75cde8;font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.06em}}
.verify-result{{font-weight:700}}
.result-pass{{color:#71d29d}}.result-fail{{color:#ff8188}}.result-blocked{{color:#f4c56f}}.result-not-applicable{{color:#a9b7c9}}
.edge-record[hidden],.knot-record[hidden],.file-record[hidden],.change-record[hidden]{{display:none}}
.file-list{{list-style:none;padding:0;display:grid;gap:7px;max-height:340px;overflow:auto}}
.file-record{{border:1px solid var(--line);border-radius:8px;padding:9px 10px;overflow-wrap:anywhere}}
.file-record p{{margin:4px 0 0;color:var(--muted);font-size:12px}}
.inventory-empty{{border:1px dashed #35455a;border-radius:8px;padding:12px;color:#9baabe}}
.disclaimer{{font-size:11px;max-width:1250px;margin:16px 2px 0}}
.change-intro{{margin:25px 0 12px}}
.change-intro h2{{font-size:24px}}
.change-intro p{{color:#a9bfd4;margin:4px 0}}
.change-record{{margin:0 0 24px;padding:22px;border:1px solid #334960;border-radius:12px;background:#0c1420}}
.change-record h3{{font-size:22px;line-height:1.3;margin:0 0 6px;overflow-wrap:anywhere}}
.change-record>p{{margin:0 0 18px}}
.change-sides{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px}}
.path-comparison{{display:block;width:100%;height:auto;margin:18px 0}}
.change-side{{min-width:0;padding:18px;border:1px solid #2f4258;border-radius:9px;background:#111e2e}}
.change-side h4{{font-size:16px;margin:0 0 9px;color:#e8c29a}}
.change-side.before h4{{color:#ff929a}}.change-side.after.fixed h4{{color:#7be3af}}
.change-side>p{{margin:0 0 18px;overflow-wrap:anywhere}}
.source-excerpt{{margin-top:12px;padding:12px;background:#090f19;border-radius:6px}}
.source-location{{margin:0 0 8px;color:#a9bed5;font-size:12px;overflow-wrap:anywhere}}
.source-excerpt pre{{margin:0;overflow-x:auto}}
.source-excerpt pre code{{font:14px/1.65 Consolas,'Courier New',monospace;white-space:pre}}
.change-reason h4{{font-size:14px;color:#77cce6;margin:18px 0 4px}}
.change-reason p{{margin:0;overflow-wrap:anywhere}}
.flow-path{{margin:20px 0}}
.flow-path h5{{font-size:13px;color:#b9cde0;margin:0 0 9px}}
.flow-route{{display:grid;grid-template-columns:minmax(0,1fr) 90px minmax(0,1fr);align-items:stretch}}
.flow-route.chained{{grid-template-columns:minmax(0,1fr)}}
.flow-route.chained .flow-transfer span{{transform:rotate(90deg)}}
.flow-node{{min-width:0;padding:13px 10px;border:1px solid #647d98;border-radius:8px;background:#090f19;display:flex;flex-direction:column;justify-content:space-between;gap:14px}}
.flow-node strong{{font-size:16px;overflow-wrap:anywhere}}.flow-node code{{font-size:11px}}
.flow-transfer{{display:flex;flex-direction:column;justify-content:center;align-items:center;padding:0 5px;color:#a9d5e9;text-align:center}}
.flow-transfer span{{font-size:30px}}.flow-transfer small{{font-size:12px;overflow-wrap:anywhere;max-width:100%}}
.change-source-details{{margin-top:20px;border-top:1px solid #334960;padding-top:12px}}
.change-source-details>summary{{color:#a9d5e9;font-size:13px;font-weight:700}}
@media(max-width:760px){{.change-sides{{grid-template-columns:1fr}}.change-record{{padding:13px}}.change-side{{padding:13px}}.flow-route{{grid-template-columns:1fr}}.flow-transfer{{padding:6px}}.flow-transfer span{{transform:rotate(90deg)}}}}
@media(max-width:760px){{main{{padding:14px 10px 30px}}header{{grid-template-columns:1fr}}.totals{{text-align:left;display:flex;gap:15px;align-items:baseline}}.panel-body,.details-grid{{grid-template-columns:minmax(0,1fr)}}.comparison{{min-width:800px;max-height:none}}.edge-record summary{{flex-wrap:wrap}}.evidence-count{{margin-left:0}}}}
.coverage{{overflow-wrap:anywhere;font-size:14px;color:#c9d7e8}}
.coverage summary{{color:var(--accent);font-weight:600}}
.full-scope{{white-space:pre-wrap}}
.toolbar{{align-items:flex-start;gap:12px}}
.toolbar>label{{margin:0}}
.toolbar select,button:not(.feature-filter),.toggle{{border:1px solid #405169;border-radius:8px;background:#101b29;color:#edf4fb;padding:9px 12px;font:inherit;font-size:14px;min-height:42px;cursor:pointer}}
.toolbar select{{display:block;margin-top:5px}}
.toolbar .toggle,#reset,details.control{{margin-top:23px}}
.toolbar .toggle,.feature-choice{{display:inline-flex;align-items:center;gap:6px}}
#reset,.feature-choice .isolate{{color:var(--accent)}}
.feature-choice{{min-width:0;max-width:100%}}
.feature-filter{{min-height:42px;overflow-wrap:anywhere;text-align:left}}
.feature-filter[aria-pressed=false]{{opacity:.75}}
:focus-visible{{outline:2px solid var(--accent);outline-offset:2px}}
.knot-record>summary:focus-visible,.edge-record summary:focus-visible{{outline-offset:-3px}}
.svg-knot-badge rect{{cursor:pointer}}
.svg-knot-badge rect:focus-visible{{stroke:white;stroke-width:3}}
.svg-knot-badge text{{pointer-events:none}}
dialog{{color:#ecf4fb;background:#101b29;border:1px solid #405169;border-radius:14px;max-width:min(32rem,92vw)}}
dialog::backdrop{{background:#070c14bb}}
dialog button{{display:block;width:100%;margin-top:8px;overflow-wrap:anywhere;text-align:left}}
.scope,.totals,.change-record,.flow-node,.edge-record code{{overflow-wrap:anywhere;min-width:0}}
.totals{{white-space:normal}}
.diagram-scroll .comparison{{min-width:1050px;max-height:none}}
@media(max-width:760px){{
  .toolbar{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}}
  .toolbar select{{width:100%}}
  .toolbar .toggle,#reset,details.control{{margin-top:0}}
  .toolbar .toggle{{font-size:13px;padding:6px}}
  .search-box,details.control{{grid-column:1/-1;min-width:0}}
  .totals{{line-height:1.4;gap:6px}}
  .knot-record>summary{{flex-wrap:wrap}}
  .knot-title{{flex:1;min-width:100px}}
  .route-scroll{{overflow:auto}}.route-scroll .path-comparison{{min-width:850px}}
  .change-side,.panel-body{{padding:10px}}
  .feature-choice{{width:100%}}
  .feature-filter{{flex:1}}
}}
.comparison-nav{{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 20px;font-size:15px;color:var(--text);margin:0 0 6px}}
.comparison-nav a{{text-underline-offset:3px}}
.trace-group{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,480px),1fr));gap:0 20px}}
.trace-column{{min-width:0;container-type:inline-size}}
.trace-column:not(:has(.function-path:not([hidden]))){{display:none}}
#function-paths{{margin:22px 0}}
.function-path{{border-top:1px solid var(--line);padding:12px 0;overflow-wrap:anywhere}}
.function-path h3{{color:var(--route);margin:0}}
.function-path ol{{display:flex;list-style:none;padding:0;gap:26px}}
.function-path ol li{{position:relative;flex:1;min-width:0;padding:12px;border:1px solid var(--line);background:var(--panel2);border-radius:8px}}
.function-path small{{display:block;color:var(--muted);margin-top:5px}}
.function-path ol li+li::before{{content:"→";position:absolute;top:50%;left:-23px;transform:translateY(-50%);color:var(--route);font-size:20px}}
.function-path summary{{color:var(--accent);font-size:13px}}
.function-path ul code{{white-space:pre-wrap}}
@container (max-width:700px){{
  .function-path ol:has(li:nth-child(4)){{flex-direction:column}}
  .function-path ol:has(li:nth-child(4)) li+li::before{{content:"↓";top:-15px;left:18px}}
}}
@media(max-width:950px){{
  .function-path ol{{flex-direction:column;gap:26px}}
  .function-path ol li+li::before{{content:"↓";top:-15px;left:18px}}
}}
#refactor-focus{{margin:18px 0;overflow-wrap:anywhere}}
.measure-row,.call-pair{{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr))}}
.measure-row svg,.call-pair svg{{display:block;width:100%;height:auto;min-width:0}}
.measure-row svg{{max-width:590px}}
.measure-notes{{color:#b3c2d6;font-size:13px;margin:7px 0 12px}}
.measure-notes summary{{color:var(--accent);width:fit-content;text-decoration:underline;text-underline-offset:3px}}
.focus-heading{{display:flex;gap:6px 18px;flex-wrap:wrap;justify-content:space-between;align-items:baseline;margin:14px 0 10px}}
.focus-heading h2{{margin:0;font-size:clamp(19px,2vw,26px)}}
.focus-heading span,.focus-scope{{color:#bbccde;font-size:14px}}
.focus-heading a{{margin-left:8px;white-space:nowrap;text-underline-offset:3px}}
.call-pair{{grid-template-columns:repeat(2,minmax(0,1fr))}}
.compact-calls{{display:none}}
.focus-scope{{margin:10px 0}}
.decision{{display:grid;grid-template-columns:minmax(160px,.58fr) repeat(2,minmax(0,1fr));gap:8px 24px;border-top:1px solid var(--line);padding:13px 0;font-size:14px}}
.decision[hidden]{{display:none}}
.decision a{{font-weight:bold;text-underline-offset:3px}}
.decision b,.compact-calls b{{display:block;color:#ffb17e;text-transform:uppercase;font-size:11px;letter-spacing:.08em}}
.decision div:last-child b,.compact-calls div+div b{{color:#54ddbf}}
.change-record:has(:target){{outline:2px solid var(--accent)}}
.change-record h3{{scroll-margin:24px}}
#wiring-context>summary{{list-style:none;font-weight:700;padding:12px 0;color:var(--accent)}}
#wiring-context>summary::before{{content:"+ ";font-family:monospace}}
#wiring-context[open]>summary::before{{content:"- "}}
@media(max-width:1080px){{.call-pair{{grid-template-columns:1fr}}.call-pair svg{{max-width:800px}}}}
@media(max-width:760px){{.decision{{grid-template-columns:1fr}}}}
@media(max-width:570px){{
  .call-pair{{display:none}}
  .compact-calls{{display:grid;gap:12px;border-left:2px solid var(--accent);padding-left:14px}}
  .compact-calls code{{font-size:14px}}
  .compact-calls ul{{margin:0;padding-left:20px}}
  .compact-calls strong code{{color:#8deacb}}
}}
</style>
</head>
<body>
<main>
<header>
<div><div class="eyebrow">Untangle · evidence map</div><h1>{_escape(data["title"])}</h1><p class="scope">{_escape(_truncate(data["scope"], 260))}</p></div>
<div class="totals"><strong>{len(data["knots"])}</strong> knots · {status_summary}</div>
</header>
<details class="coverage"><summary>Scope, source checks and coverage limits</summary>
<p class="full-scope">{_escape(data["scope"])}</p>{"".join(coverage)}
<p class="muted">Source checks compare cited lines and excerpts. The evidence author identifies revisions, exclusions and unresolved paths.</p></details>
{focus}
<section class="toolbar" aria-label="Map controls">
<div class="search-box"><label for="map-search">Search knots, function paths, exact edges and source evidence</label><input type="search" id="map-search" placeholder="Feature, path, line, evidence note, knot…" autocomplete="off"><div id="result-count" class="result-count" aria-live="polite">{edge_count} edge records · {evidence_count} evidence records; totals stay unfiltered.</div></div>
<label>Knot severity<select id="severity"><option value="">All severities</option>{severities}</select></label>
<label>Knot status<select id="status"><option value="">All statuses</option>{statuses}</select></label>
<label class="toggle"><input type="checkbox" id="changes-only" {"disabled" if not changed else ""}>Changed wires only</label>
<button type="button" id="reset">Reset filters</button>
<details class="control"><summary>Filter features</summary><div class="feature-filters">{_feature_filter_html(data["features"])}</div><p class="filter-help">Toggle individual features or choose Only to isolate one feature and its wires. Search highlights matching paths and evidence, then dims unrelated visible wires. Grouped route labels show matched files over the group total. Totals stay unfiltered.</p></details>
</section>
<dialog id="knot-picker" aria-labelledby="picker-title"><h2 id="picker-title">Choose a knot</h2><div></div><form method="dialog"><button>Close</button></form></dialog>
{'<details id="wiring-context"><summary>Full wiring diagram · unchanged connections</summary>' if fold_wiring else ''}
<h2>{"Baseline wiring" if baseline else "Before and after wiring"}</h2>
<figure aria-labelledby="diagram-caption"><figcaption id="diagram-caption">{_comparison_nav(data, counts, traces)}{"No after snapshot supplied." if baseline else "Before on the left · after on the right. Scroll across to compare both snapshots."} Open a numbered badge for evidence.
<details><summary>How to read the map</summary>Colors identify features. Dashed routes include connections present in only one snapshot. Grouped routes may also contain retained connections. For knot badges, red marks unresolved knots and green marks fixed knots in the after view. Baseline badges remain red to show the earlier unresolved state. Green is supplied fixed status: an after snapshot, passing build, and passing tests or an explicit no-tests record. The renderer does not run the checks. { _escape(grouping_note) }</details></figcaption><div class="diagram-scroll" tabindex="0" role="region" aria-label="Scrollable wiring diagram">{svg}</div></figure>
{'</details>' if fold_wiring else ''}
{change_explanations}
{function_diagrams}
<details class="panel details-panel" id="details-panel"><summary>Full knot details, source evidence and exact edge inventory</summary>
<div class="panel-body"><section class="source-coverage"><h2>Source snapshots and coverage</h2><ul>{before_meta}{after_meta}</ul></section>
<section class="source-coverage"><details id="file-inventory"><summary>Complete file inventory, including files without proven feature connections</summary>
<p class="muted">Every declared file is listed by snapshot. Search includes matching filenames and files tied to matching function paths or edge evidence. Feature selection filters proven edges.</p>
<ul class="file-list">{file_inventory or '<li class="inventory-empty">No files supplied.</li>'}</ul></details></section>
<div class="details-grid">
<section><h2>Knot register</h2><p class="muted">{len(data["knots"])} supplied knots · {status_summary}. Expanding a numbered row selects that knot's full evidence.</p>
<div class="knot-list">{knot_records or '<p class="inventory-empty">No knots supplied.</p>'}</div></section>
<section><h2>Exact observed feature/file pairs</h2><p class="muted">{edge_count} pair records · {evidence_count} attached source evidence records across supplied snapshots. Grouping and filtering never remove records from this inventory.</p>
<h3>Before · {_escape(data["before"]["revision"])}</h3><ul class="edge-list">{before_edges or '<li class="inventory-empty">No before edges supplied.</li>'}</ul>
<h3>After · {_escape(data["after"]["revision"]) if data["after"] else 'not run'}</h3><ul class="edge-list">{after_edges or '<li class="inventory-empty">No after edges supplied.</li>'}</ul>
</section></div></div></details>
<p class="disclaimer">{_escape(grouping_note)} Coverage and revisions are supplied by the evidence author. This renderer checks schema shape and references; it does not discover features, prove reachability, verify source truth, or certify completeness. Paths are displayed as text, not executable links. { _escape(data["before"]["coverage"]) }</p>
</main>
<script>
{_INTERACTIONS}
</script>
</body>
</html>
'''


_INTERACTIONS = r"""(() => {
  const byId = id => document.getElementById(id);
  const all = selector => Array.from(document.querySelectorAll(selector));
  const search = byId('map-search');
  const wiringContext = byId('wiring-context');
  const decisions = all('.decision');
  const severity = byId('severity');
  const status = byId('status');
  const changes = byId('changes-only');
  const detailsPanel = byId('details-panel');
  const resultCount = byId('result-count');
  const featureButtons = all('.feature-filter');
  const activeFeatures = new Set(featureButtons.map(button => button.dataset.featureIndex));
  const edgeRows = all('.edge-record');
  const knotRows = all('.knot-record');
  const knotById = new Map(knotRows.map(row => [row.dataset.knotId, row]));
  const changeById = new Map(all('.change-record').map(row => [row.dataset.knotId, row]));
  const fileRows = all('.file-record');
  const functionPaths = all('.function-path');
  const hideShared = byId('hide-shared');
  const jumpPaths = byId('jump-paths');
  const focusTraces = byId('focus-traces');
  const jumpSource = byId('jump-source');
  const fileInventory = byId('file-inventory');
  const changedCounts = new Map();
  for (const row of edgeRows) {
    if (row.dataset.changed === '1') {
      const key = row.dataset.wire;
      changedCounts.set(key, (changedCounts.get(key) || 0) + 1);
    }
  }
  const panels = all('svg .snapshot-panel').map((panel, index) => ({
    phase: index === 0 ? 'BEFORE' : 'AFTER',
    wires: panel.querySelectorAll('.diagram-wire'),
    features: panel.querySelectorAll('.diagram-feature'),
    files: panel.querySelectorAll('.diagram-file'),
  }));

  function openKnot(id) {
    const row = knotById.get(id);
    detailsPanel.open = true;
    row.open = true;
    row.querySelector('summary').focus();
    row.scrollIntoView({block: 'center'});
  }

  function selectBadge(ids) {
    const visible = ids.filter(id => !knotById.get(id).hidden);
    if (visible.length === 1) return openKnot(visible[0]);
    const dialog = byId('knot-picker');
    const choices = dialog.querySelector('div');
    choices.replaceChildren();
    for (const id of visible) {
      const choice = document.createElement('button');
      choice.textContent = '#' + id + ' ' + knotById.get(id).querySelector('.knot-title').textContent;
      choice.addEventListener('click', () => { dialog.close(); openKnot(id); });
      choices.append(choice);
    }
    dialog.showModal();
  }

  const badges = [];
  for (const group of all('svg .svg-knot-badge[data-knot-ids]')) {
    const ids = group.dataset.knotIds.split(' ');
    const labels = group.querySelectorAll('text');
    // The overview footer has two sibling lines for each ranked badge.
    const footer = group.parentElement.matches('svg') ?
      [group.nextElementSibling, group.nextElementSibling.nextElementSibling] : [];
    group.querySelectorAll('rect').forEach((rect, index) => {
      const targets = index === 2 ? ids.slice(2) : [ids[index]];
      rect.setAttribute('role', 'button');
      rect.setAttribute('tabindex', '0');
      rect.addEventListener('click', () => selectBadge(targets));
      rect.addEventListener('keydown', event => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          selectBadge(targets);
        }
      });
      badges.push({rect, footer, label: labels[index], targets, overflow: index === 2});
    });
  }

  const edgeKey = row => JSON.stringify([
    row.dataset.snapshot, row.dataset.featureIndex, row.dataset.filePath,
  ]);
  const fileKey = row => JSON.stringify([row.dataset.snapshot, row.dataset.filePath]);
  function filterWiring(matchingFilesByWire, routeFiltering, searching) {
    for (const {phase, wires, features, files} of panels) {
      const connected = new Set();
      const matchingFeatures = new Set();
      for (const wire of wires) {
        const {featureIndex, fileGroupIndex, edgeCount} = wire.dataset;
        const key = [phase, featureIndex, fileGroupIndex].join('-');
        const changedCount = changedCounts.get(key) || 0;
        const featureVisible = activeFeatures.has(featureIndex);
        const visible = featureVisible && (!changes.checked || changedCount > 0);
        const matchedFiles = matchingFilesByWire.get(key);
        const matchedCount = matchedFiles ? matchedFiles.size : 0;
        const highlighted = routeFiltering && visible && matchedCount > 0;
        wire.style.display = visible ? '' : 'none';
        wire.classList.toggle('is-highlight', highlighted);
        wire.classList.toggle(
          'is-dim', searching && visible && !highlighted,
        );
        wire.classList.toggle(
          'is-partial', highlighted && matchedCount < Number(edgeCount),
        );
        if (highlighted || (!routeFiltering && visible)) {
          connected.add(fileGroupIndex);
        }
        if (highlighted) matchingFeatures.add(featureIndex);
        if (Number(edgeCount) > 1) {
          const label = routeFiltering
            ? (matchedCount === 0 ? '' :
              matchedCount < Number(edgeCount)
                ? matchedCount + '/' + edgeCount : 'x' + edgeCount)
            : 'x' + edgeCount;
          wire.querySelector('text').textContent = label;
        }
      }
      for (const node of features) {
        const visible = activeFeatures.has(node.dataset.featureIndex);
        const highlighted = routeFiltering && visible &&
          matchingFeatures.has(node.dataset.featureIndex);
        node.style.display = visible ? '' : 'none';
        node.classList.toggle('is-highlight', highlighted);
        node.classList.toggle(
          'is-dim', searching && visible && !highlighted,
        );
      }
      for (const node of files) {
        const highlighted = connected.has(node.dataset.fileGroupIndex);
        node.classList.toggle('is-highlight', routeFiltering && highlighted);
        node.classList.toggle('is-dim', !highlighted);
      }
    }
  }

  function applyFilters() {
    const query = search.value.trim().toLowerCase();
    const matches = row => !query || row.textContent.toLowerCase().includes(query);
    const routeFiltering = Boolean(query) ||
      activeFeatures.size !== featureButtons.length || changes.checked;
    if (wiringContext && routeFiltering) wiringContext.open = true;
    if (query || severity.value || status.value) detailsPanel.open = true;
    if (query) fileInventory.open = true;
    let shownFiles = 0, shownEdges = 0, shownKnots = 0;
    const matchingFunctionPairs = new Set();
    for (const path of functionPaths) {
      const match = activeFeatures.has(path.dataset.featureIndex) &&
        (!changes.checked || path.dataset.changed === '1') && matches(path);
      if (match) matchingFunctionPairs.add(edgeKey(path));
      path.hidden = !match || (hideShared?.checked && path.dataset.shared === '1');
    }
    if (functionPaths.length) {
      const noMatches = functionPaths.every(path => path.hidden);
      const hidden = noMatches && !hideShared?.checked;
      byId('no-traces').hidden = !noMatches;
      byId('function-paths').hidden = hidden;
      if (jumpPaths) jumpPaths.hidden = hidden;
      if (focusTraces) focusTraces.hidden = hidden;
    }
    const matchingFiles = new Set();
    const matchingFilesByWire = new Map();
    for (const row of edgeRows) {
      row.hidden = !activeFeatures.has(row.dataset.featureIndex) ||
        (changes.checked && row.dataset.changed !== '1') ||
        !(matches(row) || matchingFunctionPairs.has(edgeKey(row)));
      if (row.hidden) continue;
      shownEdges++;
      matchingFiles.add(fileKey(row));
      const {wire, filePath} = row.dataset;
      if (!matchingFilesByWire.has(wire)) matchingFilesByWire.set(wire, new Set());
      matchingFilesByWire.get(wire).add(filePath);
    }
    for (const row of fileRows) {
      row.hidden = !matches(row) && !matchingFiles.has(fileKey(row));
      if (!row.hidden) shownFiles++;
    }
    for (const row of knotRows) {
      const meta = row.querySelector('summary').dataset;
      const change = changeById.get(row.dataset.knotId);
      row.hidden = (severity.value && severity.value !== meta.severity) ||
        (status.value && status.value !== meta.status) ||
        !(matches(row) || (change && matches(change)));
      if (!row.hidden) shownKnots++;
      if (change) {
        change.hidden = row.hidden;
        if (query && !row.hidden) for (const source of change.querySelectorAll('.change-source-details')) {
          if (matches(source)) source.open = true;
        }
      }
    }
    for (const row of decisions) row.hidden = changeById.get(row.dataset.change).hidden;
    if (jumpSource) jumpSource.hidden = [...changeById.values()].every(row => row.hidden);
    for (const {rect, footer, label, targets, overflow} of badges) {
      const visible = targets.filter(id => !knotById.get(id).hidden);
      rect.style.display = label.style.display = visible.length ? '' : 'none';
      for (const line of footer) line.style.display = rect.style.display;
      if (overflow) label.textContent = '+' + visible.length;
      rect.setAttribute('aria-label', 'Open evidence for knot ' + visible.join(', '));
      rect.classList.toggle('selected-knot', visible.some(id => knotById.get(id).open));
    }
    filterWiring(matchingFilesByWire, routeFiltering, Boolean(query));
    resultCount.textContent = shownEdges + ' of ' + edgeRows.length + ' edge records, ' +
      shownFiles + ' of ' + fileRows.length + ' files and ' + shownKnots + ' of ' + knotRows.length +
      ' knots shown. Totals stay unfiltered.';
  }

  function setFeatures(only) {
    activeFeatures.clear();
    for (const button of featureButtons) {
      const id = button.dataset.featureIndex;
      if (only === undefined || id === only) activeFeatures.add(id);
      button.setAttribute('aria-pressed', String(activeFeatures.has(id)));
    }
    applyFilters();
  }
  for (const button of featureButtons) {
    button.addEventListener('click', () => {
      const index = button.dataset.featureIndex;
      if (activeFeatures.has(index)) activeFeatures.delete(index); else activeFeatures.add(index);
      button.setAttribute('aria-pressed', String(activeFeatures.has(index)));
      applyFilters();
    });
  }
  for (const button of all('.isolate')) {
    button.addEventListener('click', () => setFeatures(button.dataset.featureIndex));
  }
  byId('reset').addEventListener('click', () => {
    search.value = severity.value = status.value = '';
    changes.checked = false;
    if (hideShared) hideShared.checked = false;
    setFeatures();
  });
  for (const control of [status, severity, changes]) control.addEventListener('change', applyFilters);
  hideShared?.addEventListener('change', applyFilters);
  search.addEventListener('input', applyFilters);
  for (const row of knotRows) {
    row.addEventListener('toggle', () => {
      if (row.open) for (const other of knotRows) if (other !== row) other.open = false;
      applyFilters();
    });
  }
  applyFilters();
})();"""
