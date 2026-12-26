"""Display supplied function paths without replacing the underlying wiring."""

import copy
import unittest
from xml.etree import ElementTree as ET

from test_render_comparison import elements_by_class, manifest, renderer


def trace(*names, start=1):
    return {
        "feature": "checkout",
        "file": "source/orders.py",
        "steps": [
            {"name": name, "line": line, "code": f"def {name}():"}
            for line, name in enumerate(names, start)
        ],
    }


class FunctionDiagramTests(unittest.TestCase):
    def test_searchable_baseline_and_comparison(self):
        for baseline in (True, False):
            with self.subTest(baseline=baseline):
                raw = manifest()
                path = {
                    "feature": "checkout", "file": "source/orders.py",
                    "steps": [
                        {"name": "place", "line": 1, "code": "def place(): # <script>"},
                        {"name": "save", "line": 7, "code": "def save():"},
                    ],
                }
                raw["before"]["function_paths"] = [path]
                if baseline:
                    raw["after"] = None
                    del raw["knots"][0]["comparison"]
                else:
                    raw["after"]["function_paths"] = [copy.deepcopy(path)]
                data = renderer.validate_manifest(raw)
                svg = renderer.render_svg(data)
                root = ET.fromstring(svg)
                count = 1 if baseline else 2
                rows = elements_by_class(root, "g", "function-path")
                self.assertEqual(len(rows), count)
                self.assertEqual(len(elements_by_class(root, "g", "snapshot-panel")), count)
                self.assertNotIn("<script>", svg)
                self.assertIn("Line 7", "".join(rows[0].itertext()))
                page = renderer.render_html(data, svg, checked={"before"})
                self.assertEqual(page.count('<article class="function-path"'), count)
                self.assertIn("Declaration lines checked", page)
                self.assertIn("def place(): # &lt;script&gt;", page)
                self.assertEqual("Before on the left" in page, not baseline)
                self.assertIn("data-feature-index=\"0\"", page)
                if not baseline:
                    self.assertIn("Schema only", page)
                    self.assertIn("change-record", page)

    def test_same_wiring_surfaces_the_source_and_compares_traced_names(self):
        raw = manifest()
        before = raw["before"]
        after = raw["after"]
        before["function_paths"] = [trace("place", "save"), trace("place", "audit")]
        after["function_paths"] = [trace("place", "audit", start=40), trace("place", "encode", "save")]
        data = renderer.validate_manifest(raw)
        svg = renderer.render_svg(data)
        page = renderer.render_html(data, svg)
        caption = page.split("<figcaption", 1)[1].split("</figcaption>", 1)[0]
        self.assertIn("Feature/file connections unchanged", caption)
        self.assertIn('href="#source-changes"', caption)
        self.assertIn('href="#function-paths"', caption)
        self.assertIn('id="changes-only" disabled', page)
        self.assertLess(page.index('id="source-changes"'), page.index('id="function-paths"'))
        self.assertLess(page.index("Storage owns JSON conversion"), page.index('class="function-path"'))
        self.assertIn('id="hide-shared"', page)
        for view in (page, "".join(ET.fromstring(svg).itertext())):
            self.assertIn("1 before only · 1 after only · 1 in both", view)
            self.assertIn("Before only", view)
            self.assertIn("After only", view)
            self.assertIn("Line 40", view)
        self.assertEqual(page.count('data-shared="1"'), 2)
        groups = page.split('<div class="trace-group">')[1:]
        self.assertEqual(len(groups), 2)
        self.assertIn("<code>encode</code>", groups[0])
        self.assertEqual(groups[1].count("<code>audit</code>"), 2)
        self.assertLess(groups[1].index("Line 1<"), groups[1].index("Line 40<"))

    def test_inline_before_has_no_invented_call(self):
        raw = manifest()
        record = raw["knots"][0]["comparison"]
        record["before"]["summary"] = "Place writes orders inline."
        record["after"]["summary"] = "Persist owns the write."
        record["before"]["snippets"] = [
            {"path": "source/orders.py", "line": 3, "code": "    write(encode(order))"}
        ]
        record["after"]["snippets"] = [
            {"path": "source/orders.py", "line": 3, "code": "    persist(order)"},
            {"path": "source/orders.py", "line": 9, "code": "    write(encode(order))"},
        ]
        raw["after"]["function_paths"] = [trace("place", "persist")]
        data = renderer.validate_manifest(raw)
        svg = renderer.render_svg(data)
        page = renderer.render_html(data, svg)
        self.assertNotIn('id="hide-shared"', page)
        self.assertNotIn("Before only", page)
        self.assertNotIn("After only", page)
        for view in (page, "".join(ET.fromstring(svg).itertext())):
            self.assertIn("0 before · 1 after", view)
            self.assertIn("write(encode(order))", view)
            self.assertIn("persist(order)", view)
            self.assertIn("persist", view)

    def test_path_identity_includes_feature_file_and_order(self):
        raw = manifest()
        raw["features"].append({"id": "history", "label": "Order history"})
        for phase in ("before", "after"):
            raw[phase]["edges"].append(dict(raw[phase]["edges"][0], feature="history"))
        raw["before"]["function_paths"] = [trace("one", "two"), trace("three", "four"), trace("five", "six")]
        raw["after"]["function_paths"] = [
            dict(trace("one", "two"), feature="history"),
            dict(trace("three", "four"), file="source/reconcile.py"),
            trace("six", "five"),
        ]
        data = renderer.validate_manifest(raw)
        page = renderer.render_html(data, renderer.render_svg(data))
        self.assertIn("3 before only · 3 after only · 0 in both", page)
        self.assertNotIn('id="hide-shared"', page)
