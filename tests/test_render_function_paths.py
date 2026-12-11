"""Display supplied function paths without replacing the underlying wiring."""

import copy
import unittest
from xml.etree import ElementTree as ET

from test_render_comparison import elements_by_class, manifest, renderer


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
