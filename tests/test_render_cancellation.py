"""Real-signal subprocess regressions for renderer publication cancellation."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import textwrap
import time
import unittest
from collections.abc import Callable
from pathlib import Path

from fixture_lifecycle import TemporaryFixture

sys.dont_write_bytecode = True
SCRIPT = (Path(__file__).resolve().parents[1] / "skills/untangle/scripts/render_map.py").resolve()
OUTPUT_NAMES = ("untangle.html", "comparison.svg", "map.json")
CHECKPOINT_DRIVER = textwrap.dedent(
    """
    import errno
    import importlib.util
    import os
    from pathlib import Path
    import signal
    import sys

    script, manifest, output_dir, ready = (Path(arg).resolve() for arg in sys.argv[1:5])
    overwrite, json_output = (arg == "1" for arg in sys.argv[5:7])
    operation = sys.argv[7]
    spec = importlib.util.spec_from_file_location("render_map", script)
    renderer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(renderer)

    publish = renderer.publication._publish_no_clobber
    publish_calls = 0

    def checkpoint():
        if ready.exists():
            return
        ready.write_text("ready\\n", encoding="ascii")
        if sys.stdin.buffer.read(1) != b"x":
            raise RuntimeError("missing cancellation checkpoint release")
        if os.name == "nt":
            # Exercise Python's process-local SIGINT dispatch, not a console event.
            signal.raise_signal(signal.SIGINT)

    def checkpoint_after_first_publish(source, target, installed):
        global publish_calls
        publish_calls += 1
        if publish_calls == 2:
            checkpoint()
        publish(source, target, installed)

    def after(operation_function):
        def wrapped(*args, **kwargs):
            result = operation_function(*args, **kwargs)
            checkpoint()
            return result
        return wrapped

    if operation == "publish":
        renderer.publication._publish_no_clobber = checkpoint_after_first_publish
    elif operation == "backup-replace":
        renderer.publication.os.replace = after(os.replace)
    elif operation == "link":
        renderer.publication.os.link = after(os.link)
    elif operation.startswith("fallback-"):
        real_link = os.link

        def force_fallback(source, target):
            if Path(source).name.startswith(".untangle-stage-"):
                raise OSError(errno.EOPNOTSUPP, "fixture filesystem has no hard links")
            return real_link(source, target)

        renderer.publication.os.link = force_fallback
        if operation == "fallback-open":
            real_open = Path.open

            def checkpoint_after_create(path, mode, *args, **kwargs):
                if mode == "xb" and path == output_dir / "untangle.html":
                    return after(real_open)(path, mode, *args, **kwargs)
                return real_open(path, mode, *args, **kwargs)

            Path.open = checkpoint_after_create
        elif operation == "fallback-write":
            def interrupt_partial_write(origin, destination):
                destination.write(origin.read(8))
                checkpoint()

            renderer.publication._copy_file_data = interrupt_partial_write
        elif operation == "fallback-return":
            renderer.publication._copy_exclusive = after(renderer.publication._copy_exclusive)

    arguments = [str(manifest), "--output-dir", str(output_dir)]
    if overwrite:
        arguments.append("--overwrite")
    if json_output:
        arguments.append("--json")
    raise SystemExit(renderer.main(arguments))
    """
).strip()


def manifest() -> dict[str, object]:
    return {
        "schema_version": 1,
        "title": "Cancellation fixture",
        "scope": "A minimal renderer cancellation test manifest",
        "features": [{"id": "orders", "label": "Orders"}],
        "knots": [],
        "before": {
            "revision": "fixture-before",
            "coverage": "The fixture contains no source files.",
            "files": [],
            "edges": [],
        },
        "after": None,
    }


class RenderCancellationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = TemporaryFixture()
        self.root = Path(self.temp.name).resolve()
        self.input = (self.root / "evidence.json").resolve()
        self.input.write_text(json.dumps(manifest()), encoding="utf-8")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def cancel_at_checkpoint(
        self,
        *,
        overwrite: bool = False,
        json_output: bool = False,
        before_signal: Callable[[Path], None] | None = None,
        operation: str = "publish",
        output_dir: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        output_dir = output_dir or self.root / "out"
        ready = self.root / f"{operation}.ready"
        command = [
            sys.executable,
            "-c",
            CHECKPOINT_DRIVER,
            str(SCRIPT),
            str(self.input),
            str(output_dir),
            str(ready),
            "1" if overwrite else "0",
            "1" if json_output else "0",
            operation,
        ]
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        process = subprocess.Popen(
            command,
            cwd=self.root,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        try:
            deadline = time.monotonic() + 10.0
            while not ready.is_file():
                if process.poll() is not None:
                    stdout, stderr = process.communicate(timeout=2)
                    self.fail(
                        "renderer child exited before its publication checkpoint "
                        f"(exit {process.returncode}); stdout={stdout!r}; stderr={stderr!r}"
                    )
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self.fail("renderer child did not reach its publication checkpoint within 10 seconds")
                time.sleep(min(0.01, remaining))

            if operation != "backup-replace":
                first_output = output_dir / OUTPUT_NAMES[0]
                self.assertTrue(first_output.is_file(), "the first output must exist at the checkpoint")
            if before_signal is not None:
                before_signal(output_dir)

            if os.name != "nt":
                os.kill(process.pid, signal.SIGINT)
            assert process.stdin is not None
            try:
                process.stdin.write("x")
                process.stdin.flush()
            except BrokenPipeError:
                if os.name == "nt":
                    raise

            stdout, stderr = process.communicate(timeout=10)
            return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=5)

    def assert_no_traceback(self, stderr: str) -> None:
        self.assertNotIn("Traceback (most recent call last)", stderr)
        self.assertLess(len(stderr), 2_000, stderr)

    def test_fresh_output_cancellation_removes_published_and_staged_files(self) -> None:
        completed = self.cancel_at_checkpoint()

        self.assertEqual(completed.returncode, 130, completed.stderr)
        self.assertEqual(completed.stdout, "")
        self.assertIn("render cancelled", completed.stderr)
        self.assert_no_traceback(completed.stderr)
        self.assertTrue((self.root / "out").is_dir())
        self.assertEqual(list((self.root / "out").iterdir()), [])

    def test_cancellation_immediately_after_backup_move_restores_original(self) -> None:
        output_dir = self.root / "out"
        output_dir.mkdir()
        first = output_dir / OUTPUT_NAMES[0]
        original = b"original before the backup move\n"
        first.write_bytes(original)

        def verify_move(root: Path) -> None:
            self.assertFalse(first.exists())
            backups = list(root.glob(".untangle-backup-untangle.html-*.tmp"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_bytes(), original)

        completed = self.cancel_at_checkpoint(overwrite=True, operation="backup-replace", before_signal=verify_move)

        self.assertEqual(completed.returncode, 130, completed.stderr)
        self.assert_no_traceback(completed.stderr)
        self.assertEqual(list(output_dir.iterdir()), [first])
        self.assertEqual(first.read_bytes(), original)

    def test_cancellation_at_publication_mutations_removes_unchanged_output(self) -> None:
        for operation in ("link", "fallback-open", "fallback-write", "fallback-return"):
            with self.subTest(operation=operation):
                completed = self.cancel_at_checkpoint(operation=operation)

                self.assertEqual(completed.returncode, 130, completed.stderr)
                self.assert_no_traceback(completed.stderr)
                self.assertEqual(list((self.root / "out").iterdir()), [])

    def test_edit_before_publication_helper_returns_keeps_original_in_recovery_copy(self) -> None:
        for operation in ("link", "fallback-open", "fallback-write", "fallback-return"):
            with self.subTest(operation=operation), TemporaryFixture() as directory:
                output_dir = Path(directory)
                first = output_dir / OUTPUT_NAMES[0]
                original = b"original output before cancellation\n"
                first.write_bytes(original)
                edited = b"new edit" if operation == "fallback-write" else b"user edit after publication\n"

                def edit_first_output(root: Path) -> None:
                    target = root / OUTPUT_NAMES[0]
                    if operation == "fallback-write":
                        self.assertEqual(target.stat().st_size, len(edited))
                    target.write_bytes(edited)

                completed = self.cancel_at_checkpoint(
                    overwrite=True, operation=operation, before_signal=edit_first_output, output_dir=output_dir,
                )

                self.assertEqual(completed.returncode, 130, completed.stderr)
                self.assert_no_traceback(completed.stderr)
                self.assertEqual(first.read_bytes(), edited)
                recovery_copies = list(output_dir.glob(".untangle-backup-untangle.html-*.tmp"))
                self.assertEqual(len(recovery_copies), 1)
                self.assertEqual(recovery_copies[0].read_bytes(), original)
                self.assertIn(str(recovery_copies[0]), completed.stderr)
                if operation == "fallback-write":
                    self.assertIn(str(first), completed.stderr)
                self.assertEqual(set(output_dir.iterdir()), {first, *recovery_copies})

    def test_overwrite_cancellation_restores_original_outputs_and_json_error(self) -> None:
        output_dir = (self.root / "out").resolve()
        output_dir.mkdir()
        originals = {name: f"original bytes for {name}\n".encode() for name in OUTPUT_NAMES}
        for name, content in originals.items():
            (output_dir / name).write_bytes(content)

        completed = self.cancel_at_checkpoint(overwrite=True, json_output=True)

        self.assertEqual(completed.returncode, 130, completed.stderr)
        self.assertNotEqual(completed.stderr, "")
        self.assert_no_traceback(completed.stderr)
        self.assertEqual(completed.stdout.count("\n"), 1, completed.stdout)
        envelope = json.loads(completed.stdout)
        self.assertEqual(envelope["schema_version"], 1)
        self.assertFalse(envelope["ok"])
        self.assertEqual(envelope["mode"], "error")
        self.assertEqual(envelope["error"]["code"], "cancelled")
        self.assertEqual(
            {name: (output_dir / name).read_bytes() for name in OUTPUT_NAMES},
            originals,
        )
        self.assertEqual(sorted(path.name for path in output_dir.iterdir()), sorted(OUTPUT_NAMES))

    def test_concurrent_edit_survives_with_reported_recovery_copy(self) -> None:
        output_dir = (self.root / "out").resolve()
        output_dir.mkdir()
        originals = {name: f"original bytes for {name}\n".encode() for name in OUTPUT_NAMES}
        for name, content in originals.items():
            (output_dir / name).write_bytes(content)
        concurrent_edit = b"concurrent edit made at the publication checkpoint\n"

        def edit_first_output(root: Path) -> None:
            (root / OUTPUT_NAMES[0]).write_bytes(concurrent_edit)

        completed = self.cancel_at_checkpoint(overwrite=True, before_signal=edit_first_output)

        self.assertEqual(completed.returncode, 130, completed.stderr)
        self.assertEqual(completed.stdout, "")
        self.assert_no_traceback(completed.stderr)
        self.assertEqual((output_dir / OUTPUT_NAMES[0]).read_bytes(), concurrent_edit)
        for name in OUTPUT_NAMES[1:]:
            self.assertEqual((output_dir / name).read_bytes(), originals[name])
        recovery_copies = list(output_dir.glob(".untangle-backup-untangle.html-*.tmp"))
        self.assertEqual(len(recovery_copies), 1)
        recovery_copy = recovery_copies[0].resolve()
        self.assertEqual(recovery_copy.read_bytes(), originals[OUTPUT_NAMES[0]])
        self.assertIn(str(recovery_copy), completed.stderr)


if __name__ == "__main__":
    unittest.main()
