"""Machine-readable manifest and source-check report contracts."""

from __future__ import annotations

from typing import Any, Collection

from .manifest import (
    EDGE_KINDS,
    KNOT_CATEGORIES,
    MAX_COUNT,
    MAX_EDGES,
    MAX_EVIDENCE_PER_EDGE,
    MAX_FEATURES,
    MAX_FILES,
    MAX_FUNCTION_PATHS,
    MAX_INPUT_BYTES,
    MAX_KNOTS,
    MAX_LOCATIONS_PER_KNOT,
    MAX_MEASURES,
    MAX_VERIFICATIONS_PER_KNOT,
    SEVERITIES,
    STATUSES,
    VERIFICATION_KINDS,
    VERIFICATION_RESULTS,
)


def _text(maximum: int, *, pattern: str = r"\S") -> dict[str, Any]:
    return {"type": "string", "minLength": 1, "maxLength": maximum, "pattern": pattern}


def _array(item: dict[str, Any], maximum: int, *, minimum: int = 0, unique: bool = False) -> dict[str, Any]:
    value: dict[str, Any] = {
        "type": "array",
        "items": item,
        "minItems": minimum,
        "maxItems": maximum,
    }
    if unique:
        value["uniqueItems"] = True
    return value


def _object(fields: dict[str, Any], required: Collection[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields if required is None else required),
        "additionalProperties": False,
    }


_PATH = _text(
    600,
    pattern=r"^(?!/)(?![A-Za-z]:)(?!.*\\)(?!.*//)(?!.*\/$)(?!.*(?:^|/)\.{1,2}(?:/|$)).+$",
)
_POSITIVE_INTEGER = {"type": "integer", "minimum": 1}
_CODE = _text(1_000)
_CODE["x-untangle-max-lines"] = 12
_SNIPPET = _object({
    "path": _PATH,
    "line": _POSITIVE_INTEGER,
    "code": _CODE,
})
_ENDPOINT = _object({
    "snippet": _POSITIVE_INTEGER,
    "label": _text(120),
})
_COMPARISON_PATH = _object({
    "id": _text(80),
    "label": _text(120),
    "from": _ENDPOINT,
    "via": _array(_ENDPOINT, 2, minimum=1),
    "to": _ENDPOINT,
    "value": _text(100),
}, required=("id", "label", "from", "to", "value"))
_COMPARISON_SIDE = _object({
    "summary": _text(400),
    "snippets": _array(_SNIPPET, 6, minimum=1),
    "paths": _array(_COMPARISON_PATH, 4, minimum=1),
}, required=("summary", "snippets"))
_COMPARISON = _object({
    "before": _COMPARISON_SIDE,
    "after": _COMPARISON_SIDE,
    "benefit": _text(700),
    "preserved": _text(700),
})
_LOCATION = _object({"path": _PATH, "line": _POSITIVE_INTEGER})
_VERIFICATION = {
    "oneOf": [
        _object({
            "kind": {"enum": sorted(VERIFICATION_KINDS)},
            "command": _text(1_000),
            "result": {"enum": sorted(VERIFICATION_RESULTS)},
        }, required=("kind", "command", "result")),
        _object({
            "kind": {"enum": sorted(VERIFICATION_KINDS)},
            "command": _text(1_000),
            "result": {"enum": sorted(VERIFICATION_RESULTS)},
            "note": _text(2_000),
        }),
    ]
}
_EDGE_EVIDENCE = _object({
    "path": _PATH,
    "line": _POSITIVE_INTEGER,
    "note": _text(2_000),
    "kind": {"enum": sorted(EDGE_KINDS)},
})
_EDGE = _object({
    "feature": _text(200),
    "file": _PATH,
    "evidence": _array(_EDGE_EVIDENCE, MAX_EVIDENCE_PER_EDGE, minimum=1),
})
_FUNCTION_PATH_STEP = _object({
    "name": _text(120),
    "line": _POSITIVE_INTEGER,
    "code": _text(1_000, pattern=r"^[^\r\n]+$"),
})
_FUNCTION_PATH = _object({
    "feature": _text(200),
    "file": _PATH,
    "steps": _array(_FUNCTION_PATH_STEP, 6, minimum=2),
})
_SNAPSHOT = _object({
    "revision": _text(300),
    "coverage": _text(2_000),
    "files": _array(_PATH, MAX_FILES, unique=True),
    "edges": _array(_EDGE, MAX_EDGES),
    "function_paths": _array(_FUNCTION_PATH, MAX_FUNCTION_PATHS),
}, required=("revision", "coverage", "files", "edges"))
_FEATURE = _object({"id": _text(200), "label": _text(400)})
_KNOT = _object({
    "id": _POSITIVE_INTEGER,
    "category": {"enum": sorted(KNOT_CATEGORIES)},
    "severity": {"enum": sorted(SEVERITIES)},
    "title": _text(500),
    "features": _array(_text(200), MAX_FEATURES, minimum=1, unique=True),
    "locations": _array(_LOCATION, MAX_LOCATIONS_PER_KNOT, minimum=1),
    "evidence": _text(4_000),
    "remedy": _text(4_000),
    "status": {"enum": sorted(STATUSES)},
    "verification": _array(_VERIFICATION, MAX_VERIFICATIONS_PER_KNOT),
    "comparison": _COMPARISON,
}, required=(
    "id", "category", "severity", "title", "features", "locations", "evidence",
    "remedy", "status", "verification",
))


INPUT_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "urn:untangle:manifest:1",
    "title": "Untangle evidence manifest, schema version 1",
    "description": (
        "Structural contract for a version 1 evidence manifest. The renderer's "
        "Python validator remains authoritative for cross-reference, uniqueness, "
        "paired-path order, safe Unicode, excerpt-line-count, and fixed-status "
        "semantics that JSON Schema cannot express portably. The input file is "
        "also limited to the declared UTF-8 byte count."
    ),
    "$comment": (
        "A JSON Schema pass does not prove source claims, inventory completeness, "
        "runtime behavior, or test outcomes."
    ),
    "x-untangle-max-input-bytes": MAX_INPUT_BYTES,
    "dependentSchemas": {"measures": {"properties": {"after": {"type": "object"}}}},
    "type": "object",
    "required": ["schema_version", "title", "scope", "features", "knots", "before", "after"],
    "additionalProperties": False,
    "properties": {
        "schema_version": {"const": 1},
        "title": _text(300),
        "scope": _text(2_000),
        "measures": _array(_object({
            "label": _text(40),
            "method": _text(200),
            "before": {"type": "integer", "minimum": 0, "maximum": MAX_COUNT},
            "after": {"type": "integer", "minimum": 0, "maximum": MAX_COUNT},
        }), MAX_MEASURES, minimum=1),
        "features": _array(_FEATURE, MAX_FEATURES, minimum=1),
        "knots": _array(_KNOT, MAX_KNOTS),
        "before": _SNAPSHOT,
        "after": {"oneOf": [_SNAPSHOT, {"type": "null"}]},
    },
}


_REPORT_DECLARED_COUNTS_SCHEMA = _object({
    "snapshot_files": {"type": "integer", "minimum": 0},
    "feature_file_edges": {"type": "integer", "minimum": 0},
    "edge_evidence": {"type": "integer", "minimum": 0},
    "baseline_knot_locations": {"type": "integer", "minimum": 0},
    "comparison_excerpts": {"type": "integer", "minimum": 0},
    "unique_source_files": {"type": "integer", "minimum": 0},
    "function_paths": {"type": "integer", "minimum": 0},
    "function_path_steps": {"type": "integer", "minimum": 0},
}, required=("snapshot_files", "feature_file_edges", "edge_evidence", "baseline_knot_locations", "comparison_excerpts", "unique_source_files"))
_REPORT_VERIFIED_COUNTS_SCHEMA = _object({
    "edge_evidence": {"type": "integer", "minimum": 0},
    "baseline_knot_locations": {"type": "integer", "minimum": 0},
    "comparison_excerpts": {"type": "integer", "minimum": 0},
    "unique_source_files": {"type": "integer", "minimum": 0},
    "function_paths": {"type": "integer", "minimum": 0},
    "function_path_steps": {"type": "integer", "minimum": 0},
}, required=("edge_evidence", "baseline_knot_locations", "comparison_excerpts", "unique_source_files"))
_REPORT_PHASE = _object({
    "status": {"enum": ["checked", "not-checked", "not-applicable"]},
    "source_root_supplied": {"type": "boolean"},
    "revision_claim": {"type": ["string", "null"]},
    "revision_claim_verified": {"const": False},
    "cited_lines_sha256": {"type": ["string", "null"], "pattern": "^[a-f0-9]{64}$"},
    "declared_records": _REPORT_DECLARED_COUNTS_SCHEMA,
    "verified_records": _REPORT_VERIFIED_COUNTS_SCHEMA,
})

VERIFICATION_REPORT_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "urn:untangle:verification-report:1",
    "title": "Untangle source-check report, schema version 1",
    "type": "object",
    "required": ["schema_version", "phases", "limitations"],
    "additionalProperties": False,
    "properties": {
        "schema_version": {"const": "1.0.0"},
        "phases": _object({
            "before": _REPORT_PHASE,
            "after": _REPORT_PHASE,
        }),
        "limitations": _array(_text(500), 10, minimum=1, unique=True),
    },
}


_EMPTY_COUNTS = {
    "snapshot_files": 0,
    "feature_file_edges": 0,
    "edge_evidence": 0,
    "baseline_knot_locations": 0,
    "comparison_excerpts": 0,
    "unique_source_files": 0,
}
_EMPTY_VERIFIED_COUNTS = {
    "edge_evidence": 0,
    "baseline_knot_locations": 0,
    "comparison_excerpts": 0,
    "unique_source_files": 0,
}


def _verified_counts(declared: dict[str, int]) -> dict[str, int]:
    result = {name: declared[name] for name in _EMPTY_VERIFIED_COUNTS}
    for name in ("function_paths", "function_path_steps"):
        if name in declared:
            result[name] = declared[name]
    return result


def _declared_counts(data: dict[str, Any], phase: str) -> dict[str, int]:
    snapshot = data[phase]
    if snapshot is None:
        return dict(_EMPTY_COUNTS)

    references = {
        record["path"]
        for edge in snapshot["edges"]
        for record in edge["evidence"]
    }
    for knot in data["knots"]:
        if phase == "before":
            for location in knot["locations"]:
                references.add(location["path"])
        if "comparison" in knot:
            snippets = knot["comparison"][phase]["snippets"]
            references.update(snippet["path"] for snippet in snippets)
    function_paths = snapshot.get("function_paths")
    if function_paths is not None:
        references.update(path["file"] for path in function_paths)

    result = {
        "snapshot_files": len(snapshot["files"]),
        "feature_file_edges": len(snapshot["edges"]),
        "edge_evidence": sum(len(edge["evidence"]) for edge in snapshot["edges"]),
        "baseline_knot_locations": sum(len(knot["locations"]) for knot in data["knots"]) if phase == "before" else 0,
        "comparison_excerpts": sum(
            len(knot["comparison"][phase]["snippets"])
            for knot in data["knots"]
            if "comparison" in knot
        ),
        "unique_source_files": len(references),
    }
    if "function_paths" in snapshot:
        result["function_paths"] = len(snapshot["function_paths"])
        result["function_path_steps"] = sum(len(path["steps"]) for path in snapshot["function_paths"])
    return result


def build_verification_report(
    data: dict[str, Any], line_digests: dict[str, str | None]
) -> dict[str, Any]:
    """Summarize manifest-declared records and source-root checks that completed.

    Keys in the digest map identify snapshots successfully verified by
    ``verify_source_references``. The manifest's revision is reported as a claim
    because the renderer does not independently resolve it to source content.
    """
    checked = set(line_digests)
    unknown = checked - {"before", "after"}
    if unknown:
        raise ValueError(f"unknown checked source phase: {', '.join(sorted(unknown))}")
    if "after" in checked and data["after"] is None:
        raise ValueError("the after phase cannot be checked without an after snapshot")

    phases = {}
    limitations = {
        "Snapshot revision values are manifest claims. Source-root validation does not prove that files match those revisions.",
        "Source-root validation checks cited evidence and excerpts only. It does not prove inventory completeness or claim correctness.",
        "A digest identifies only the cited lines read during verification. Unchecked phases and phases with no citations have no digest.",
        "This report does not execute or validate project tests, builds, or runtime behavior.",
    }
    if data.get("measures"):
        limitations.add("Counts are supplied by the evidence author. Source checks do not recalculate them.")
    for phase in ("before", "after"):
        snapshot = data[phase]
        if snapshot is None:
            status = "not-applicable"
            claim = None
            supplied = False
            declared = dict(_EMPTY_COUNTS)
            verified = dict(_EMPTY_VERIFIED_COUNTS)
        else:
            supplied = phase in checked
            status = "checked" if supplied else "not-checked"
            claim = snapshot["revision"]
            declared = _declared_counts(data, phase)
            verified = _verified_counts(declared) if supplied else dict(_EMPTY_VERIFIED_COUNTS)
            if "function_paths" in snapshot:
                limitations.add(
                    "Function path checks verify cited source lines but do not establish that the listed functions call each other."
                )
            if not supplied:
                limitations.add(
                    f"The {phase} snapshot received schema validation only; no {phase} source root was supplied."
                )
        phases[phase] = {
            "status": status,
            "source_root_supplied": supplied,
            "revision_claim": claim,
            "revision_claim_verified": False,
            "cited_lines_sha256": line_digests.get(phase),
            "declared_records": declared,
            "verified_records": verified,
        }

    return {
        "schema_version": "1.0.0",
        "phases": phases,
        "limitations": sorted(limitations),
    }
