"""Filesystem-safe publication of standalone renderer artifacts."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import os
import shutil
import signal
import stat
import sys
import tempfile
from pathlib import Path
from typing import Sequence

from .manifest import FilesystemError, InputError, SafetyError

OUTPUT_NAMES = ("untangle.html", "comparison.svg", "map.json")


class TargetPlan(dict[str, Path]):
    """Paths plus the filesystem state observed before rendering."""

    def __init__(
        self,
        targets: dict[str, Path],
        expected: dict[str, os.stat_result | None],
        output_directory: os.stat_result | None,
    ) -> None:
        super().__init__(targets)
        self.expected = expected
        self.output_directory = output_directory
        # Size and mtime can both survive an in-place edit. Record content
        # before rendering and compare again before releasing any originals.
        self.digests = {
            name: _file_digest(targets[name])
            for name, info in expected.items() if info is not None
        }


class StagedFiles(dict[str, Path]):
    """Temporary artifact paths and their last verified file identities."""

    def __init__(self) -> None:
        super().__init__()
        self.identities: dict[str, os.stat_result] = {}
        self.completed: set[str] = set()


def _output_dir_path(raw_dir: str) -> Path:
    requested = Path(raw_dir).expanduser()
    if not requested.is_absolute():
        requested = Path.cwd() / requested
    output_dir = Path(os.path.abspath(requested))
    if output_dir == Path(output_dir.anchor):
        raise SafetyError(
            "output directory cannot be a filesystem root",
            context=f"output directory '{output_dir}'",
            hint="Choose a dedicated output directory below the filesystem root.",
        )
    ancestors = [output_dir, *output_dir.parents]
    for path in ancestors:
        if os.path.lexists(path):
            if path.is_symlink():
                raise SafetyError(
                    f"unsafe output directory contains a symbolic link: {path}",
                    context=f"output directory '{output_dir}'",
                    hint="Choose a directory path whose existing components are not symbolic links.",
                )
            attributes = getattr(path.lstat(), "st_file_attributes", 0)
            if attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
                raise SafetyError(
                    f"unsafe output directory contains a Windows reparse point: {path}",
                    context=f"output directory '{output_dir}'",
                    hint="Choose a regular directory path with no junctions or other reparse points.",
                )
            if path != output_dir and not path.is_dir():
                raise SafetyError(
                    f"unsafe output directory parent is not a directory: {path}",
                    context=f"output directory '{output_dir}'",
                    hint="Choose an output path below an existing directory.",
                )
    return output_dir


def _prepare_output_dir(raw_dir: str) -> Path:
    output_dir = _output_dir_path(raw_dir)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise FilesystemError(
            f"cannot create output directory '{output_dir}': {exc}",
            context=f"output directory '{output_dir}'",
            hint="Choose an accessible directory and check its parent permissions.",
        ) from exc
    _output_dir_path(str(output_dir))
    if not output_dir.is_dir():
        raise SafetyError(
            "output-dir must resolve to a regular directory",
            context=f"output directory '{output_dir}'",
            hint="Choose an output path that is a regular directory.",
        )
    return output_dir.resolve()


def _inspect_output_dir(raw_dir: str) -> Path:
    output_dir = _output_dir_path(raw_dir)
    if os.path.lexists(output_dir) and not output_dir.is_dir():
        raise SafetyError(
            f"output-dir is not a directory: {output_dir}",
            context=f"output directory '{output_dir}'",
            hint="Choose an output directory path; the renderer will place its files inside it.",
        )
    return output_dir.resolve(strict=False)


def _directory_identity(path: Path) -> os.stat_result:
    info = path.lstat()
    if (
        stat.S_ISLNK(info.st_mode)
        or not stat.S_ISDIR(info.st_mode)
        or getattr(info, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    ):
        raise SafetyError(
            f"output directory changed or is not a regular directory: {path}",
            context=f"output directory '{path}'",
            hint="Choose an ordinary output directory and preserve any files created during rendering.",
        )
    return info


def _path_identity(path: Path) -> os.stat_result | None:
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _check_output_targets(
    output_dir: Path,
    input_path: Path,
    overwrite: bool,
    *,
    names: Sequence[str] = OUTPUT_NAMES,
) -> TargetPlan:
    if len(set(names)) != len(names) or any(
        not name or name in {".", ".."} or "/" in name or "\\" in name
        for name in names
    ):
        raise InputError("output names must be unique plain filenames")
    targets = {name: output_dir / name for name in names}
    output_directory_state = _path_identity(output_dir)
    output_directory = (
        _directory_identity(output_dir) if output_directory_state is not None else None
    )
    input_resolved = input_path.resolve()
    existing: list[str] = []
    expected: dict[str, os.stat_result | None] = {}
    for name, target in targets.items():
        if target.resolve(strict=False) == input_resolved:
            raise SafetyError(
                f"unsafe output: {name} would replace the input file",
                context=f"output target '{target}'",
                hint="Choose a different --output-dir so the input file remains untouched.",
            )
        info = _path_identity(target)
        expected[name] = info
        if info is None:
            continue
        if (
            stat.S_ISLNK(info.st_mode)
            or not stat.S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        ):
            raise SafetyError(
                f"unsafe output target is not a regular file: {target}",
                context=f"output target '{target}'",
                hint="Choose a fresh --output-dir with no symbolic links or non-file targets.",
            )
        existing.append(name)
    if existing and not overwrite:
        raise SafetyError(
            f"output already exists in '{output_dir}': {', '.join(existing)}",
            context=f"output directory '{output_dir}'",
            hint=(
                "Choose a fresh --output-dir to preserve these files. If replacement is intended, "
                "verify the existing targets before explicitly adding --overwrite."
            ),
        )
    return TargetPlan(targets, expected, output_directory)


def _snapshot_targets(output_dir: Path, targets: dict[str, Path]) -> TargetPlan:
    return TargetPlan(
        targets,
        {name: _path_identity(target) for name, target in targets.items()},
        _directory_identity(output_dir),
    )


def _require_expected_state(
    path: Path, expected: os.stat_result | None, digest: bytes | None = None, *, check_change_time: bool = True,
) -> None:
    actual = _path_identity(path)
    if expected is None:
        matches = actual is None
    else:
        matches = actual is not None and _matches_file(path, expected, check_change_time=check_change_time)
        if matches and digest is not None:
            matches = _file_digest(path) == digest
    if not matches:
        raise SafetyError(
            f"output target changed during rendering; concurrent work was preserved: {path}",
            context=f"output target '{path}'",
            hint="Inspect the changed target and any named recovery copies before retrying.",
        )


def _verify_target_plan(output_dir: Path, plan: TargetPlan, *, preview: bool = False) -> None:
    if preview:
        _inspect_output_dir(str(output_dir))
        if plan.output_directory is None and _path_identity(output_dir) is None:
            return
    if plan.output_directory is None:
        raise SafetyError(
            f"output directory did not exist during preflight: {output_dir}",
            context=f"output directory '{output_dir}'",
            hint="Create the output directory through the renderer before publishing files.",
        )
    directory = _directory_identity(output_dir)
    if not os.path.samestat(directory, plan.output_directory):
        raise SafetyError(
            f"output directory changed during rendering; staged files were preserved: {output_dir}",
            context=f"output directory '{output_dir}'",
            hint="Inspect the original and replacement directories before retrying.",
        )
    for name, target in plan.items():
        _require_expected_state(target, plan.expected[name], plan.digests.get(name) if preview else None)


@contextlib.contextmanager
def _defer_sigint():
    """Finish recording file ownership before delivering a pending SIGINT."""
    previous = signal.getsignal(signal.SIGINT)
    if previous is not signal.default_int_handler:
        yield
        return
    pending = False

    def remember_interrupt(_signum, _frame):
        nonlocal pending
        pending = True

    try:
        signal.signal(signal.SIGINT, remember_interrupt)
    except ValueError:  # Only the main thread can receive Python's SIGINT exception.
        yield
        return
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)
        if pending:
            raise KeyboardInterrupt


def _stage_file(output_dir: Path, content: str, staged: dict[str, Path], name: str) -> None:
    stream = None
    try:
        with _defer_sigint():
            stream = tempfile.NamedTemporaryFile(prefix=".untangle-stage-", suffix=".tmp", dir=output_dir, delete=False)
            staged[name] = Path(stream.name)
            if isinstance(staged, StagedFiles):
                staged.identities[name] = os.fstat(stream.fileno())
        stream.write(content.encode("utf-8"))
        stream.flush()
        os.fsync(stream.fileno())
        if isinstance(staged, StagedFiles):
            staged.completed.add(name)
    finally:
        if stream is not None:
            before_close = os.fstat(stream.fileno())
            try:
                stream.close()
            finally:
                if isinstance(staged, StagedFiles):
                    with contextlib.suppress(OSError):
                        closed_path = Path(stream.name).lstat()
                        if os.path.samestat(closed_path, before_close):
                            staged.identities[name] = closed_path


def _matches_file(
    path: Path,
    expected: os.stat_result,
    *,
    check_change_time: bool = True,
) -> bool:
    try:
        current = path.lstat()
    except OSError:
        return False
    if not os.path.samestat(current, expected):
        return False
    if (current.st_size, current.st_mtime_ns) != (expected.st_size, expected.st_mtime_ns):
        return False
    # Windows exposes creation time as st_ctime, so it can differ across
    # descriptor and path stats and does not track later in-place edits.
    return (
        not check_change_time
        or sys.platform == "win32"
        or getattr(current, "st_ctime_ns", None)
        == getattr(expected, "st_ctime_ns", None)
    )


def _safe_remove(
    path: Path,
    expected: os.stat_result,
    *,
    check_change_time: bool = True,
) -> bool:
    try:
        if not _matches_file(path, expected, check_change_time=check_change_time):
            return False
        path.unlink()
        return True
    except OSError:
        return False


def _file_digest(path: Path) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags | getattr(os, "O_NONBLOCK", 0))
    try:
        opened = os.fstat(descriptor)
        current = path.lstat()
        if (
            not stat.S_ISREG(opened.st_mode)
            or stat.S_ISLNK(current.st_mode)
            or not stat.S_ISREG(current.st_mode)
            or getattr(current, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            or not os.path.samestat(opened, current)
        ):
            raise FileExistsError(errno.EEXIST, "recovery file changed while it was being checked", str(path))
        digest = hashlib.sha256()
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            while block := stream.read(shutil.COPY_BUFSIZE):
                digest.update(block)
        after = os.fstat(descriptor)
        if not _matches_file(path, after):
            raise FileExistsError(errno.EEXIST, "recovery file changed while it was being checked", str(path))
        return digest.digest()
    finally:
        os.close(descriptor)


def _copy_file_data(origin, destination) -> None:
    while block := origin.read(shutil.COPY_BUFSIZE):
        remaining = memoryview(block)
        while remaining:
            written = destination.write(remaining)
            if not written:
                raise OSError(errno.EIO, "short write while copying an output")
            remaining = remaining[written:]


def _verified_copy_state(source: Path, target: Path, destination, *, complete: bool) -> os.stat_result | None:
    expected = os.fstat(destination.fileno())
    # An in-place edit can keep the inode, and may even keep the same size.
    # Only claim the bytes at our write offset after comparing them to the source.
    if expected.st_size != destination.tell():
        return None
    with source.open("rb") as origin, target.open("rb") as current:
        if not os.path.samestat(os.fstat(current.fileno()), expected):
            return None
        remaining = expected.st_size
        while remaining:
            block = current.read(min(remaining, shutil.COPY_BUFSIZE))
            if not block or origin.read(len(block)) != block:
                return None
            remaining -= len(block)
        if complete and origin.read(1):
            return None
    return expected if _matches_file(target, expected) else None


def _copy_exclusive(source: Path, target: Path, installed: dict[Path, os.stat_result] | None = None) -> os.stat_result:
    """Copy into a new name without replacing anything, including during recovery."""
    if installed is None:
        installed = {}
    destination = None
    verified = False
    try:
        with _defer_sigint():
            # On failure no buffered bytes may be flushed over a concurrent edit.
            destination = target.open("xb", buffering=0)
            reservation = os.fstat(destination.fileno())
            if reservation.st_size:
                raise FileExistsError(errno.EEXIST, "reserved output changed during creation", str(target))
            installed[target] = reservation
        with source.open("rb") as origin:
            source_mode = stat.S_IMODE(os.fstat(origin.fileno()).st_mode)
            if hasattr(os, "fchmod"):
                os.fchmod(destination.fileno(), source_mode)
            _copy_file_data(origin, destination)
        identity = _verified_copy_state(source, target, destination, complete=True)
        if identity is None:
            raise FileExistsError(errno.EEXIST, "copied output changed while publishing", str(target))
        installed[target] = identity
        verified = True
        os.fsync(destination.fileno())
        destination.close()
        if not hasattr(os, "fchmod"):
            if not _matches_file(target, installed[target], check_change_time=False):
                raise FileExistsError(errno.EEXIST, "copied output changed while publishing", str(target))
            os.chmod(target, source_mode)
        closed_identity = target.lstat()
        if not _matches_file(target, identity, check_change_time=False):
            raise FileExistsError(errno.EEXIST, "copied output changed while publishing", str(target))
        installed[target] = closed_identity
        return installed[target]
    except BaseException:
        if not verified and destination is not None and not destination.closed and target in installed:
            with contextlib.suppress(OSError):
                partial = _verified_copy_state(source, target, destination, complete=False)
                if partial is None:
                    del installed[target]
                    print(f"render_map: preserved a changed copy at '{target}'", file=sys.stderr)
                else:
                    installed[target] = partial
        if destination is not None:
            with contextlib.suppress(OSError):
                destination.close()
        if target in installed:
            _safe_remove(target, installed[target])
        raise


def _publish_no_clobber(source: Path, target: Path, installed: dict[Path, os.stat_result]) -> None:
    expected = source.lstat()
    try:
        with _defer_sigint():
            installed[target] = expected
            os.link(source, target)
            published = target.lstat()
            if not _matches_file(target, expected, check_change_time=False):
                raise FileExistsError(
                    errno.EEXIST,
                    "staged output changed while it was being published",
                    str(target),
                )
            # Creating a hard link can update ctime on POSIX. Record the state
            # before a pending cancellation is delivered.
            installed[target] = published
    except OSError as exc:
        if exc.errno not in {errno.EPERM, errno.EACCES, errno.ENOSYS, errno.EOPNOTSUPP, errno.EXDEV, errno.EINVAL}:
            raise
        _copy_exclusive(source, target, installed)


def _restore_backup(backup: Path, target: Path) -> None:
    expected = backup.lstat()
    digest = _file_digest(backup)
    if os.name == "nt":
        # Windows rename refuses an existing destination and preserves the file metadata.
        os.rename(backup, target)
        return
    linked = False
    restored_identity: os.stat_result | None = None
    try:
        os.link(backup, target)
        linked = True
    except OSError as exc:
        if exc.errno not in {errno.EPERM, errno.EACCES, errno.ENOSYS, errno.EOPNOTSUPP, errno.EXDEV, errno.EINVAL}:
            raise
        identity = _copy_exclusive(backup, target)
        try:
            if not _matches_file(target, identity):
                raise FileExistsError(errno.EEXIST, "recovery target changed while restoring", str(target))
            if _file_digest(backup) != digest or _file_digest(target) != digest:
                raise FileExistsError(
                    errno.EEXIST,
                    "recovery file changed during restoration",
                    str(backup),
                )
            shutil.copystat(backup, target)
            restored_identity = target.lstat()
        except BaseException:
            _safe_remove(target, identity)
            raise
    if linked:
        restored_identity = expected
    if (
        not _matches_file(backup, expected, check_change_time=False)
        or restored_identity is None
        or not _matches_file(target, restored_identity, check_change_time=not linked)
        or _file_digest(backup) != digest
        or _file_digest(target) != digest
    ):
        raise FileExistsError(
            errno.EEXIST,
            "recovery file changed during restoration; both paths were preserved",
            str(backup),
        )
    backup.unlink()


def _write_outputs(output_dir: Path, targets: dict[str, Path], artifacts: dict[str, str], overwrite: bool) -> None:
    plan = targets if isinstance(targets, TargetPlan) else _snapshot_targets(output_dir, targets)
    staged = StagedFiles()
    backups: dict[
        str,
        tuple[Path, os.stat_result, os.stat_result, os.stat_result | None],
    ] = {}
    installed: dict[Path, os.stat_result] = {}
    expected = dict(plan.expected)
    # Moving or unlinking one alias also updates the inode change time on
    # Linux. Keep checking the inode, size, mtime and bytes for such aliases.
    linked_names = {
        name for name, info in expected.items() if info is not None and info.st_nlink > 1
        and any(other != name and peer is not None and os.path.samestat(info, peer)
                for other, peer in expected.items())
    }
    artifact_bytes = {name: content.encode("utf-8") for name, content in artifacts.items()}
    try:
        _verify_target_plan(output_dir, plan)
        for name in plan:
            _stage_file(output_dir, artifacts[name], staged, name)
        _verify_target_plan(output_dir, plan)
        for name, path in staged.items():
            identity = staged.identities.get(name)
            if identity is None or not _matches_file(path, identity):
                raise SafetyError(
                    f"staged output changed before publication and was preserved: {path}",
                    context=f"staged output '{path}'",
                    hint="Inspect the changed staged file before retrying.",
                )
        if overwrite:
            for name, target in plan.items():
                original = expected[name]
                if original is None:
                    continue
                _require_expected_state(
                    target, original, plan.digests[name], check_change_time=name not in linked_names,
                )
                with _defer_sigint():
                    with tempfile.NamedTemporaryFile(
                        prefix=f".untangle-backup-{name}-", suffix=".tmp", dir=output_dir, delete=False
                    ) as reservation:
                        backup = Path(reservation.name)
                        reservation_identity = os.fstat(reservation.fileno())
                        backups[name] = (backup, original, reservation_identity, None)
                if not _matches_file(backup, reservation_identity):
                    raise SafetyError(
                        f"backup reservation changed before use and was preserved: {backup}",
                        context=f"recovery copy '{backup}'",
                        hint="Inspect the recovery path before retrying.",
                    )
                os.replace(target, backup)
                moved_identity = backup.lstat()
                backups[name] = (backup, original, reservation_identity, moved_identity)
                if (
                    not _matches_file(backup, original, check_change_time=False)
                    or _file_digest(backup) != plan.digests[name]
                ):
                    raise SafetyError(
                        f"output target changed during backup and its recovery copy was preserved: {backup}",
                        context=f"recovery copy for '{target}'",
                        hint="Restore or review the named recovery copy before retrying.",
                    )
                expected[name] = None
                _require_expected_state(target, None)
        for name, target in plan.items():
            _require_expected_state(target, expected[name])
            stage_identity = staged.identities[name]
            if not _matches_file(staged[name], stage_identity):
                raise SafetyError(
                    f"staged output changed before publication and was preserved: {staged[name]}",
                    context=f"staged output '{staged[name]}'",
                    hint="Inspect the changed staged file before retrying.",
                )
            with _defer_sigint():
                _publish_no_clobber(staged[name], target, installed)
                if name in staged.identities:
                    current_stage = staged[name].lstat()
                    if os.path.samestat(current_stage, staged.identities[name]):
                        staged.identities[name] = current_stage
        for name, target in plan.items():
            if (
                not _matches_file(target, installed[target])
                or _file_digest(target) != hashlib.sha256(artifact_bytes[name]).digest()
            ):
                raise SafetyError(
                    f"published output changed before overwrite completed; previous outputs were preserved: {target}",
                    context=f"output target '{target}'",
                    hint="Inspect the changed output and its recovery copy before retrying.",
                )
    except BaseException as exc:
        for name, target in plan.items():
            identity = installed.get(target)
            if identity is None or not _matches_file(target, identity, check_change_time=False):
                continue
            try:
                unchanged_content = target.read_bytes() == artifact_bytes[name]
            except OSError:
                unchanged_content = False
            if unchanged_content:
                _safe_remove(target, identity, check_change_time=False)
        for name, (backup, original, reservation, moved) in backups.items():
            if _safe_remove(backup, reservation):
                continue
            recovery_identity = moved or original
            if (
                _matches_file(backup, recovery_identity, check_change_time=moved is not None and name not in linked_names)
                and not os.path.lexists(plan[name])
            ):
                with contextlib.suppress(OSError):
                    _restore_backup(backup, plan[name])
        retained = [
            f"{name} <- {backup}"
            for name, (backup, _, _, _) in backups.items()
            if os.path.lexists(backup)
        ]
        recovery_note = "; retained recovery copies: " + "; ".join(retained) if retained else ""
        if isinstance(exc, OSError):
            raise FilesystemError(
                f"could not write outputs in '{output_dir}': {exc}{recovery_note}",
                context=f"output directory '{output_dir}'",
                hint="Check write permissions and free space; preserve any named recovery-copy paths.",
            ) from exc
        if recovery_note:
            print(f"render_map: interrupted{recovery_note}", file=sys.stderr)
        raise
    else:
        # Publication is committed. Disposing of old backups must never trigger rollback.
        try:
            for name, (backup, _, _, moved) in backups.items():
                with contextlib.suppress(OSError):
                    check_ctime = name not in linked_names
                    if (moved is not None and _matches_file(backup, moved, check_change_time=check_ctime)
                            and _file_digest(backup) == plan.digests[name]):
                        _safe_remove(backup, moved, check_change_time=check_ctime)
        finally:
            retained = [
                f"{name} <- {backup}"
                for name, (backup, _, _, _) in backups.items()
                if os.path.lexists(backup)
            ]
            if retained:
                print("render_map: outputs published; retained recovery copies: " + "; ".join(retained), file=sys.stderr)
    finally:
        for name, path in staged.items():
            identity = staged.identities.get(name)
            if identity is None or not os.path.lexists(path):
                continue
            current_identity = _path_identity(path)
            same_inode = current_identity is not None and os.path.samestat(
                current_identity, identity
            )
            if not same_inode:
                print(f"render_map: preserved a changed staged file at '{path}'", file=sys.stderr)
                continue
            target_identity = _path_identity(plan[name])
            still_published = target_identity is not None and os.path.samestat(
                current_identity, target_identity
            )
            if still_published:
                _safe_remove(path, current_identity, check_change_time=False)
                continue
            same_file = _matches_file(path, identity, check_change_time=False)
            current = None
            if same_file:
                try:
                    current = path.read_bytes()
                except OSError:
                    current = None
            complete_match = current == artifact_bytes[name]
            partial_match = (
                name not in staged.completed
                and current is not None
                and artifact_bytes[name].startswith(current)
            )
            if same_file and (complete_match or partial_match):
                _safe_remove(path, identity, check_change_time=False)
            else:
                print(f"render_map: preserved a changed staged file at '{path}'", file=sys.stderr)


def _output_actions(targets: TargetPlan) -> list[dict[str, str]]:
    return [
        {"path": str(targets[name]), "action": "replace" if targets.expected[name] is not None else "create"}
        for name in targets
    ]
