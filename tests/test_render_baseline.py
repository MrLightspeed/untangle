"""Regression checks for diagrams with a baseline and no after snapshot."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

sys.dont_write_bytecode = True
SPEC = importlib.util.spec_from_file_location(
    "render_map",
    Path(__file__).resolve().parents[1] / "skills/untangle/scripts/render_map.py",
)
assert SPEC is not None and SPEC.loader is not None
renderer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(renderer)
SVG_NS = "http://www.w3.org/2000/svg"


def baseline_manifest() -> dict:
    files = [f"src/module-{index}.py" for index in range(10)]
    features = [
        {"id": f"feature-{index}", "label": f"Worker responsibility {index} path"}
        for index in range(9)
    ]
    return {
        "schema_version": 1,
        "title": "Read-only worker map",
        "scope": "Observed worker responsibilities and source files.",
        "features": features,
        "knots": [{
            "id": 7,
            "category": "mixed-responsibilities",
            "severity": "high",
            "title": "Shared polling state",
            "features": ["feature-3"],
            "locations": [{"path": files[3], "line": 8}],
            "evidence": "The polling path reads a process-wide outcome snapshot.",
            "remedy": "Return the query outcomes together with the poll result.",
            "status": "open",
            "verification": [],
        }],
        "before": {
            "revision": "fixture-before",
            "coverage": "Nine feature groups and ten source files.",
            "files": files,
            "edges": [{
                "feature": feature["id"],
                "file": files[index],
                "evidence": [{
                    "path": files[index], "line": index + 1, "note": "Worker path", "kind": "direct",
                }],
            } for index, feature in enumerate(features)],
        },
        "after": None,
    }


def svg_elements(root: ET.Element, tag: str, class_name: str) -> list[ET.Element]:
    return [
        element for element in root.iter(f"{{{SVG_NS}}}{tag}")
        if class_name in element.get("class", "").split()
    ]


class ReadOnlyDiagramTests(unittest.TestCase):
    def test_read_only_map_uses_one_wide_baseline_panel_and_compact_after_status(self):
        data = renderer.validate_manifest(baseline_manifest())
        svg = renderer.render_wiring_svg(data)
        root = ET.fromstring(svg)

        panels = svg_elements(root, "g", "snapshot-panel")
        self.assertEqual(len(panels), 1)
        self.assertEqual(panels[0].get("aria-label"), "Before · observed baseline snapshot")
        panel_rect = panels[0].find(f"{{{SVG_NS}}}rect")
        self.assertIsNotNone(panel_rect)
        self.assertEqual(panel_rect.get("width"), "1568")
        self.assertEqual(len(svg_elements(root, "g", "snapshot-status")), 1)
        self.assertIn("AFTER NOT RUN", " ".join(root.itertext()))

        features = svg_elements(panels[0], "g", "diagram-feature")
        self.assertEqual(len(features), 9)
        self.assertEqual(
            {element.findtext(f"{{{SVG_NS}}}title") for element in features},
            {feature["label"] for feature in data["features"]},
        )
        files = svg_elements(panels[0], "g", "diagram-file")
        self.assertEqual(len(files), 10)
        self.assertEqual(
            {element.findtext(f"{{{SVG_NS}}}title") for element in files},
            set(data["before"]["files"]),
        )
        badges = svg_elements(panels[0], "g", "svg-knot-badge")
        self.assertTrue(any(
            rect.get("fill") == "#d94a57"
            for badge in badges
            for rect in badge.findall(f"{{{SVG_NS}}}rect")
        ))

    def test_observed_after_state_keeps_the_two_comparable_panels(self):
        raw = baseline_manifest()
        raw["after"] = {
            **raw["before"],
            "files": list(raw["before"]["files"]),
            "edges": [
                {**edge, "evidence": list(edge["evidence"])}
                for edge in raw["before"]["edges"]
            ],
        }
        raw["after"]["revision"] = "fixture-after"
        root = ET.fromstring(renderer.render_wiring_svg(renderer.validate_manifest(raw)))
        panels = svg_elements(root, "g", "snapshot-panel")
        self.assertEqual(len(panels), 2)
        self.assertEqual(
            [panel.find(f"{{{SVG_NS}}}rect").get("width") for panel in panels],
            ["780", "780"],
        )
        self.assertEqual(svg_elements(root, "g", "snapshot-status"), [])


if __name__ == "__main__":
    unittest.main()
