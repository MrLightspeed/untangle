"""Regression tests for snapshot filtering and local knot marker summaries."""

import json
import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

from contributor_runtimes import runtime_commands
from fixture_lifecycle import TemporaryFixture
from test_render_function_paths import trace
from test_render_comparison import (
    SVG_NS,
    elements_by_class,
    html_overview_svg,
    manifest,
    renderer,
    snapshot_panels,
)


def grouped_manifest():
    raw = manifest()
    # Keep the source folder together to exercise aggregate badges and counts.
    extra_files = [f"support/module{index}.py" for index in range(15)]
    for phase in ("before", "after"):
        raw[phase]["files"] = [*raw[phase]["files"], *extra_files]
    return raw


def dataset(attrs):
    result = {}
    for name, value in attrs.items():
        if name.startswith("data-"):
            first, *rest = name[5:].split("-")
            result[first + "".join(part.title() for part in rest)] = value
    return result


class FilterRecords(HTMLParser):
    """Read the renderer's actual record keys and searchable text, including nested lists."""

    groups = {"edge-record": "edges", "file-record": "files", "function-path": "paths"}

    def __init__(self):
        super().__init__()
        self.records = {key: [] for key in self.groups.values()}
        self.tag = None
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if self.tag is not None:
            if tag == self.tag:
                self.depth += 1
            return
        attrs = dict(attrs)
        group = self.groups.get(attrs.get("class"))
        if group:
            self.tag = tag
            self.depth = 1
            self.row = dict(dataset(attrs), text="")
            self.records[group].append(self.row)

    def handle_data(self, data):
        if self.tag is not None:
            self.row["text"] += data

    def handle_endtag(self, tag):
        if tag == self.tag:
            self.depth -= 1
            if not self.depth:
                self.tag = None


def interaction_model(data, page):
    records = FilterRecords()
    records.feed(page)
    records.close()
    panels = []
    for panel in elements_by_class(ET.fromstring(html_overview_svg(page)), "g", "snapshot-panel"):
        panels.append({
            name: [
                dict(dataset(node.attrib), label=node.findtext(f"{{{SVG_NS}}}text") or "")
                for node in elements_by_class(panel, "g", name)
            ]
            for name in ("diagram-wire", "diagram-feature", "diagram-file")
        })
    return {**records.records, "panels": panels, "featureCount": len(data["features"])}


def run_interactions(runtime, page, model, assertions):
    setup = """const model = MODEL_DATA;
const make = attrs => {
  const node = {
    dataset: attrs, style: {}, hidden: false, textContent: attrs.text || '',
    label: {textContent: attrs.label || ''},
    classList: {
      toggle(name, active) {
        this[name] = Boolean(active);
      },
    },
    addEventListener(type, callback) { this[type] = callback; },
    setAttribute() {},
    querySelector(selector) {
      return selector === 'text' ? this.label : {dataset: {}};
    },
    querySelectorAll() { return []; },
  };
  return node;
};
const panels = model.panels.map(panel => {
  const groups = Object.fromEntries(Object.entries(panel).map(([name, elements]) => [
    '.' + name, elements.map(make),
  ]));
  return {querySelectorAll: selector => groups[selector] || []};
});
const buttons = Array.from({length: model.featureCount}, (_, index) =>
  make({featureIndex: String(index)}));
const only = buttons.map(button => ({
  dataset: button.dataset,
  addEventListener(type, callback) { this[type] = callback; },
  setAttribute() {},
}));
const edges = model.edges.map(make);
const files = model.files.map(make);
const paths = model.paths.map(make);
const controls = {};
const control = id => controls[id] ||= {
  value: '', checked: false, open: false, hidden: false, textContent: '',
  addEventListener(type, callback) { this[type] = callback; },
};
globalThis.document = {
  getElementById: control,
  querySelectorAll: selector => ({
    'svg .snapshot-panel': panels,
    '.feature-filter': buttons,
    '.isolate': only,
    '.edge-record': edges,
    '.knot-record': [],
    '.change-record': [],
    '.file-record': files,
    '.function-path': paths,
    'svg .svg-knot-badge[data-knot-ids]': [],
  })[selector] || [],
};
"""
    script = page.rsplit("<script>", 1)[1].split("</script>", 1)[0]
    source = setup.replace("MODEL_DATA", json.dumps(model)) + script + assertions
    # Bun's node alias can interpret "-" as a literal module path.
    with TemporaryFixture() as directory:
        program = Path(directory) / "interaction.mjs"
        program.write_text(source, encoding="utf-8")
        result = subprocess.run(
            [runtime, str(program)], stdin=subprocess.DEVNULL, capture_output=True,
            check=False, encoding="utf-8", timeout=15,
        )
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class RenderInteractionTests(unittest.TestCase):
    def test_feature_subgroups_keep_html_wire_indices_and_local_badges(self):
        raw = manifest()
        raw["features"].append({"id": "history", "label": "Order history"})
        for phase in ("before", "after"):
            raw[phase]["files"] = [*raw[phase]["files"], *(f"source/file{i}.py" for i in range(26))]
        raw["before"]["edges"][1]["feature"] = "history"
        data = renderer.validate_manifest(raw)
        svg = renderer.render_wiring_svg(data)
        before, after = snapshot_panels(ET.fromstring(svg))
        page = renderer.render_html(data, svg)
        for phase, panel in (("BEFORE", before), ("AFTER", after)):
            groups = elements_by_class(panel, "g", "diagram-file")
            self.assertEqual(len(groups), 3)
            members = [group.findtext(f"{{{SVG_NS}}}title").split("; ") for group in groups]
            self.assertEqual(sorted(map(len, members)), [1, 1, 28])
            for wire in elements_by_class(panel, "g", "diagram-wire"):
                key = f'{phase}-{wire.get("data-feature-index")}-{wire.get("data-file-group-index")}'
                self.assertIn(f'data-wire="{key}"', page)
            self.assertIn("source/orders.py", members[0])
            local = elements_by_class(panel, "g", "svg-knot-badge")[0]
            self.assertIn("source/orders.py", local.findtext(f"{{{SVG_NS}}}title"))

    def test_feature_filter_hides_excluded_wires_and_highlights_selected_wires(self):
        runtimes = dict(runtime_commands())
        runtime = runtimes.get("Bun") or runtimes.get("Node")
        if runtime is None:
            self.skipTest("A JavaScript runtime is needed to exercise the feature filter")
        raw = grouped_manifest()
        raw["features"].append({"id": "lookup", "label": "Find an order"})
        raw["after"]["edges"] = [dict(raw["after"]["edges"][0], feature="lookup")]
        data = renderer.validate_manifest(raw)
        svg = renderer.render_wiring_svg(data)
        page = renderer.render_html(data, svg)
        before, after = snapshot_panels(ET.fromstring(svg))
        grouped_wire, = elements_by_class(before, "g", "diagram-wire")
        self.assertEqual(grouped_wire.findtext(f"{{{SVG_NS}}}text"), "x2")
        self.assertIn('data-wire="BEFORE-0-0" data-changed="1"', page)
        self.assertIn('data-wire="AFTER-1-0" data-changed="1"', page)

        model = interaction_model(data, page)
        assertions = r"""
const state = () => panels.map(panel => {
  const wire = panel.querySelectorAll('.diagram-wire')[0];
  const file = panel.querySelectorAll('.diagram-file')[0];
  const features = panel.querySelectorAll('.diagram-feature').map(node => [
    node.dataset.featureIndex, node.style.display,
  ]);
  return [
    wire.style.display,
    Boolean(wire.classList['is-highlight']),
    Boolean(wire.classList['is-dim']),
    Boolean(file.classList['is-dim']),
    features,
  ];
});
const observed = [state()];
buttons[0].click();
observed.push(state());
buttons[0].click();
buttons[1].click();
observed.push(state());
only[1].click();
observed.push(state());
controls['changes-only'].checked = true;
controls['changes-only'].change();
observed.push(state());
controls.reset.click();
observed.push(state());
console.log(JSON.stringify(observed));
"""
        all_features = [["0", ""], ["1", ""]]
        checkout = [["0", ""], ["1", "none"]]
        lookup = [["0", "none"], ["1", ""]]
        initial = ["", False, False, False, all_features]
        checkout_only = [["", True, False, False, checkout], ["none", False, False, True, checkout]]
        lookup_only = [["none", False, False, True, lookup], ["", True, False, False, lookup]]
        self.assertEqual(run_interactions(runtime, page, model, assertions), [
            [initial, initial], lookup_only, checkout_only, lookup_only, lookup_only, [initial, initial],
        ])

    def test_search_matches_function_and_evidence_files_in_grouped_totals(self):
        runtimes = dict(runtime_commands())
        runtime = runtimes.get("Bun") or runtimes.get("Node")
        if runtime is None:
            self.skipTest("A JavaScript runtime is needed to exercise map search")
        for baseline in (True, False):
            with self.subTest(baseline=baseline):
                raw = grouped_manifest()
                for phase in ("before", "after"):
                    raw[phase]["edges"].extend(
                        {
                            "feature": "checkout",
                            "file": f"support/module{index}.py",
                            "evidence": [{
                                "path": f"support/module{index}.py",
                                "line": index + 1,
                                "note": "Cache witness" if phase == "before" and index == 8 else "Support route evidence",
                                "kind": "direct",
                            }],
                        }
                        for index in range(15)
                    )
                    raw[phase]["function_paths"] = [{
                        "feature": "checkout",
                        "file": "support/module3.py",
                        "steps": [
                            {"name": "locate_cache", "line": 3, "code": "def locate_cache():"},
                            {"name": "load_cache", "line": 7, "code": "def load_cache():"},
                        ],
                    }]
                if baseline:
                    raw["after"] = None
                    del raw["knots"][0]["comparison"]
                data = renderer.validate_manifest(raw)
                svg = renderer.render_svg(data)
                page = renderer.render_html(data, svg)
                rendered_svg = ET.fromstring(svg)
                before = elements_by_class(rendered_svg, "g", "snapshot-panel")[0]
                support_wire = next(
                    wire for wire in elements_by_class(before, "g", "diagram-wire")
                    if wire.get("data-edge-count") == "15"
                )
                self.assertEqual(support_wire.get("data-edge-count"), "15")
                self.assertIn(
                    'data-snapshot="before" data-file-path="support/module3.py"',
                    page,
                )
                self.assertNotIn("is-highlight", svg)
                self.assertNotIn("is-dim", svg)

                model = interaction_model(data, page)
                assertions = r"""
const search = controls['map-search'];
const view = () => ({
  edges: edges.filter(row => !row.hidden).map(row =>
    row.dataset.snapshot + ':' + row.dataset.filePath),
  files: files.filter(row => !row.hidden).map(row =>
    row.dataset.snapshot + ':' + row.dataset.filePath),
  paths: paths.filter(row => !row.hidden).length,
  highlights: panels.map(panel => panel.querySelectorAll('.diagram-wire')
    .filter(wire => wire.classList['is-highlight'])
    .map(wire => [wire.label.textContent, wire.classList['is-partial']])),
  dimmed: panels.map(panel => panel.querySelectorAll('.diagram-wire')
    .filter(wire => wire.classList['is-dim']).length),
  count: controls['result-count'].textContent,
});
search.value = 'locate_cache';
search.input();
const functionSearch = view();
search.value = 'cache witness';
search.input();
const evidenceSearch = view();
let changed = null;
if (panels.length === 2) {
  search.value = '';
  controls['changes-only'].checked = true;
  controls['changes-only'].change();
  changed = view();
}
controls.reset.click();
const reset = view();
console.log(JSON.stringify({functionSearch, evidenceSearch, changed, reset}));
"""
                result = run_interactions(runtime, page, model, assertions)
                function_search = result["functionSearch"]
                expected_function_files = [
                    f"{phase}:support/module3.py"
                    for phase in (["before"] if baseline else ["before", "after"])
                ]
                self.assertEqual(function_search["files"], expected_function_files)
                self.assertEqual(function_search["edges"], expected_function_files)
                self.assertEqual(function_search["paths"], len(expected_function_files))
                self.assertIn(
                    ["1/15", True],
                    function_search["highlights"][0],
                )
                if not baseline:
                    self.assertIn(
                        ["1/15", True],
                        function_search["highlights"][1],
                    )
                evidence_search = result["evidenceSearch"]
                self.assertEqual(evidence_search["files"], ["before:support/module8.py"])
                self.assertEqual(evidence_search["edges"], ["before:support/module8.py"])
                self.assertIn(f'1 of {len(model["files"])} files', evidence_search["count"])
                self.assertGreater(evidence_search["dimmed"][0], 0)
                if not baseline:
                    self.assertEqual(result["changed"]["paths"], 0)
                    self.assertEqual(result["changed"]["edges"], [])
                reset = result["reset"]
                self.assertEqual(len(reset["edges"]), len(model["edges"]))
                self.assertEqual(len(reset["files"]), len(model["files"]))
                self.assertEqual(reset["paths"], len(model["paths"]))
                self.assertTrue(all(not wires for wires in reset["highlights"]))

    def test_hide_shared_paths_keeps_unchanged_wires_and_reset_restores_all_traces(self):
        runtime = next((command for _, command in runtime_commands()), None)
        if runtime is None:
            self.skipTest("A JavaScript runtime is needed to exercise the path filter")
        raw = manifest()
        raw["before"]["function_paths"] = [trace("place", "save"), trace("place", "audit")]
        raw["after"]["function_paths"] = [trace("place", "encode", "save"), trace("place", "audit", start=10)]
        data = renderer.validate_manifest(raw)
        page = renderer.render_html(data, renderer.render_svg(data))
        model = interaction_model(data, page)
        result = run_interactions(runtime, page, model, r"""
const toggle = controls['hide-shared'];
const view = () => [
  paths.filter(path => !path.hidden).map(path => path.dataset.snapshot + path.dataset.shared),
  edges.filter(row => !row.hidden).length,
  controls['function-paths'].hidden, controls['no-traces'].hidden, toggle.checked,
];
toggle.checked = true;
toggle.change();
const distinct = view();
controls['map-search'].value = 'audit';
controls['map-search'].input();
const hiddenTraces = view();
const contextOpen = controls['wiring-context'].open;
controls['map-search'].value = 'no-such-path';
toggle.checked = false;
controls['map-search'].input();
const jumpHidden = controls['focus-traces'].hidden;
controls['map-search'].value = 'audit';
toggle.checked = true;
controls['map-search'].input();
const matches = {
  files: files.filter(row => !row.hidden).map(row => row.dataset.filePath),
  wires: panels.map(panel => panel.querySelectorAll('.diagram-wire')
    .filter(wire => wire.classList['is-highlight']).length),
};
toggle.checked = false;
toggle.change();
const search = view();
toggle.checked = true;
toggle.change();
controls.reset.click();
console.log(JSON.stringify({distinct, hiddenTraces, matches, search, reset: view(), contextOpen, jumpHidden,
  jumpRestored: !controls['focus-traces'].hidden}));
""")
        self.assertTrue(result["contextOpen"])
        self.assertTrue(result["jumpHidden"])
        self.assertTrue(result["jumpRestored"])
        self.assertEqual(result["distinct"], [["before0", "after0"], 4, False, True, True])
        self.assertEqual(result["hiddenTraces"], [[], 2, False, False, True])
        self.assertEqual(result["matches"]["files"], ["source/orders.py"] * 2)
        self.assertEqual(result["matches"]["wires"], [1, 1])
        self.assertEqual(result["search"], [["before1", "after1"], 2, False, True, False])
        self.assertEqual(result["reset"], [["before0", "after0", "before1", "after1"], 4, False, True, False])

    def test_long_scope_and_source_check_limits_stay_visible_outside_the_diagram(self):
        raw = manifest()
        raw["scope"] = "Included paths. " * 25 + "Excluded <generated> & dynamic inputs."
        data = renderer.validate_manifest(raw)
        page = renderer.render_html(data, renderer.render_svg(data), checked={"before"})
        coverage = page.split('<details class="coverage">', 1)[1].split("</details>", 1)[0]
        self.assertIn("Excluded &lt;generated&gt; &amp; dynamic inputs.", coverage)
        self.assertIn("Before</b> · Source references checked", coverage)
        self.assertIn("After</b> · Schema only", coverage)

    def test_marker_tooltips_keep_local_anchors_and_bound_the_visible_knot_list(self):
        raw = grouped_manifest()
        omitted_path = "legacy/removed.py"
        moved_path = "storage/records.py"
        raw["before"]["files"].append(omitted_path)
        raw["after"]["files"].append(moved_path)
        knot = raw["knots"][0]
        knot["severity"] = "high"
        knot["title"] = "Grouped & bounded " + "very long " * 30
        knot["locations"].extend([
            {"path": "source/orders.py", "line": 20},
            {"path": "source/catalog.py", "line": 42},
            {"path": omitted_path, "line": 27},
        ])
        knot["comparison"]["after"]["snippets"][-1]["path"] = moved_path
        for knot_id in (2, 3, 4):
            raw["knots"].append({
                **{key: value for key, value in knot.items() if key != "comparison"},
                "id": knot_id,
                "severity": "low",
                "title": f"Knot title {knot_id}",
                "locations": [{"path": "source/orders.py", "line": knot_id}],
            })
        data = renderer.validate_manifest(raw)
        svg = renderer.render_wiring_svg(data)
        before, after = snapshot_panels(ET.fromstring(svg))

        def badge_text(panel, ids):
            return next(
                badge.findtext(f"{{{SVG_NS}}}title")
                for badge in elements_by_class(panel, "g", "svg-knot-badge")
                if badge.get("data-knot-ids") == ids
            )

        group_tooltip = badge_text(before, "1 2 3 4")
        self.assertIn("#1 Grouped & bounded", group_tooltip)
        self.assertIn("baseline knot · baseline source/orders.py:2", group_tooltip)
        self.assertIn("+2 more locations", group_tooltip)
        self.assertIn("#2 Knot title 2", group_tooltip)
        self.assertIn("+2 more knots", group_tooltip)
        self.assertNotIn("Knot title 3", group_tooltip)
        self.assertNotIn(omitted_path, group_tooltip)
        self.assertNotIn(knot["title"].strip(), group_tooltip)

        in_after = [
            badge.findtext(f"{{{SVG_NS}}}title")
            for badge in elements_by_class(after, "g", "svg-knot-badge")
            if badge.get("data-knot-ids") == "1"
        ]
        self.assertEqual(len(in_after), 2)
        self.assertTrue(any(f"open · after {moved_path}:2" in title for title in in_after))
        self.assertTrue(any(f"open · baseline {omitted_path}:27" in title for title in in_after))
        self.assertTrue(all("source/orders.py" not in title for title in in_after))

        page = renderer.render_html(data, svg)
        self.assertIn('<details class="knot-record" data-knot-id="4">', page)
        self.assertIn("<code>source/catalog.py</code><span> line 42</span>", page)
