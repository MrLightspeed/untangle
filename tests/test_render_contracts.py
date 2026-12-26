"""Regression tests for public manifest and source-verification contracts."""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/untangle/scripts"))

from untangle_renderer.contracts import (  # noqa: E402
    INPUT_SCHEMA,
    VERIFICATION_REPORT_SCHEMA,
    build_verification_report,
)
from untangle_renderer.sources import verify_source_references  # noqa: E402
from untangle_renderer.manifest import (  # noqa: E402
    EDGE_KINDS,
    KNOT_CATEGORIES,
    MAX_EDGES,
    MAX_FEATURES,
    MAX_FILES,
    MAX_KNOTS,
    SEVERITIES,
    STATUSES,
    VERIFICATION_KINDS,
    VERIFICATION_RESULTS,
    InputError,
    validate_manifest,
)


ROOT = Path(__file__).resolve().parents[1]
RENDERER = ROOT / "skills/untangle/scripts/render_map.py"


def example_manifest() -> dict[str, Any]:
    return json.loads((ROOT / "examples/evidence.json").read_text(encoding="utf-8"))


def schema_errors(value: Any, schema: dict[str, Any], location: str = "$", root: dict | None = None) -> list[str]:
    """Check the JSON Schema keywords used by the published contracts."""
    if root is None:
        root = schema
    failures: list[str] = []
    if "oneOf" in schema:
        matches = sum(not schema_errors(value, branch, location, root) for branch in schema["oneOf"])
        if matches != 1:
            failures.append(f"{location} matches {matches} oneOf branches")
        return failures
    if "$ref" in schema:
        target = root
        for part in schema["$ref"].removeprefix("#/").split("/"):
            target = target[part]
        return schema_errors(value, target, location, root)

    expected_type = schema.get("type")
    types = expected_type if isinstance(expected_type, list) else [expected_type]
    if expected_type is not None:
        matches_type = any(
            (kind == "object" and isinstance(value, dict))
            or (kind == "array" and isinstance(value, list))
            or (kind == "string" and isinstance(value, str))
            or (kind == "integer" and isinstance(value, int) and not isinstance(value, bool))
            or (kind == "number" and isinstance(value, (int, float)) and not isinstance(value, bool))
            or (kind == "boolean" and isinstance(value, bool))
            or (kind == "null" and value is None)
            for kind in types
        )
        if not matches_type:
            return [f"{location} has the wrong type"]
    if "const" in schema and value != schema["const"]:
        failures.append(f"{location} differs from const")
    if "enum" in schema and value not in schema["enum"]:
        failures.append(f"{location} is outside enum")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            failures.append(f"{location} is too short")
        if len(value) > schema.get("maxLength", float("inf")):
            failures.append(f"{location} is too long")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            failures.append(f"{location} misses pattern")
    if isinstance(value, int) and not isinstance(value, bool):
        if value < schema.get("minimum", float("-inf")):
            failures.append(f"{location} is below minimum")
        if value > schema.get("maximum", float("inf")):
            failures.append(f"{location} is above maximum")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            failures.append(f"{location} has too few items")
        if len(value) > schema.get("maxItems", float("inf")):
            failures.append(f"{location} has too many items")
        if schema.get("uniqueItems"):
            encoded = [json.dumps(item, sort_keys=True) for item in value]
            if len(set(encoded)) != len(encoded):
                failures.append(f"{location} has duplicate items")
        item_schema = schema.get("items")
        if item_schema:
            for index, item in enumerate(value):
                failures.extend(schema_errors(item, item_schema, f"{location}[{index}]", root))
    if isinstance(value, dict):
        for field, child in schema.get("dependentSchemas", {}).items():
            if field in value:
                failures.extend(schema_errors(value, child, location, root))
        properties = schema.get("properties", {})
        for field in schema.get("required", []):
            if field not in value:
                failures.append(f"{location} misses {field}")
        if schema.get("additionalProperties") is False:
            for field in value.keys() - properties.keys():
                failures.append(f"{location} has extra {field}")
        for field, child in properties.items():
            if field in value:
                failures.extend(schema_errors(value[field], child, f"{location}.{field}", root))
    return failures


class RenderContractTests(unittest.TestCase):
    def test_input_schema_tracks_validator_constants_and_structural_constraints(self) -> None:
        fields = INPUT_SCHEMA["properties"]
        self.assertEqual(fields["schema_version"]["const"], 1)
        self.assertEqual(INPUT_SCHEMA["x-untangle-max-input-bytes"], 2_000_000)
        self.assertEqual(fields["knots"]["items"]["properties"]["comparison"]["properties"]["before"]["properties"]["snippets"]["items"]["properties"]["code"]["x-untangle-max-lines"], 12)
        self.assertEqual(fields["features"]["maxItems"], MAX_FEATURES)
        self.assertEqual(fields["knots"]["maxItems"], MAX_KNOTS)
        self.assertEqual(fields["before"]["properties"]["files"]["maxItems"], MAX_FILES)
        self.assertEqual(fields["before"]["properties"]["edges"]["maxItems"], MAX_EDGES)
        knot_fields = fields["knots"]["items"]["properties"]
        self.assertEqual(knot_fields["category"]["enum"], sorted(KNOT_CATEGORIES))
        self.assertEqual(knot_fields["severity"]["enum"], sorted(SEVERITIES))
        self.assertEqual(knot_fields["status"]["enum"], sorted(STATUSES))
        self.assertEqual(knot_fields["verification"]["items"]["oneOf"][0]["properties"]["kind"]["enum"], sorted(VERIFICATION_KINDS))
        self.assertEqual(knot_fields["verification"]["items"]["oneOf"][0]["properties"]["result"]["enum"], sorted(VERIFICATION_RESULTS))
        evidence = fields["before"]["properties"]["edges"]["items"]["properties"]["evidence"]
        self.assertEqual(evidence["maxItems"], 40)
        self.assertEqual(evidence["items"]["properties"]["kind"]["enum"], sorted(EDGE_KINDS))
        self.assertEqual(knot_fields["features"]["maxItems"], MAX_FEATURES)
        self.assertTrue(INPUT_SCHEMA["additionalProperties"] is False)
        self.assertIn("cross-reference", INPUT_SCHEMA["description"])
        self.assertIn("fixed-status semantics", INPUT_SCHEMA["description"])

    def test_schema_and_python_validator_agree_on_supported_examples(self) -> None:
        valid = example_manifest()
        self.assertEqual(schema_errors(valid, INPUT_SCHEMA), [])
        validate_manifest(valid)

        for edit in (
            lambda value: value.update(unexpected=True),
            lambda value: value.update(schema_version=2),
            lambda value: value["features"].extend(
                {"id": f"extra-{index}", "label": "Extra"} for index in range(MAX_FEATURES)
            ),
            lambda value: value["before"].update(extra=[]),
            lambda value: value["before"].update(files=["../outside.py"]),
            lambda value: value["before"].update(files=["src//empty-segment.py"]),
            lambda value: value["before"].update(files=["src/"]),
        ):
            with self.subTest(edit=edit):
                invalid = copy.deepcopy(valid)
                edit(invalid)
                self.assertTrue(schema_errors(invalid, INPUT_SCHEMA))
                with self.assertRaises(InputError):
                    validate_manifest(invalid)

        # JSON Schema deliberately covers shape. Python enforces cross-record references.
        semantic_invalid = copy.deepcopy(valid)
        semantic_invalid["before"]["edges"][0]["feature"] = "missing-feature"
        self.assertEqual(schema_errors(semantic_invalid, INPUT_SCHEMA), [])
        with self.assertRaisesRegex(InputError, "unknown feature"):
            validate_manifest(semantic_invalid)

    def test_source_verification_report_distinguishes_checked_unchecked_and_missing(self) -> None:
        raw = example_manifest()
        uncited_file = "src/uncited-module.py"
        raw["before"]["files"].append(uncited_file)
        data = validate_manifest(raw)
        digests = {}
        roots = {"before": ROOT / "examples/checkout/before"}
        verify_source_references(data, roots, line_digests=digests)
        report = build_verification_report(data, digests)
        self.assertRegex(report["phases"]["before"]["cited_lines_sha256"], r"^[a-f0-9]{64}$")
        self.assertIsNone(report["phases"]["after"]["cited_lines_sha256"])
        reordered = copy.deepcopy(data)
        reordered["before"]["edges"].reverse()
        repeated = {}
        verify_source_references(reordered, roots, line_digests=repeated)
        self.assertEqual(digests, repeated)

        self.assertEqual(schema_errors(report, VERIFICATION_REPORT_SCHEMA), [])
        self.assertEqual(report["schema_version"], "1.0.0")
        before = report["phases"]["before"]
        after = report["phases"]["after"]
        self.assertEqual(before["status"], "checked")
        self.assertTrue(before["source_root_supplied"])
        self.assertEqual(before["revision_claim"], data["before"]["revision"])
        self.assertFalse(before["revision_claim_verified"])
        for record in ("edge_evidence", "baseline_knot_locations", "comparison_excerpts", "unique_source_files"):
            self.assertEqual(before["verified_records"][record], before["declared_records"][record])
        self.assertEqual(before["declared_records"]["snapshot_files"], len(data["before"]["files"]))
        self.assertNotIn("snapshot_files", before["verified_records"])
        self.assertNotIn("feature_file_edges", before["verified_records"])
        self.assertLess(before["verified_records"]["unique_source_files"], before["declared_records"]["snapshot_files"])
        self.assertEqual(after["status"], "not-checked")
        self.assertFalse(after["source_root_supplied"])
        self.assertEqual(after["verified_records"]["edge_evidence"], 0)
        self.assertGreater(after["declared_records"]["edge_evidence"], 0)
        self.assertFalse(after["revision_claim_verified"])
        self.assertTrue(any("revision values are manifest claims" in item for item in report["limitations"]))
        self.assertTrue(any("inventory completeness" in item for item in report["limitations"]))
        self.assertTrue(any("after snapshot received schema validation only" in item for item in report["limitations"]))
        self.assertNotIn(str(ROOT).lower(), json.dumps(report).lower())

    def test_missing_after_and_invalid_checked_phase_are_handled(self) -> None:
        data = example_manifest()
        data["after"] = None
        for knot in data["knots"]:
            knot["status"] = "open"
            knot["verification"] = []
            knot.pop("comparison", None)
        validated = validate_manifest(data)

        report = build_verification_report(validated, {})
        self.assertEqual(report["phases"]["before"]["status"], "not-checked")
        self.assertEqual(report["phases"]["after"]["status"], "not-applicable")
        self.assertIsNone(report["phases"]["after"]["revision_claim"])
        with self.assertRaisesRegex(ValueError, "cannot be checked"):
            build_verification_report(validated, {"after": None})
        with self.assertRaisesRegex(ValueError, "unknown checked source phase"):
            build_verification_report(validated, {"baseline": None})

    def test_cli_schemas_and_report_are_opt_in_and_versioned(self) -> None:
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        command = [sys.executable, "-B", str(RENDERER)]

        input_schema = subprocess.run(
            [*command, "--input-schema"], cwd=ROOT, env=env, capture_output=True,
            encoding="utf-8", check=False, timeout=15,
        )
        self.assertEqual(input_schema.returncode, 0, input_schema.stderr)
        self.assertEqual(json.loads(input_schema.stdout), INPUT_SCHEMA)

        cli_schema = subprocess.run(
            [*command, "--schema"], cwd=ROOT, env=env, capture_output=True,
            encoding="utf-8", check=False, timeout=15,
        )
        self.assertEqual(cli_schema.returncode, 0, cli_schema.stderr)
        schema = json.loads(cli_schema.stdout)
        check_result = schema["$defs"]["check-result"]["properties"]
        self.assertEqual(check_result["verification_report"], VERIFICATION_REPORT_SCHEMA)

        manifest = ROOT / "examples/evidence.json"
        legacy = subprocess.run(
            [*command, str(manifest), "--check", "--json"], cwd=ROOT, env=env,
            capture_output=True, encoding="utf-8", check=False, timeout=15,
        )
        self.assertEqual(legacy.returncode, 0, legacy.stderr)
        legacy_result = json.loads(legacy.stdout)
        self.assertEqual(set(legacy_result["result"]), {"input", "valid"})

        report_result = subprocess.run(
            [
                *command, str(manifest), "--check", "--json", "--report",
                "--before-root", str(ROOT / "examples/checkout/before"),
            ], cwd=ROOT, env=env, capture_output=True, encoding="utf-8", check=False,
            timeout=15,
        )
        self.assertEqual(report_result.returncode, 0, report_result.stderr)
        report = json.loads(report_result.stdout)["result"]["verification_report"]
        self.assertEqual(schema_errors(report, VERIFICATION_REPORT_SCHEMA), [])
        self.assertEqual(report["phases"]["before"]["status"], "checked")
        self.assertEqual(report["phases"]["after"]["status"], "not-checked")

        invalid_mode = subprocess.run(
            [*command, str(manifest), "--report", "--json"], cwd=ROOT, env=env,
            capture_output=True, encoding="utf-8", check=False, timeout=15,
        )
        self.assertEqual(invalid_mode.returncode, 2)
        self.assertEqual(json.loads(invalid_mode.stdout)["error"]["code"], "argument_error")


if __name__ == "__main__":
    unittest.main()
