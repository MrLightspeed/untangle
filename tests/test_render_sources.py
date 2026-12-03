"""Exercise opt-in source checks through the renderer CLI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from fixture_lifecycle import TemporaryFixture

SCRIPT = Path(__file__).resolve().parents[1] / "skills/untangle/scripts/render_map.py"
SOURCE = "src/orders.py"


class RenderSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        fixture = TemporaryFixture()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        self.input = self.root / "evidence.json"
        self.manifest = {
            "schema_version": 1,
            "title": "Source check fixture",
            "scope": "One source change",
            "features": [{"id": "orders", "label": "Orders"}],
            "knots": [{
                "id": 7,
                "category": "empty-wrapper",
                "severity": "low",
                "title": "Return the result directly",
                "features": ["orders"],
                "locations": [{"path": SOURCE, "line": 3}],
                "evidence": "The result has a temporary owner.",
                "remedy": "Return the result directly.",
                "status": "open",
                "verification": [],
                "comparison": {
                    "benefit": "The return has one owner.",
                    "preserved": "The return value stays the same.",
                },
            }],
        }
        for phase, code in (
            ("before", "    value = 1\n    return value"),
            ("after", "    return 1"),
        ):
            source = self.root / phase / SOURCE
            source.parent.mkdir(parents=True)
            text = f'raise RuntimeError("source must not run")\ndef order():\n{code}\n'
            source.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
            self.manifest[phase] = {
                "revision": phase,
                "coverage": "Only the cited source",
                "files": [SOURCE],
                "edges": [{
                    "feature": "orders",
                    "file": SOURCE,
                    "evidence": [{
                        "path": SOURCE,
                        "line": 2,
                        "note": "Defines the order feature",
                        "kind": "direct",
                    }],
                }],
            }
            self.manifest["knots"][0]["comparison"][phase] = {
                "summary": f"The return {phase} the change",
                "snippets": [{"path": SOURCE, "line": 3, "code": code}],
            }

    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        self.input.write_text(json.dumps(self.manifest), encoding="utf-8")
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), str(self.input), "--json", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )

    def assert_error(
        self, process: subprocess.CompletedProcess[str], code: str, context: str, message: str
    ) -> None:
        self.assertEqual(process.returncode, 2, process.stderr)
        error = json.loads(process.stdout)["error"]
        self.assertEqual(error["code"], code)
        self.assertIn(context, error["context"])
        self.assertIn(message, error["message"])
        self.assertIn(context, process.stderr)
        self.assertTrue(error["hint"])

    def test_check_both_sources_with_crlf(self):
        result = self.run_cli("--check", "--before-root", "before", "--after-root", "after")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["result"]["valid"])

    def test_source_check_stops_at_last_cited_line(self):
        with (self.root / "after" / SOURCE).open("ab") as source:
            source.write(b"\n" * 65_536 + b"\xff")
        result = self.run_cli("--check", "--after-root", "after")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_schema_only_and_single_phase_are_independent(self):
        (self.root / "before" / SOURCE).unlink()
        for options in ((), ("--after-root", "after")):
            with self.subTest(options=options):
                result = self.run_cli("--check", *options)
                self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_error(
            self.run_cli("--check", "--before-root", "before"),
            "filesystem_error", f"before edges[0] evidence at {SOURCE}:2", "cannot read",
        )

    def test_blank_edge_and_out_of_range_knot_location(self):
        source = self.root / "before" / SOURCE
        source.write_text("current source\n  \n", encoding="utf-8")
        self.assert_error(
            self.run_cli("--check", "--before-root", "before"),
            "input_error", f"before edges[0] evidence at {SOURCE}:2", "blank",
        )
        source.write_text("current source\nsecond line\n", encoding="utf-8")
        self.assert_error(
            self.run_cli("--check", "--before-root", "before"),
            "input_error", f"before knot #7 location at {SOURCE}:3", "outside the source",
        )

    def test_stale_or_modified_excerpt_fails_before_render_or_preview(self):
        after = self.manifest["knots"][0]["comparison"]["after"]["snippets"][0]
        after["line"] = 2
        self.assert_error(
            self.run_cli("--after-root", "after", "--output-dir", "render"),
            "input_error", f"after knot #7 comparison excerpt at {SOURCE}:2", "does not match",
        )
        self.assertFalse((self.root / "render").exists())
        after.update(line=3, code="  return 1")
        self.assert_error(
            self.run_cli("--after-root", "after", "--dry-run", "--output-dir", "preview"),
            "input_error", f"after knot #7 comparison excerpt at {SOURCE}:3", "does not match",
        )
        self.assertFalse((self.root / "preview").exists())

    def test_after_root_requires_a_snapshot_and_empty_root_is_rejected(self):
        self.manifest["after"] = None
        self.manifest["knots"][0].pop("comparison")
        self.assert_error(
            self.run_cli("--check", "--after-root", "after"),
            "input_error", "after source root", "requires an actual after snapshot",
        )
        self.assert_error(
            self.run_cli("--check", "--before-root="),
            "argument_error", "command line", "non-empty snapshot directory",
        )

    def test_non_utf8_or_nonregular_source_fails(self):
        source = self.root / "after" / SOURCE
        source.write_bytes(b"\xff")
        self.assert_error(
            self.run_cli("--check", "--after-root", "after"),
            "input_error", f"after edges[0] evidence at {SOURCE}:2", "not valid UTF-8",
        )
        source.unlink()
        source.mkdir()
        self.assert_error(
            self.run_cli("--check", "--after-root", "after"),
            "safety_error", f"after edges[0] evidence at {SOURCE}:2", "not a regular file",
        )

    def test_linked_directory_is_refused_even_with_matching_source(self):
        before_src = self.root / "before" / "src"
        outside = self.root / "outside"
        before_src.rename(outside)
        if os.name == "nt":
            from _winapi import CreateJunction

            CreateJunction(str(outside), str(before_src))
        else:
            before_src.symlink_to(outside, target_is_directory=True)
        self.assert_error(
            self.run_cli("--check", "--before-root", "before"),
            "safety_error", f"before edges[0] evidence at {SOURCE}:2", "links and reparse points",
        )
