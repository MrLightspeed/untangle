#!/usr/bin/env python3
"""Render a validated Untangle v1 evidence manifest without external packages."""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path
from typing import Any

# The example checker and other file-based callers can load this entry point
# by absolute filename, even when the skill directory is outside sys.path.
_scripts = str(Path(__file__).resolve().parent)
_package = Path(_scripts) / "untangle_renderer"
if not (_package / "__init__.py").is_file():
    raise ImportError("Missing untangle_renderer package beside render_map.py. Install the complete skill directory.")
# A file-based caller may already have imported a different installation.
# Never silently validate or publish with its cached modules.
for _name, _loaded in sys.modules.copy().items():
    if _name == "untangle_renderer" or _name.startswith("untangle_renderer."):
        _origin = getattr(_loaded, "__file__", None)
        if not _origin or Path(_origin).resolve().parent != _package:
            raise ImportError("Another untangle_renderer installation is loaded. Run this skill in a separate process.")
_previous_bytecode_setting = sys.dont_write_bytecode
sys.dont_write_bytecode = True
sys.path.insert(0, _scripts)
try:
    from untangle_renderer import publication
    from untangle_renderer.contracts import INPUT_SCHEMA, VERIFICATION_REPORT_SCHEMA, build_verification_report
    from untangle_renderer.html import render_html
    from untangle_renderer.layout import _path_location, _path_nodes, _svg_text
    from untangle_renderer.manifest import (
        MAX_INPUT_BYTES, FilesystemError, InputError, SafetyError, _load_manifest,
        serialize_manifest, validate_manifest,
    )
    from untangle_renderer.overview import collect_views, overview_artifacts
    from untangle_renderer.publication import OUTPUT_NAMES
    from untangle_renderer.routes import render_knot_routes_svg, render_path_comparison_svg
    from untangle_renderer.sources import verify_source_references
    from untangle_renderer.svg import render_svg, render_wiring_svg
finally:
    sys.path.pop(0)
    sys.dont_write_bytecode = _previous_bytecode_setting


# Retain the file-based API used by the checkout example and renderer callers.
__all__ = [
    "FilesystemError", "InputError", "SafetyError", "MAX_INPUT_BYTES", "OUTPUT_NAMES",
    "validate_manifest", "verify_source_references", "render_html", "render_svg",
    "render_wiring_svg", "render_knot_routes_svg", "render_path_comparison_svg",
    "_path_location", "_path_nodes", "_svg_text", "main",
]


class _ArgumentFailure(Exception):
    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.hint = hint


class _ParserExit(Exception):
    def __init__(self, status: int, message: str | None = None) -> None:
        super().__init__(message or "")
        self.status = status
        self.message = message or ""


class _RendererArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise _ArgumentFailure(message)

    def exit(self, status: int = 0, message: str | None = None) -> None:
        raise _ParserExit(status, message)


CLI_RESULT_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Untangle renderer CLI result",
    "oneOf": [
        {
            "type": "object",
            "required": ["schema_version", "ok", "mode", "result"],
            "additionalProperties": False,
            "properties": {
                "schema_version": {"const": 1},
                "ok": {"const": True},
                "mode": {"const": "render"},
                "result": {"$ref": "#/$defs/output-result"},
            },
        },
        {
            "type": "object",
            "required": ["schema_version", "ok", "mode", "result"],
            "additionalProperties": False,
            "properties": {
                "schema_version": {"const": 1},
                "ok": {"const": True},
                "mode": {"const": "dry-run"},
                "result": {"$ref": "#/$defs/output-result"},
            },
        },
        {
            "type": "object",
            "required": ["schema_version", "ok", "mode", "result"],
            "additionalProperties": False,
            "properties": {
                "schema_version": {"const": 1},
                "ok": {"const": True},
                "mode": {"const": "check"},
                "result": {"$ref": "#/$defs/check-result"},
            },
        },
        {
            "type": "object",
            "required": ["schema_version", "ok", "mode", "error"],
            "additionalProperties": False,
            "properties": {
                "schema_version": {"const": 1},
                "ok": {"const": False},
                "mode": {"const": "error"},
                "error": {"$ref": "#/$defs/error"},
            },
        },
    ],
    "$defs": {
        "output": {
            "type": "object",
            "required": ["path", "action"],
            "additionalProperties": False,
            "properties": {
                "path": {"type": "string"},
                "action": {"enum": ["create", "replace"]},
            },
        },
        "output-result": {
            "type": "object",
            "required": ["input", "outputs"],
            "additionalProperties": False,
            "properties": {
                "input": {"type": "string"},
                "outputs": {"type": "array", "items": {"$ref": "#/$defs/output"}},
            },
        },
        "check-result": {
            "type": "object",
            "required": ["input", "valid"],
            "additionalProperties": False,
            "properties": {
                "input": {"type": "string"},
                "valid": {"const": True},
                "verification_report": VERIFICATION_REPORT_SCHEMA,
            },
        },
        "error": {
            "type": "object",
            "required": ["code", "message", "context", "hint"],
            "additionalProperties": False,
            "properties": {
                "code": {"enum": ["input_error", "argument_error", "safety_error", "filesystem_error", "cancelled"]},
                "message": {"type": "string"},
                "context": {"type": ["string", "null"]},
                "hint": {"type": ["string", "null"]},
            },
        },
    },
}


def _json_requested(argv: list[str]) -> bool:
    for argument in argv:
        if argument == "--":
            break
        option = argument.split("=", 1)[0]
        if option == "--json" or (len(option) > 2 and "--json".startswith(option)):
            return True
    return False


def _safe_argument_message(message: str) -> str:
    if "unrecognized arguments:" in message:
        extra = message.partition("unrecognized arguments:")[2].split()
        flags = [token.split("=", 1)[0] for token in extra if token.startswith("-")]
        if flags:
            return "unrecognized option(s): " + ", ".join(flags)
        return "unexpected extra positional argument"
    if "ignored explicit argument" in message:
        option = re.search(r"argument (--[A-Za-z0-9-]+)", message)
        return f"{option.group(1)} does not take a value" if option else "an option does not take a value"
    return message


def _argument_hint(message: str, argv: list[str], parser: argparse.ArgumentParser) -> str:
    if "--input" in argv:
        return "The manifest path is positional; use python render_map.py INPUT without --input."
    if "unrecognized arguments:" in message:
        extra = message.partition("unrecognized arguments:")[2].split()
        for token in extra:
            if token == "--input":
                return "The manifest path is positional; use python render_map.py INPUT without --input."
            if not token.startswith("-"):
                return "If the extra path is an output folder, pass it with --output-dir; --dry-run shows the three filenames."
            option = token.split("=", 1)[0]
            matches = difflib.get_close_matches(option, parser._option_string_actions, n=1, cutoff=0.58)
            if matches:
                return f"Use {matches[0]} instead of {option}; keep the remaining arguments unchanged."
    if "required: input" in message or "input manifest path is required" in message:
        return "Add the manifest as the positional input: python render_map.py PATH_TO_MANIFEST. Run python render_map.py --help for examples."
    expected_value = re.search(r"argument (--[A-Za-z0-9-]+): expected one argument", message)
    if expected_value:
        return f"Provide a value after {expected_value.group(1)}; run python render_map.py --help for examples."
    return "Run python render_map.py --help for valid options and examples."


def _emit_json(value: dict[str, Any]) -> None:
    print(json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True))


def _emit_cli_error(error: InputError, *, json_output: bool) -> None:
    print(f"render_map: error: {error}", file=sys.stderr)
    if error.context:
        print(f"  context: {error.context}", file=sys.stderr)
    if error.hint:
        print(f"  hint: {error.hint}", file=sys.stderr)
    if json_output:
        _emit_json({
            "schema_version": 1,
            "ok": False,
            "mode": "error",
            "error": {
                "code": error.code,
                "message": str(error),
                "context": error.context,
                "hint": error.hint,
            },
        })


def _source_root_arg(value: str) -> Path:
    if value == "":
        raise argparse.ArgumentTypeError("provide a non-empty snapshot directory")
    return Path(value)


def _renderer_parser() -> _RendererArgumentParser:
    epilog = """Examples:
  python render_map.py evidence.json --output-dir map-before
  python render_map.py evidence.json --check
  python render_map.py evidence.json --check --before-root snapshot-before --after-root snapshot-after
  python render_map.py evidence.json --dry-run --output-dir map-after
  python render_map.py evidence.json --dry-run --overwrite --output-dir map-after
  python render_map.py evidence.json --json
  python render_map.py --schema
  python render_map.py --input-schema
  python render_map.py evidence.json --check --json --report --before-root snapshot-before
  python render_map.py orders.json --subsystem billing.json --output-dir overview

Exit status: 0 for success or help; 2 for input, argument, safety, or filesystem errors; 130 for cancellation.
--json writes one schema_version 1 result to stdout; diagnostics go to stderr.
--help always prints bounded text, including when --json is also present.
--schema prints the standalone JSON Schema for --json results and needs no input.
--check validates without rendering or creating output paths.
--before-root and --after-root optionally verify source references for the supplied snapshots.
--dry-run renders in memory and checks output safety without creating or writing files.
--overwrite is opt-in; --dry-run --overwrite previews replacement actions without replacing files."""
    parser = _RendererArgumentParser(
        prog="python render_map.py",
        description="Validate and render a standalone Untangle v1 wiring map.",
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("input", nargs="?", help="UTF-8 JSON evidence manifest (positional)")
    parser.add_argument("--output-dir", default=None, help="output directory (default: current directory)")
    parser.add_argument("--overwrite", action="store_true", help="replace only untangle.html, comparison.svg and map.json")
    parser.add_argument("--check", "--validate-only", dest="check", action="store_true", help="validate input only; do not render or write files")
    parser.add_argument("--dry-run", action="store_true", help="validate and preview all output paths without writing")
    parser.add_argument("--before-root", metavar="DIR", type=_source_root_arg, help="verify evidence locations and excerpts against this before snapshot")
    parser.add_argument("--after-root", metavar="DIR", type=_source_root_arg, help="verify evidence locations and excerpts against this after snapshot")
    parser.add_argument("--json", action="store_true", help="emit one versioned JSON result; errors keep diagnostics on stderr")
    parser.add_argument("--subsystem", action="append", metavar="MANIFEST", default=[], help="add a subsystem to a linked repository overview (repeatable, fresh outputs only)")
    parser.add_argument("--report", action="store_true", help="include source verification details with --check --json")
    parser.add_argument("--input-schema", action="store_true", help="print the structural JSON Schema for version 1 manifests")
    parser.add_argument("--schema", action="store_true", help="print the JSON Schema for --json results without reading input")
    return parser


def _resolve_input_path(raw_input: str) -> Path:
    candidate = Path(raw_input)
    try:
        candidate = candidate.expanduser()
        input_path = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise FilesystemError(
            f"cannot access input file '{candidate}': {exc}",
            context=f"input file '{candidate}'",
            hint=f"Current directory is {Path.cwd()}; check the relative path or pass the input file's absolute path.",
        ) from exc
    if not input_path.is_file():
        raise InputError(
            f"input must be a regular file: '{input_path}'",
            context=f"input file '{input_path}'",
            hint="Pass the path to a regular UTF-8 JSON evidence manifest.",
        )
    return input_path


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    json_output = _json_requested(arguments)
    parser = _renderer_parser()
    try:
        # Keep --input as a diagnosed mistake, not an abbreviation of --input-schema.
        options = arguments[:arguments.index("--")] if "--" in arguments else arguments
        if "--help" in options or "-h" in options:
            parser.print_help()
            return 0
        if "--input" in options:
            raise _ArgumentFailure("unrecognized arguments: --input")
        args = parser.parse_args(arguments)
    except _ParserExit as exc:
        if exc.status == 0:
            sys.stdout.write(exc.message)
            return 0
        error = InputError(str(exc), code="argument_error", context="command line", hint="Run python render_map.py --help for valid options.")
        _emit_cli_error(error, json_output=json_output)
        return 2
    except _ArgumentFailure as exc:
        message = _safe_argument_message(str(exc))
        error = InputError(
            message,
            code="argument_error",
            context="command line",
            hint=_argument_hint(str(exc), arguments, parser),
        )
        _emit_cli_error(error, json_output=json_output)
        return 2

    roots = {
        phase: root
        for phase, root in (("before", args.before_root), ("after", args.after_root))
        if root is not None
    }
    if args.schema or args.input_schema:
        option = "--schema" if args.schema else "--input-schema"
        conflicting = (args.json or args.check or args.dry_run or args.overwrite or args.report
                       or args.input is not None or args.output_dir is not None or roots
                       or (args.schema and args.input_schema) or args.subsystem)
        if conflicting:
            error = InputError(
                f"{option} cannot be combined with an input, output, or operation flag",
                code="argument_error",
                context="command line",
                hint=f"Run python render_map.py {option} by itself; remove --json because the schema is already JSON.",
            )
            _emit_cli_error(error, json_output=json_output)
            return 2
        print(json.dumps(INPUT_SCHEMA if args.input_schema else CLI_RESULT_SCHEMA, ensure_ascii=True, indent=2, sort_keys=True))
        return 0

    if args.report and not (args.check and args.json):
        _emit_cli_error(InputError(
            "--report requires --check --json", code="argument_error", context="command line",
            hint="Add --check --json to include the source verification report.",
        ), json_output=json_output)
        return 2

    if args.subsystem and (args.overwrite or args.report):
        _emit_cli_error(InputError(
            "--subsystem cannot be combined with --overwrite or --report",
            code="argument_error", context="command line",
            hint="Choose a fresh overview directory. Request verification reports per manifest.",
        ), json_output=json_output)
        return 2

    if args.check and args.dry_run:
        error = InputError(
            "--check and --dry-run are mutually exclusive",
            code="argument_error",
            context="command line",
            hint="Remove --dry-run to validate only, or remove --check to preview output paths.",
        )
        _emit_cli_error(error, json_output=json_output)
        return 2
    if args.check and (args.output_dir is not None or args.overwrite):
        error = InputError(
            "--check does not accept output options",
            code="argument_error",
            context="command line",
            hint="Remove --output-dir and --overwrite to validate without rendering.",
        )
        _emit_cli_error(error, json_output=json_output)
        return 2
    if args.input is None:
        error = InputError(
            "the input manifest path is required",
            code="argument_error",
            context="command line",
            hint="Add the manifest as the positional input: python render_map.py PATH_TO_MANIFEST. Run python render_map.py --help for examples.",
        )
        _emit_cli_error(error, json_output=json_output)
        return 2

    try:
        input_path = _resolve_input_path(args.input)
        data = _load_manifest(input_path)
        views = [data, *(_load_manifest(_resolve_input_path(name)) for name in args.subsystem)]
        index = collect_views(views, set(roots)) if args.subsystem else None
        line_digests = {}
        for view in views:
            verify_source_references(view, roots, line_digests=line_digests if args.report else None)
        if args.check:
            if json_output:
                result = {"input": str(input_path), "valid": True}
                if args.report:
                    result["verification_report"] = build_verification_report(data, line_digests)
                _emit_json({
                    "schema_version": 1,
                    "ok": True,
                    "mode": "check",
                    "result": result,
                })
            else:
                print(f"Valid input: {input_path}")
            return 0

        raw_output_dir = args.output_dir if args.output_dir is not None else "."
        inspect_dir = publication._inspect_output_dir if args.dry_run else publication._prepare_output_dir
        output_dir = inspect_dir(raw_output_dir)
        if index is not None:
            artifacts = overview_artifacts(views, index, set(roots))
            targets = publication._check_output_targets(output_dir, input_path, False, names=tuple(artifacts))
        else:
            targets = publication._check_output_targets(output_dir, input_path, args.overwrite)
            svg = render_svg(data)
            page = render_html(data, svg, checked=set(roots))
            artifacts = {"untangle.html": page, "comparison.svg": svg + "\n",
                         "map.json": serialize_manifest(data)}
        if args.dry_run:
            publication._verify_target_plan(output_dir, targets, preview=True)
        actions = publication._output_actions(targets)
        if args.dry_run:
            if json_output:
                _emit_json({
                    "schema_version": 1,
                    "ok": True,
                    "mode": "dry-run",
                    "result": {"input": str(input_path), "outputs": actions},
                })
            else:
                print("Plan (no files written):")
                for action in actions:
                    print(f"{action['action'].upper():7} {action['path']}")
            return 0

        publication._write_outputs(output_dir, targets, artifacts, args.overwrite)
    except InputError as exc:
        _emit_cli_error(exc, json_output=json_output)
        return 2
    except KeyboardInterrupt:
        error = InputError(
            "render cancelled",
            code="cancelled",
            context=f"input file '{args.input}', output directory '{args.output_dir or '.'}'",
            hint=(
                "Inspect the outputs and any reported recovery copies before retrying. "
                "Run python render_map.py --help for validation and dry-run commands."
            ),
        )
        _emit_cli_error(error, json_output=json_output)
        return 130
    except OSError as exc:
        error = FilesystemError(
            f"filesystem operation failed: {exc}",
            context="renderer input or output filesystem",
            hint="Check input/output path permissions and available space, then retry.",
        )
        _emit_cli_error(error, json_output=json_output)
        return 2
    except ValueError as exc:
        error = InputError(
            str(exc),
            context="renderer input or output",
            hint="Review the named input fields and output path, then retry.",
        )
        _emit_cli_error(error, json_output=json_output)
        return 2

    if json_output:
        _emit_json({
            "schema_version": 1,
            "ok": True,
            "mode": "render",
            "result": {"input": str(input_path), "outputs": actions},
        })
    else:
        print("Rendered: " + ", ".join(str(targets[name]) for name in targets))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
