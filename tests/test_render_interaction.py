"""Regression tests for snapshot filtering and local knot marker summaries."""

import json
import subprocess
import unittest
from xml.etree import ElementTree as ET

from contributor_runtimes import runtime_commands
from test_render_comparison import (
    SVG_NS,
    elements_by_class,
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

    def test_feature_filter_hides_grouped_count_and_dims_only_the_unconnected_snapshot(self):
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

        def panel_model(panel):
            return {
                name: [element.attrib for element in elements_by_class(panel, "g", name)]
                for name in ("diagram-wire", "diagram-feature", "diagram-file")
            }

        # Execute the generated event handler with only the DOM surface it uses.
        setup = """
const panels = PANEL_DATA.map(panel => {
  const groups = Object.fromEntries(Object.entries(panel).map(([name, elements]) => [
    '.' + name, elements.map(attrs => ({
      dataset: {
        featureIndex: attrs['data-feature-index'],
        fileGroupIndex: attrs['data-file-group-index'],
      },
      style: {},
      classList: {toggle(name, active) { this[name] = active; }},
    })),
  ]));
  return {querySelectorAll: selector => groups[selector]};
});
const buttons = ['0', '1'].map(featureIndex => ({
  dataset: {featureIndex},
  addEventListener(type, callback) { this[type] = callback; },
  setAttribute() {},
}));
const controls = {};
const only = buttons.map(button => ({...button}));
const edges = [{dataset:{featureIndex:'0', wire:'BEFORE-0-0', changed:'1'}},
               {dataset:{featureIndex:'1', wire:'AFTER-1-0', changed:'0'}}];
globalThis.document = {
  getElementById: id => controls[id] ??= {value: '', checked: false,
    addEventListener(type, callback) { this[type] = callback; }},
  querySelectorAll: selector => ({
    'svg .snapshot-panel': panels,
    '.feature-filter': buttons,
    '.isolate': only,
    '.edge-record': edges,
  })[selector] ?? [],
};
"""
        assertions = """
const state = () => panels.map(panel => [
  panel.querySelectorAll('.diagram-wire')[0].style.display,
  panel.querySelectorAll('.diagram-file')[0].classList['is-dim'],
]);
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
        script = page.rsplit("<script>", 1)[1].split("</script>", 1)[0]
        setup = setup.replace("PANEL_DATA", json.dumps([panel_model(before), panel_model(after)]))
        result = subprocess.run(
            [runtime, "-e", setup + script + assertions],
            capture_output=True, check=False, encoding="utf-8", timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [
            [["", False], ["", False]],
            [["none", True], ["", False]],
            [["", False], ["none", True]],
            [["none", True], ["", False]],
            [["none", True], ["none", True]],
            [["", False], ["", False]],
        ])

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
