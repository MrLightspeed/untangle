"""Validate and serialize version 1 evidence manifests."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


KNOT_CATEGORIES = {
    "leaky-abstraction", "drifted-duplication", "stale-workaround", "empty-wrapper",
    "dependency-cycle", "mixed-responsibilities",
}
SEVERITIES = {"high", "medium", "low"}
STATUSES = {"open", "fixed", "rolled-back", "blocked", "deferred"}
VERIFICATION_KINDS = {"tests", "build", "other"}
VERIFICATION_RESULTS = {"pass", "fail", "blocked", "not-applicable"}
EDGE_KINDS = {"direct", "transitive", "configured", "observed"}
MAX_INPUT_BYTES = 2_000_000
MAX_TEXT = 4_000
MAX_FEATURES = 18
MAX_KNOTS = 250
MAX_FILES = 2_000
MAX_EDGES = 4_000
MAX_FUNCTION_PATHS = 18
MAX_MEASURES = 3
MAX_COUNT = 999_999_999
MAX_EVIDENCE_PER_EDGE = 40
MAX_LOCATIONS_PER_KNOT = 100
MAX_VERIFICATIONS_PER_KNOT = 100


class InputError(ValueError):
    """A manifest or output path does not meet the renderer contract."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "input_error",
        context: str | None = None,
        hint: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.context = context
        self.hint = hint


class SafetyError(InputError):
    """An output path or overwrite request would violate a safety gate."""

    def __init__(self, message: str, *, context: str | None = None, hint: str | None = None) -> None:
        super().__init__(message, code="safety_error", context=context, hint=hint)


class FilesystemError(InputError):
    """A filesystem operation could not complete."""

    def __init__(self, message: str, *, context: str | None = None, hint: str | None = None) -> None:
        super().__init__(message, code="filesystem_error", context=context, hint=hint)


def _object(value: Any, where: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise InputError(f"{where} must be an object")
    missing = fields - value.keys()
    unknown = value.keys() - fields
    if missing:
        raise InputError(f"{where} is missing field(s): {', '.join(sorted(missing))}")
    if unknown:
        raise InputError(f"{where} has unknown field(s): {', '.join(sorted(unknown))}")
    return value


def _items(value: Any, where: str, maximum: int, minimum: int = 0) -> list[Any]:
    if not isinstance(value, list):
        raise InputError(f"{where} must be an array")
    if len(value) < minimum:
        raise InputError(f"{where} must contain at least {minimum} item(s)")
    if len(value) > maximum:
        if where == "features":
            raise InputError(f"{where} exceeds the limit of {maximum}; map a smaller subsystem and disclose the scope")
        raise InputError(f"{where} exceeds the limit of {maximum} items")
    return value


def _string(value: Any, where: str, maximum: int = MAX_TEXT) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InputError(f"{where} must be a non-empty string")
    if len(value) > maximum:
        raise InputError(f"{where} exceeds the {maximum}-character limit")
    if any(ord(ch) < 0x20 and ch not in "\n\r\t" for ch in value):
        raise InputError(f"{where} contains a control character")
    if any(ord(ch) in {0xFFFE, 0xFFFF} for ch in value):
        raise InputError(f"{where} contains a character forbidden by XML 1.0")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise InputError(f"{where} contains invalid Unicode") from exc
    return value


def _positive_int(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise InputError(f"{where} must be a positive integer")
    return value


def _enum(value: Any, where: str, choices: set[str]) -> str:
    if not isinstance(value, str) or value not in choices:
        raise InputError(f"{where} must be one of: {', '.join(sorted(choices))}")
    return value


def _repo_path(value: Any, where: str) -> str:
    path = _string(value, where, 600)
    if "\\" in path or path.startswith("/") or re.match(r"^[A-Za-z]:", path):
        raise InputError(f"{where} must be a repo-relative POSIX path")
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise InputError(f"{where} must not contain empty, '.' or '..' path segments")
    if any(ord(ch) < 0x20 for ch in path):
        raise InputError(f"{where} contains a control character")
    return path


def _duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise InputError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _validate_location(raw: Any, where: str) -> dict[str, Any]:
    item = _object(raw, where, {"path", "line"})
    return {
        "path": _repo_path(item["path"], f"{where}.path"),
        "line": _positive_int(item["line"], f"{where}.line"),
    }


def _validate_snapshot(raw: Any, where: str, feature_ids: set[str]) -> dict[str, Any]:
    required = {"revision", "coverage", "files", "edges"}
    fields = required | ({"function_paths"} if isinstance(raw, dict) and "function_paths" in raw else set())
    item = _object(raw, where, fields)
    revision = _string(item["revision"], f"{where}.revision", 300)
    coverage = _string(item["coverage"], f"{where}.coverage", 2_000)
    raw_files = _items(item["files"], f"{where}.files", MAX_FILES)
    files: list[str] = []
    file_set: set[str] = set()
    for index, raw_file in enumerate(raw_files):
        file_path = _repo_path(raw_file, f"{where}.files[{index}]")
        if file_path in file_set:
            raise InputError(f"{where}.files contains duplicate path: {file_path}")
        file_set.add(file_path)
        files.append(file_path)

    raw_edges = _items(item["edges"], f"{where}.edges", MAX_EDGES)
    edges: list[dict[str, Any]] = []
    pairs: set[tuple[str, str]] = set()
    for index, raw_edge in enumerate(raw_edges):
        edge_where = f"{where}.edges[{index}]"
        edge = _object(raw_edge, edge_where, {"feature", "file", "evidence"})
        feature = _string(edge["feature"], f"{edge_where}.feature", 200)
        file_path = _repo_path(edge["file"], f"{edge_where}.file")
        if feature not in feature_ids:
            raise InputError(f"{edge_where}.feature references unknown feature: {feature}")
        if file_path not in file_set:
            raise InputError(f"{edge_where}.file is not listed in {where}.files: {file_path}")
        pair = (feature, file_path)
        if pair in pairs:
            raise InputError(f"{where}.edges repeats feature/file pair: {feature} -> {file_path}")
        pairs.add(pair)
        raw_evidence = _items(edge["evidence"], f"{edge_where}.evidence", MAX_EVIDENCE_PER_EDGE, 1)
        evidence: list[dict[str, Any]] = []
        for evidence_index, raw_record in enumerate(raw_evidence):
            record_where = f"{edge_where}.evidence[{evidence_index}]"
            record = _object(raw_record, record_where, {"path", "line", "note", "kind"})
            evidence.append({
                "path": _repo_path(record["path"], f"{record_where}.path"),
                "line": _positive_int(record["line"], f"{record_where}.line"),
                "note": _string(record["note"], f"{record_where}.note", 2_000),
                "kind": _enum(record["kind"], f"{record_where}.kind", EDGE_KINDS),
            })
        edges.append({"feature": feature, "file": file_path, "evidence": evidence})

    result = {"revision": revision, "coverage": coverage, "files": files, "edges": edges}
    if "function_paths" in item:
        raw_paths = _items(item["function_paths"], f"{where}.function_paths", MAX_FUNCTION_PATHS)
        edge_pairs = {(edge["feature"], edge["file"]) for edge in edges}
        function_paths: list[dict[str, Any]] = []
        seen_paths: set[tuple[str, str, tuple[str, ...]]] = set()
        for index, raw_path in enumerate(raw_paths):
            path_where = f"{where}.function_paths[{index}]"
            path = _object(raw_path, path_where, {"feature", "file", "steps"})
            feature = _string(path["feature"], f"{path_where}.feature", 200)
            file_path = _repo_path(path["file"], f"{path_where}.file")
            if feature not in feature_ids:
                raise InputError(f"{path_where}.feature references unknown feature: {feature}")
            if (feature, file_path) not in edge_pairs:
                raise InputError(f"{path_where} must match an existing feature/file edge")
            raw_steps = _items(path["steps"], f"{path_where}.steps", 6, 2)
            steps = []
            for step_index, raw_step in enumerate(raw_steps):
                step_where = f"{path_where}.steps[{step_index}]"
                step = _object(raw_step, step_where, {"name", "line", "code"})
                name = _string(step["name"], f"{step_where}.name", 120)
                if name != name.strip():
                    raise InputError(f"{step_where}.name must not have leading or trailing whitespace")
                line = _positive_int(step["line"], f"{step_where}.line")
                code = _string(step["code"], f"{step_where}.code", 1_000)
                if "\n" in code or "\r" in code:
                    raise InputError(f"{step_where}.code must contain exactly one source line")
                if re.search(r"(?<![\w$])" + re.escape(name) + r"(?![\w$])", code) is None:
                    raise InputError(f"{step_where}.code must contain its function name")
                steps.append({"name": name, "line": line, "code": code})
            path_key = (feature, file_path, tuple(step["name"] for step in steps))
            if path_key in seen_paths:
                raise InputError(f"{where}.function_paths repeats a function path")
            seen_paths.add(path_key)
            function_paths.append({"feature": feature, "file": file_path, "steps": steps})
        result["function_paths"] = function_paths
    return result


def _validate_comparison(raw: Any, where: str, before: dict[str, Any], after: dict[str, Any] | None) -> dict[str, Any]:
    if after is None:
        raise InputError(f"{where} requires an actual after snapshot; do not present a proposal as completed work")
    item = _object(raw, where, {"before", "after", "benefit", "preserved"})
    result: dict[str, Any] = {
        "benefit": _string(item["benefit"], f"{where}.benefit", 700),
        "preserved": _string(item["preserved"], f"{where}.preserved", 700),
    }
    for phase, snapshot in (("before", before), ("after", after)):
        phase_where = f"{where}.{phase}"
        fields = {"summary", "snippets"}
        if isinstance(item[phase], dict) and "paths" in item[phase]:
            fields.add("paths")
        side = _object(item[phase], phase_where, fields)
        snippets = []
        for index, raw_snippet in enumerate(_items(side["snippets"], f"{phase_where}.snippets", 6, 1)):
            snippet_where = f"{phase_where}.snippets[{index}]"
            snippet = _object(raw_snippet, snippet_where, {"path", "line", "code"})
            source = _repo_path(snippet["path"], f"{snippet_where}.path")
            if source not in snapshot["files"]:
                raise InputError(f"{snippet_where}.path is not listed in {phase}.files: {source}")
            code = _string(snippet["code"], f"{snippet_where}.code", 1_000)
            if len(code.splitlines()) > 12:
                raise InputError(f"{snippet_where}.code exceeds the limit of 12 lines")
            snippets.append({"path": source, "line": _positive_int(snippet["line"], f"{snippet_where}.line"), "code": code})
        result[phase] = {"summary": _string(side["summary"], f"{phase_where}.summary", 400), "snippets": snippets}
        if "paths" in side:
            paths = []
            ids: set[str] = set()
            for index, raw_path in enumerate(_items(side["paths"], f"{phase_where}.paths", 4, 1)):
                path_where = f"{phase_where}.paths[{index}]"
                path_fields = {"id", "label", "from", "to", "value"}
                if isinstance(raw_path, dict) and "via" in raw_path:
                    path_fields.add("via")
                path = _object(raw_path, path_where, path_fields)
                path_id = _string(path["id"], f"{path_where}.id", 80)
                if path_id in ids:
                    raise InputError(f"{phase_where}.paths contains duplicate id: {path_id}")
                ids.add(path_id)
                record: dict[str, Any] = {
                    "id": path_id,
                    "label": _string(path["label"], f"{path_where}.label", 120),
                    "value": _string(path["value"], f"{path_where}.value", 100),
                }
                def endpoint_record(raw_node: Any, node_where: str) -> dict[str, Any]:
                    node = _object(raw_node, node_where, {"snippet", "label"})
                    reference = _positive_int(node["snippet"], f"{node_where}.snippet")
                    if reference > len(snippets):
                        raise InputError(f"{node_where}.snippet references a missing source excerpt")
                    return {"snippet": reference, "label": _string(node["label"], f"{node_where}.label", 120)}
                for endpoint in ("from", "to"):
                    record[endpoint] = endpoint_record(path[endpoint], f"{path_where}.{endpoint}")
                if "via" in path:
                    record["via"] = [endpoint_record(node, f"{path_where}.via[{index}]")
                                     for index, node in enumerate(_items(path["via"], f"{path_where}.via", 2, 1))]
                paths.append(record)
            result[phase]["paths"] = paths
    if ("paths" in result["before"]) != ("paths" in result["after"]):
        raise InputError(f"{where} must supply paths in both before and after, or neither")
    if "paths" in result["before"]:
        before_paths = [(path["id"], path["label"]) for path in result["before"]["paths"]]
        after_paths = [(path["id"], path["label"]) for path in result["after"]["paths"]]
        if before_paths != after_paths:
            raise InputError(f"{where} path IDs, labels and order must match across snapshots")
        for index, (before_path, after_path) in enumerate(zip(result["before"]["paths"], result["after"]["paths"], strict=True)):
            if before_path.get("via") or after_path.get("via"):
                for phase, path in (("before", before_path), ("after", after_path)):
                    sources = result[phase]["snippets"]
                    owners = [sources[node["snippet"] - 1]["path"] for node in [path["from"], *path.get("via", []), path["to"]]]
                    if len(owners) != len(set(owners)):
                        raise InputError(f"{where}.{phase}.paths[{index}] must describe distinct source owners when either phase supplies via")
    return result


def _measures(raw: Any) -> list[dict[str, Any]]:
    result = []
    labels = set()
    for index, value in enumerate(_items(raw, "measures", MAX_MEASURES, 1)):
        where = f"measures[{index}]"
        item = _object(value, where, {"label", "method", "before", "after"})
        label = _string(item["label"], f"{where}.label", 40)
        key = " ".join(label.casefold().split())
        if key in labels:
            raise InputError(f"{where}.label must be distinct within measures")
        labels.add(key)
        method = _string(item["method"], f"{where}.method", 200)
        for phase in ("before", "after"):
            count = item[phase]
            if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= MAX_COUNT:
                raise InputError(f"{where}.{phase} must be an integer from 0 to {MAX_COUNT}")
        result.append({"label": label, "before": item["before"], "after": item["after"], "method": method})
    return result


def validate_manifest(raw: Any) -> dict[str, Any]:
    fields = {"schema_version", "title", "scope", "features", "knots", "before", "after"}
    if isinstance(raw, dict) and "measures" in raw:
        fields.add("measures")
    top = _object(raw, "manifest", fields)
    version = top["schema_version"]
    if isinstance(version, bool) or version != 1 or not isinstance(version, int):
        raise InputError("schema_version must be the integer 1")

    title = _string(top["title"], "title", 300)
    scope = _string(top["scope"], "scope", 2_000)
    raw_features = _items(top["features"], "features", MAX_FEATURES, 1)
    features: list[dict[str, str]] = []
    feature_ids: set[str] = set()
    for index, raw_feature in enumerate(raw_features):
        where = f"features[{index}]"
        feature = _object(raw_feature, where, {"id", "label"})
        feature_id = _string(feature["id"], f"{where}.id", 200)
        if feature_id != feature_id.strip():
            raise InputError(f"{where}.id must not have leading or trailing whitespace")
        if feature_id in feature_ids:
            raise InputError(f"features contains duplicate id: {feature_id}")
        feature_ids.add(feature_id)
        features.append({"id": feature_id, "label": _string(feature["label"], f"{where}.label", 400)})

    before = _validate_snapshot(top["before"], "before", feature_ids)
    after = None if top["after"] is None else _validate_snapshot(top["after"], "after", feature_ids)

    if "measures" in top and after is None:
        raise InputError("measures require an observed after snapshot")
    raw_knots = _items(top["knots"], "knots", MAX_KNOTS)
    knots: list[dict[str, Any]] = []
    knot_ids: set[int] = set()
    for index, raw_knot in enumerate(raw_knots):
        where = f"knots[{index}]"
        fields = {
            "id", "category", "severity", "title", "features", "locations", "evidence", "remedy", "status", "verification"
        }
        if isinstance(raw_knot, dict) and "comparison" in raw_knot:
            fields.add("comparison")
        knot = _object(raw_knot, where, fields)
        knot_id = _positive_int(knot["id"], f"{where}.id")
        if knot_id in knot_ids:
            raise InputError(f"knots contains duplicate id: {knot_id}")
        knot_ids.add(knot_id)

        raw_knot_features = _items(knot["features"], f"{where}.features", MAX_FEATURES, 1)
        knot_features: list[str] = []
        for feature_index, feature_value in enumerate(raw_knot_features):
            feature_id = _string(feature_value, f"{where}.features[{feature_index}]", 200)
            if feature_id not in feature_ids:
                raise InputError(f"{where}.features references unknown feature: {feature_id}")
            if feature_id in knot_features:
                raise InputError(f"{where}.features contains duplicate reference: {feature_id}")
            knot_features.append(feature_id)

        raw_locations = _items(knot["locations"], f"{where}.locations", MAX_LOCATIONS_PER_KNOT, 1)
        locations = [_validate_location(loc, f"{where}.locations[{loc_index}]") for loc_index, loc in enumerate(raw_locations)]

        raw_verifications = _items(knot["verification"], f"{where}.verification", MAX_VERIFICATIONS_PER_KNOT)
        verifications: list[dict[str, str]] = []
        for check_index, raw_check in enumerate(raw_verifications):
            check_where = f"{where}.verification[{check_index}]"
            if not isinstance(raw_check, dict):
                raise InputError(f"{check_where} must be an object")
            verification_fields = {"kind", "command", "result"}
            if "note" in raw_check:
                verification_fields.add("note")
            check = _object(raw_check, check_where, verification_fields)
            record = {
                "kind": _enum(check["kind"], f"{check_where}.kind", VERIFICATION_KINDS),
                "command": _string(check["command"], f"{check_where}.command", 1_000),
                "result": _enum(check["result"], f"{check_where}.result", VERIFICATION_RESULTS),
            }
            if "note" in check:
                record["note"] = _string(check["note"], f"{check_where}.note", 2_000)
            verifications.append(record)

        knots.append({
            "id": knot_id,
            "category": _enum(knot["category"], f"{where}.category", KNOT_CATEGORIES),
            "severity": _enum(knot["severity"], f"{where}.severity", SEVERITIES),
            "title": _string(knot["title"], f"{where}.title", 500),
            "features": knot_features,
            "locations": locations,
            "evidence": _string(knot["evidence"], f"{where}.evidence", 4_000),
            "remedy": _string(knot["remedy"], f"{where}.remedy", 4_000),
            "status": _enum(knot["status"], f"{where}.status", STATUSES),
            "verification": verifications,
        })
        if "comparison" in knot:
            knots[-1]["comparison"] = _validate_comparison(knot["comparison"], f"{where}.comparison", before, after)

    for knot in knots:
        if knot["status"] != "fixed":
            continue
        if after is None:
            raise InputError(f"fixed knot #{knot['id']} requires an actual after snapshot")
        tests = [entry for entry in knot["verification"] if entry["kind"] == "tests"]
        builds = [entry for entry in knot["verification"] if entry["kind"] == "build"]
        if not tests or not all(
            entry["result"] == "pass"
            or (entry["result"] == "not-applicable" and "no tests" in entry.get("note", "").lower())
            for entry in tests
        ):
            raise InputError(f"fixed knot #{knot['id']} requires passing tests or a not-applicable test record noting 'no tests'")
        if not builds or not all(entry["result"] == "pass" for entry in builds):
            raise InputError(f"fixed knot #{knot['id']} requires a passing build record; build not-applicable is not accepted")
        if any(entry["result"] in {"fail", "blocked"} for entry in knot["verification"]):
            raise InputError(f"fixed knot #{knot['id']} cannot include a failed or blocked verification record")

    return {
        "schema_version": 1,
        "title": title,
        "scope": scope,
        "features": features,
        "knots": knots,
        "before": before,
        "after": after,
        **({"measures": _measures(top["measures"])} if "measures" in top else {}),
    }


def _load_manifest(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as stream:
            raw_bytes = stream.read(MAX_INPUT_BYTES + 1)
    except OSError as exc:
        raise FilesystemError(
            f"cannot read input file '{path}': {exc}",
            context=f"input file '{path}'",
            hint=f"Check that the file exists and is readable from {Path.cwd()}.",
        ) from exc
    if len(raw_bytes) > MAX_INPUT_BYTES:
        raise InputError(
            f"input file '{path}' exceeds the {MAX_INPUT_BYTES}-byte size limit",
            context=f"input file '{path}'",
            hint="Keep the complete evidence scope and use a renderer-supported view size.",
        )
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputError(
            f"input file '{path}' is not valid UTF-8",
            context=f"input file '{path}'",
            hint="Save the evidence manifest as UTF-8, then retry the same command.",
        ) from exc
    try:
        raw = json.loads(text, object_pairs_hook=_duplicate_keys)
    except InputError as exc:
        raise InputError(
            str(exc),
            context=f"input file '{path}'",
            hint="Correct the JSON object named in this message, then retry the same command.",
        ) from exc
    except json.JSONDecodeError as exc:
        raise InputError(
            f"invalid JSON in input file '{path}' at line {exc.lineno}, column {exc.colno}: {exc.msg}",
            context=f"input file '{path}'",
            hint=f"Correct the JSON syntax at line {exc.lineno}, column {exc.colno}, then retry.",
        ) from exc
    except RecursionError as exc:
        raise InputError(
            f"JSON in input file '{path}' is nested too deeply",
            context=f"input file '{path}'",
            hint="Reduce unnecessary nesting, then retry the same command.",
        ) from exc
    try:
        return validate_manifest(raw)
    except InputError as exc:
        raise InputError(
            str(exc),
            context=f"input file '{path}'",
            hint="Correct the named schema field, then retry the same command.",
        ) from exc


def serialize_manifest(data: dict[str, Any]) -> str:
    """Keep readable output when possible and preserve the input byte limit."""
    pretty = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if len(pretty.encode("utf-8")) <= MAX_INPUT_BYTES:
        return pretty
    compact = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if len(compact.encode("utf-8")) > MAX_INPUT_BYTES:
        raise InputError("normalized manifest exceeds the input byte limit")
    return compact
