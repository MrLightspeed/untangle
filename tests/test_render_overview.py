"""CLI regressions for large manifests and linked subsystem views."""

import contextlib
import copy
import hashlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from fixture_lifecycle import TemporaryFixture
from test_render_comparison import manifest, renderer


class RenderOverviewTests(unittest.TestCase):
    def setUp(self):
        fixture = TemporaryFixture()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)

    def run_cli(self, *args, expected=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            status = renderer.main([*map(str, args), "--json"])
        self.assertEqual(status, expected, stderr.getvalue())
        return json.loads(stdout.getvalue())

    def save(self, name, data):
        path = self.root / name
        path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        return path

    def test_overwrite_preflight_precedes_drawing(self):
        path = self.save("input.json", manifest())
        original = renderer.render_svg

        def render_while_another_writer_creates_a_file(data):
            target.write_text("concurrent edit", encoding="utf-8")
            return original(data)

        for option in ("--overwrite", "--dry-run"):
            with self.subTest(option=option):
                output = self.root / option.lstrip("-")
                output.mkdir()
                target = output / "map.json"
                with patch.object(renderer, "render_svg", side_effect=render_while_another_writer_creates_a_file):
                    result = self.run_cli(path, "--output-dir", output, option, expected=2)
                self.assertEqual(result["error"]["code"], "safety_error")
                self.assertEqual(target.read_text(encoding="utf-8"), "concurrent edit")

    def test_in_place_edit_with_same_size_and_timestamp_survives_overwrite(self):
        path = self.save("input.json", manifest())
        target = self.root / "map.json"
        target.write_bytes(b"original")
        before = target.stat()
        draw = renderer.render_svg

        def edit_while_drawing(data):
            target.write_bytes(b"modified")
            os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
            return draw(data)

        with patch.object(renderer, "render_svg", side_effect=edit_while_drawing):
            result = self.run_cli(path, "--output-dir", self.root, "--overwrite", expected=2)
        self.assertEqual(result["error"]["code"], "safety_error")
        self.assertEqual(target.read_bytes(), b"modified")
        self.assertEqual(set(self.root.iterdir()), {target, path})

    def test_large_result_remains_valid_at_the_input_limit(self):
        raw = manifest()
        raw["knots"] = []
        raw["features"] = [{"id": str(i), "label": f"Feature {i}"} for i in range(4)]
        files = [f"src/module{i}.py" for i in range(1000)]
        edges = [{"feature": feature["id"], "file": path, "evidence": [{
            "path": path, "line": 1, "kind": "direct", "note": "Defines the feature handler",
        }]} for feature in raw["features"] for path in files]
        for phase in ("before", "after"):
            raw[phase].update(files=files, edges=edges)
        self.assertGreater(len(json.dumps(raw, indent=2)), renderer.MAX_INPUT_BYTES)
        # Fill the compact document up to the precise UTF-8 byte limit. Even
        # one trailing newline would make the published evidence unusable.
        raw["title"] = "Café / 毎日"
        remaining = renderer.MAX_INPUT_BYTES - len(json.dumps(
            raw, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8"))
        self.assertGreater(remaining, 0)
        # Both snapshots share these records. Each byte added here occurs twice.
        if remaining % 2:
            raw["title"] += "!"
            remaining -= 1
        for edge in edges:
            size = min(remaining // 2, 1000)
            edge["evidence"][0]["note"] += "x" * size
            remaining -= size * 2
            if not remaining:
                break
        path = self.save("large.json", raw)
        self.assertEqual(path.stat().st_size, renderer.MAX_INPUT_BYTES)
        self.run_cli(path, "--output-dir", self.root)
        saved = self.root / "map.json"
        self.assertLessEqual(saved.stat().st_size, renderer.MAX_INPUT_BYTES)
        self.assertEqual(renderer._load_manifest(saved), raw)
        self.run_cli(saved, "--check")

    def test_linked_views_keep_all_references_without_double_counting(self):
        first = manifest()
        second = copy.deepcopy(first)
        second["scope"] = "Second view <em>shared</em>"
        for index, view in enumerate((first, second)):
            view["features"].extend({"id": f"f{index}-{i}", "label": f"Feature {i}"} for i in range(10))
            view["before"]["files"].extend(f"area{index}/file{i}.py" for i in range(1100))
        args = [self.save("first.json", first), "--subsystem", self.save("second.json", second)]
        output = self.root / "overview"
        self.run_cli(*args, "--check")
        planned = self.run_cli(*args, "--dry-run", "--output-dir", output)
        self.assertFalse(output.exists())
        actual = self.run_cli(*args, "--output-dir", output)
        self.assertEqual(planned["result"]["outputs"], actual["result"]["outputs"])
        self.assertEqual(len(list(output.iterdir())), 8)
        overview = (output / "untangle.html").read_text(encoding="utf-8")
        self.assertIn("Second view &lt;em&gt;shared&lt;/em&gt;", overview)
        index = json.loads((output / "overview.json").read_text(encoding="utf-8"))
        self.assertEqual(index["features"], 21)
        self.assertEqual(index["knots"], 1)
        self.assertEqual(index["phases"]["before"]["files"], 2200 + len(manifest()["before"]["files"]))
        self.assertEqual(index["phases"]["before"]["pairs"], len(first["before"]["edges"]))
        self.assertFalse(index["phases"]["before"]["references_checked"])
        for view, original in zip(index["views"], (first, second), strict=True):
            name = view["name"]
            self.assertIn(f'href="{name}.html"', overview)
            self.assertEqual(renderer._load_manifest(output / f"{name}.json"), original)
            canonical = json.dumps(original, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            self.assertEqual(view["evidence_sha256"], hashlib.sha256(canonical.encode("utf-8")).hexdigest())
            self.assertIn(f'untangle.html#{name}', (output / f"{name}.html").read_text(encoding="utf-8"))
        self.assertEqual(self.run_cli(*args, "--output-dir", output, expected=2)["error"]["code"], "safety_error")

    def test_rejects_conflicting_shared_identities_before_publication(self):
        first = manifest()
        path = self.save("first.json", first)
        for field in ("revision", "knot", "feature", "presence", "duplicate"):
            with self.subTest(field=field):
                other = copy.deepcopy(first)
                if field == "revision":
                    other["before"]["revision"] += " stale"
                elif field == "knot":
                    other["knots"][0]["title"] = "Different issue"
                elif field == "feature":
                    other["features"][0]["label"] = "Different feature"
                elif field == "presence":
                    other["knots"] = []
                    other["after"] = None
                result = self.run_cli(path, "--subsystem", self.save("second.json", other),
                                      "--output-dir", self.root / "unused", expected=2)
                self.assertIn("subsystem 2", result["error"]["message"])
                self.assertFalse((self.root / "unused").exists())
