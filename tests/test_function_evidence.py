"""Check optional function path evidence without executing source files."""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/untangle/scripts"))

from fixture_lifecycle import TemporaryFixture  # noqa: E402
from untangle_renderer.contracts import (  # noqa: E402
    INPUT_SCHEMA,
    VERIFICATION_REPORT_SCHEMA,
    build_verification_report,
)
from untangle_renderer.manifest import InputError, validate_manifest  # noqa: E402
from untangle_renderer.sources import verify_source_references  # noqa: E402


SOURCE = "src/worker.py"


def _manifest() -> dict:
    return {
        "schema_version": 1,
        "title": "Function path evidence",
        "scope": "One direct function path",
        "features": [{"id": "worker", "label": "Worker"}],
        "knots": [],
        "before": {
            "revision": "before",
            "coverage": "One source file",
            "files": [SOURCE],
            "edges": [{
                "feature": "worker",
                "file": SOURCE,
                "evidence": [{
                    "path": SOURCE,
                    "line": 1,
                    "note": "Declares the entry point",
                    "kind": "direct",
                }],
            }],
            "function_paths": [{
                "feature": "worker",
                "file": SOURCE,
                "steps": [
                    {"name": "caller", "line": 1, "code": "def caller():"},
                    {"name": "helper", "line": 2, "code": "    def helper():"},
                ],
            }],
        },
        "after": None,
    }


class FunctionEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        fixture = TemporaryFixture()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        self.source = self.root / "before" / SOURCE
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(
            b'def caller():\r\n    def helper():\r\n        return 1\r\n    return helper()\r\n'
        )

    def test_optional_paths_are_schema_checked_source_checked_and_reported_separately(self) -> None:
        raw = _manifest()
        schema = INPUT_SCHEMA["properties"]["before"]["properties"]["function_paths"]
        self.assertEqual(schema["maxItems"], 18)
        self.assertEqual(schema["items"]["properties"]["steps"]["minItems"], 2)
        self.assertEqual(schema["items"]["properties"]["steps"]["maxItems"], 6)

        data = validate_manifest(raw)
        self.assertEqual(data["before"]["function_paths"][0]["steps"][1]["code"], "    def helper():")
        digests: dict[str, str | None] = {}
        verify_source_references(data, {"before": self.root / "before"}, line_digests=digests)
        report = build_verification_report(data, digests)
        self.assertEqual(report["phases"]["before"]["declared_records"]["function_paths"], 1)
        self.assertEqual(report["phases"]["before"]["declared_records"]["function_path_steps"], 2)
        self.assertEqual(report["phases"]["before"]["verified_records"]["function_paths"], 1)
        self.assertEqual(report["phases"]["before"]["verified_records"]["function_path_steps"], 2)
        self.assertEqual(report["phases"]["before"]["declared_records"]["edge_evidence"], 1)
        self.assertEqual(report["phases"]["before"]["verified_records"]["edge_evidence"], 1)
        self.assertEqual(report["phases"]["before"]["status"], "checked")
        self.assertTrue(any("do not establish that the listed functions call each other" in note
                            for note in report["limitations"]))
        self.assertEqual(report["phases"]["after"]["declared_records"], {
            "snapshot_files": 0,
            "feature_file_edges": 0,
            "edge_evidence": 0,
            "baseline_knot_locations": 0,
            "comparison_excerpts": 0,
            "unique_source_files": 0,
        })
        self.assertEqual(report["phases"]["before"]["cited_lines_sha256"], digests["before"])
        self.assertEqual(report["phases"]["before"]["verified_records"]["unique_source_files"], 1)
        self.assertEqual(validate_manifest(_manifest())["before"]["function_paths"], data["before"]["function_paths"])
        without_paths = _manifest()
        del without_paths["before"]["function_paths"]
        digest_without_paths: dict[str, str | None] = {}
        verify_source_references(validate_manifest(without_paths),
                                 {"before": self.root / "before"}, line_digests=digest_without_paths)
        self.assertNotEqual(digests["before"], digest_without_paths["before"])

        legacy = _manifest()
        del legacy["before"]["function_paths"]
        legacy_data = validate_manifest(legacy)
        self.assertNotIn("function_paths", legacy_data["before"])
        legacy_report = build_verification_report(legacy_data, {})
        self.assertNotIn("function_paths", legacy_report["phases"]["before"]["declared_records"])
        self.assertFalse(any("Function path checks" in note for note in legacy_report["limitations"]))
        self.assertEqual(set(legacy_report["phases"]["before"]["declared_records"]),
                         set(report["phases"]["before"]["declared_records"]) - {"function_paths", "function_path_steps"})
        self.assertEqual(set(legacy_report["phases"]["before"]["verified_records"]),
                         set(report["phases"]["before"]["verified_records"]) - {"function_paths", "function_path_steps"})

    def test_path_lines_must_match_the_supplied_snapshot_exactly(self) -> None:
        data = validate_manifest(_manifest())
        self.source.write_bytes(b"def caller():\r\n    def other():\r\n")
        with self.assertRaisesRegex(InputError, "comparison excerpt does not match"):
            verify_source_references(data, {"before": self.root / "before"})

    def test_invalid_paths_fail_closed(self) -> None:
        edits = (
            lambda path: path.update(feature="unknown"),
            lambda path: path.update(file="../outside.py"),
            lambda path: path.update(file="src/missing.py"),
            lambda path: path["steps"].__setitem__(0, {"name": "caller", "line": 1, "code": "def caller():\ndef next():"}),
            lambda path: path["steps"].__setitem__(0, {"name": "missing", "line": 1, "code": "def caller():"}),
            lambda path: path["steps"].__setitem__(0, {"name": "call", "line": 1, "code": "def caller():"}),
            lambda path: path["steps"].__setitem__(0, {"name": "caller", "line": 0, "code": "def caller():"}),
            lambda path: path["steps"].__setitem__(0, {"name": "caller", "line": 1, "code": " " * 1_001 + "caller"}),
            lambda path: path["steps"].__setitem__(0, {"name": "caller", "line": 1, "code": "def caller():", "extra": True}),
        )
        for edit in edits:
            with self.subTest(edit=edit):
                raw = _manifest()
                edit(raw["before"]["function_paths"][0])
                with self.assertRaises(InputError):
                    validate_manifest(raw)

        raw = _manifest()
        raw["before"]["function_paths"] = [copy.deepcopy(raw["before"]["function_paths"][0])] * 19
        with self.assertRaisesRegex(InputError, "exceeds the limit"):
            validate_manifest(raw)

        raw = _manifest()
        raw["before"]["function_paths"][0]["steps"] = [raw["before"]["function_paths"][0]["steps"][0]]
        with self.assertRaisesRegex(InputError, "at least 2"):
            validate_manifest(raw)

        self.assertEqual(INPUT_SCHEMA["properties"]["before"]["required"], ["revision", "coverage", "files", "edges"])
        self.assertEqual(VERIFICATION_REPORT_SCHEMA["properties"]["phases"]["properties"]["before"]
                         ["properties"]["declared_records"]["properties"]["function_paths"]["minimum"], 0)


if __name__ == "__main__":
    unittest.main()
