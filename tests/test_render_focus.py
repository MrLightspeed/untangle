"""Visual comparisons must come from the supplied evidence in both snapshots."""

import copy
import unittest
from xml.etree import ElementTree as ET

from test_render_comparison import elements_by_class, manifest, renderer
from test_render_contracts import INPUT_SCHEMA, schema_errors
from test_render_function_paths import trace


def extracted():
    raw = manifest()
    raw["before"]["function_paths"] = [trace("place", "save"), trace("place", "audit")]
    raw["after"]["function_paths"] = [
        trace("place", "persist", "audit", start=20),
        trace("place", "persist", "save", start=20),
    ]
    return raw


def views(raw):
    data = renderer.validate_manifest(raw)
    svg = renderer.render_svg(data)
    return renderer.render_html(data, svg), ET.fromstring(svg)


class FocusTests(unittest.TestCase):
    def test_changed_calls_lead_when_every_wire_is_retained(self):
        page, root = views(extracted())
        self.assertIn('id="refactor-focus"', page[:page.index('class="toolbar"')])
        self.assertIn('<details id="wiring-context">', page)
        self.assertIn('href="#change-1"', page)
        self.assertIn('id="change-1"', page)
        self.assertIn('id="focus-traces" href="#function-paths"', page)
        self.assertLess(page.index('class="call-view"'), page.index('id="diagram-caption"'))
        elements = list(root.iter())
        panels = elements_by_class(root, "svg", "call-view")
        self.assertEqual(len(panels), 2)
        self.assertLess(elements.index(panels[1]), elements.index(elements_by_class(root, "g", "snapshot-panel")[0]))
        for index, panel in enumerate(panels):
            text = " ".join(panel.itertext())
            self.assertEqual("persist" in text, bool(index))
            self.assertLess(text.index("save"), text.index("audit"))
            self.assertEqual(len(elements_by_class(panel, "path", "direct-call")), 2 - index)
            self.assertEqual(len(elements_by_class(panel, "path", "helper-call")), 2 * index)
        self.assertEqual(len(elements_by_class(root, "g", "function-path")), 4)
        self.assertIn("2 direct targets", page)
        self.assertIn("1 direct target", page)
        self.assertIn("supplied", page[:page.index('class="toolbar"')])

    def test_ambiguous_unrelated_and_one_sided_paths_never_form_a_call_comparison(self):
        raw = extracted()
        raw["after"]["function_paths"] = [
            trace("place", "save"), trace("place", "persist", "save"),
            dict(trace("place", "persist", "audit"), file="source/reconcile.py"),
        ]
        for include_before in (True, False):
            if not include_before:
                del raw["before"]["function_paths"]
            page, root = views(raw)
            self.assertNotIn('class="call-view"', page)
            self.assertFalse(elements_by_class(root, "svg", "call-view"))
            self.assertIn("Storage owns JSON conversion", page[:page.index('class="toolbar"')])

    def test_static_measure_labels_keep_their_different_scopes(self):
        raw = dict(manifest(), measures=[
            {"label": "Order processing line count in caller", "before": 7, "after": 3, "method": "Span"},
            {"label": "Order processing line count in module", "before": 12, "after": 12, "method": "Whole file"},
        ])
        _, root = views(raw)
        labels = [" ".join(node.text or "" for node in panel if node.tag.endswith("}text"))
                  for panel in elements_by_class(root, "svg", "measure")]
        self.assertIn("in caller", labels[0])
        self.assertIn("in module", labels[1])
        self.assertIn("Methods in the companion HTML map", " ".join(root.itertext()))

    def test_inline_explanation_leads_the_static_map_without_inferred_calls(self):
        raw = manifest()
        raw["after"]["function_paths"] = [trace("place", "persist")]
        _, root = views(raw)
        nodes = list(root.iter())
        lead = elements_by_class(root, "g", "source-preview")
        self.assertEqual(len(lead), 1)
        self.assertLess(nodes.index(lead[0]), nodes.index(elements_by_class(root, "g", "snapshot-panel")[0]))
        for phase in ("before", "after"):
            self.assertIn(raw["knots"][0]["comparison"][phase]["summary"], "".join(lead[0].itertext()))
        self.assertFalse(elements_by_class(root, "svg", "call-view"))

    def test_same_name_with_conflicting_declarations_is_never_collapsed(self):
        raw = manifest()
        raw["features"].append({"id": "review", "label": "Order review"})
        for phase in ("before", "after"):
            side = raw[phase]
            side["edges"].append(dict(side["edges"][0], feature="review"))
            path = trace("place", "save") if phase == "before" else trace("place", "persist", "save")
            side["function_paths"] = [path, dict(copy.deepcopy(path), feature="review")]
        raw["after"]["function_paths"][1]["steps"][-1]["line"] = 55
        page, root = views(raw)
        self.assertNotIn('class="call-view"', page)
        self.assertEqual(len(elements_by_class(root, "g", "function-path")), 4)
        self.assertIn("Line 55", page)

    def test_compact_view_shows_both_paths_and_the_same_visible_destinations(self):
        page, _ = views(extracted())
        narrow = page.split('<div class="compact-calls">', 1)[1].split("</ul>", 1)[0]
        self.assertNotIn("<details", narrow)
        self.assertEqual(narrow.count("<code>place</code>"), 2)
        self.assertEqual(narrow.count("<code>persist</code>"), 1)
        self.assertLess(narrow.index("<code>save</code>"), narrow.index("<code>audit</code>"))

    def test_feature_identity_and_reverse_direction_are_preserved(self):
        raw = extracted()
        raw["features"].append({"id": "review", "label": "Order review"})
        raw["after"]["edges"].append(dict(raw["after"]["edges"][0], feature="review"))
        raw["before"]["edges"].append(copy.deepcopy(raw["after"]["edges"][-1]))
        raw["after"]["function_paths"][0]["feature"] = "review"
        raw["before"], raw["after"] = raw["after"], raw["before"]
        page, root = views(raw)
        panels = elements_by_class(root, "svg", "call-view")
        self.assertEqual(len(panels), 2)
        self.assertIn("persist", "".join(panels[0].itertext()))
        self.assertNotIn("persist", "".join(panels[1].itertext()))
        self.assertNotIn("audit", "".join(panels[0].itertext()))
        self.assertIn("Feature/file connections unchanged", page)

    def test_structural_counts_use_one_scale_per_pair_and_keep_unchanged_scope(self):
        raw = manifest()
        raw["measures"] = [
            {"label": "Body lines", "before": 80, "after": 20, "method": "Span of place()"},
            {"label": "File lines", "before": 900, "after": 900, "method": "Count <rows>"},
            {"label": "Branches", "before": 0, "after": 5, "method": "Count if statements"},
        ]
        self.assertEqual(schema_errors(raw, INPUT_SCHEMA), [])
        page, root = views(raw)
        self.assertIn("Count &lt;rows&gt;", page)
        self.assertNotIn("Count <rows>", page)
        self.assertEqual(renderer.validate_manifest(raw)["measures"], raw["measures"])
        cards = elements_by_class(root, "svg", "measure")
        self.assertEqual(len(cards), 3)
        widths = [[float(r.get("width")) for r in elements_by_class(card, "rect", "value-bar")] for card in cards]
        self.assertGreater(widths[0][0], 0)
        self.assertEqual(widths[0][0], widths[0][1] * 4)
        self.assertEqual(widths[1][0], widths[1][1])
        self.assertEqual(widths[2][0], 0)
        for token in ("−60", "Unchanged", "+5"):
            self.assertIn(token, page)
            self.assertIn(token, "".join(root.itertext()))

    def test_summary_discloses_limits_and_escapes_supplied_names(self):
        raw = manifest()
        raw["before"]["function_paths"] = [trace("place", f"save{i}") for i in range(6)]
        raw["after"]["function_paths"] = [trace("place", "<script>", f"save{i}") for i in range(6)]
        raw["measures"] = [{"label": "<img>", "before": 36, "after": 20, "method": "Measured"}]
        page, root = views(raw)
        self.assertIn("5 of 6 matched destinations", page)
        narrow = page.split('<div class="compact-calls">', 1)[1].split("</ul>", 1)[0]
        self.assertEqual(narrow.count("<li>"), 5)
        self.assertNotIn("save5", narrow)
        self.assertIn("5 of 6 matched destinations", "".join(root.itertext()))
        self.assertEqual(page.count("<script>"), 1)
        self.assertNotIn("<img>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertEqual(len(elements_by_class(root, "g", "function-path")), 12)
        proof = renderer.build_verification_report(renderer.validate_manifest(raw), {})
        self.assertIn("do not recalculate", " ".join(proof["limitations"]))

    def test_counts_require_both_snapshots_and_a_method(self):
        item = {"label": "Lines", "before": 0, "after": 0, "method": "Count records"}
        for invalid in ([], [item] * 4, [dict(item, after=True)], [dict(item, before=-1)],
                        [dict(item, after=1_000_000_000)], [dict(item, after=1.5)], [dict(item, method=" ")], [dict(item, extra=1)]):
            raw = dict(manifest(), measures=invalid)
            with self.subTest(invalid=invalid):
                self.assertTrue(schema_errors(raw, INPUT_SCHEMA))
                with self.assertRaisesRegex(renderer.InputError, "measures"):
                    renderer.validate_manifest(raw)
        raw = dict(manifest(), measures=[item])
        _, root = views(raw)
        self.assertIn("Unchanged", "".join(root.itertext()))
        with self.assertRaisesRegex(renderer.InputError, "distinct"):
            renderer.validate_manifest(dict(raw, measures=[item, dict(item, label=" Lines ")]))
        raw["after"] = None
        raw["knots"] = []
        self.assertTrue(schema_errors(raw, INPUT_SCHEMA))
        with self.assertRaisesRegex(renderer.InputError, "measures"):
            renderer.validate_manifest(raw)
        del raw["measures"]
        page, _ = views(raw)
        self.assertNotIn('id="refactor-focus"', page)
        self.assertNotIn('id="wiring-context"', page)
