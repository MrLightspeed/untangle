"""Check source references against local snapshots without executing them."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections import defaultdict
from pathlib import Path
from typing import Any

from .manifest import FilesystemError, InputError, SafetyError


def _source_component(path: Path, *, directory: bool) -> os.stat_result:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    ):
        raise SafetyError(f"symbolic links and reparse points are not allowed: {path}")
    if directory and not stat.S_ISDIR(info.st_mode):
        raise SafetyError(f"a source directory component is not a directory: {path}")
    if not directory and not stat.S_ISREG(info.st_mode):
        raise SafetyError("the source path is not a regular file")
    return info


def _windows_open_file_path(fd: int) -> Path:
    import ctypes
    import msvcrt
    from ctypes import wintypes

    get_path = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
    get_path.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    get_path.restype = wintypes.DWORD
    buffer = ctypes.create_unicode_buffer(32768)
    length = get_path(msvcrt.get_osfhandle(fd), buffer, len(buffer), 0)
    if length == 0:
        raise ctypes.WinError(ctypes.get_last_error())
    if length >= len(buffer):
        raise SafetyError("the opened source path exceeds the Windows path limit")
    return Path(buffer.value)


def _normal_windows_path(path: Path) -> Path:
    name = os.fspath(path)
    if name.startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + name.removeprefix("\\\\?\\UNC\\"))
    return Path(name.removeprefix("\\\\?\\"))


def _open_source_fd(path: Path) -> int:
    if os.name == "nt":
        return os.open(path, os.O_RDONLY | os.O_BINARY)

    # Open one component at a time to keep a concurrently substituted link
    # from redirecting the read. Nonblocking open lets fstat reject a FIFO.
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent_fd = os.open(path.anchor, directory_flags)
    try:
        for part in path.parts[1:-1]:
            next_fd = os.open(part, directory_flags, dir_fd=parent_fd)
            os.close(parent_fd)
            parent_fd = next_fd
        return os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
    finally:
        os.close(parent_fd)


def _read_source_lines(root: Path, relative_path: str, needed: set[int]) -> dict[int, str]:
    parts = relative_path.split("/")
    if os.name == "nt" and any(os.path.isreserved(part) for part in parts):
        raise SafetyError("the source path contains a reserved Windows name or stream")
    path = root
    for part in parts[:-1]:
        path /= part
        _source_component(path, directory=True)
    path /= parts[-1]
    expected = _source_component(path, directory=False)
    fd = _open_source_fd(path)
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(expected, opened):
            raise SafetyError("the source file changed while it was opened")
        if os.name == "nt":
            opened_path = _windows_open_file_path(fd)
            if _normal_windows_path(opened_path) != _normal_windows_path(path):
                raise SafetyError("the opened source file resolves to a different path")
        lines = {}
        last_line = max(needed)
        with open(fd, "r", encoding="utf-8", closefd=False) as stream:
            for number, line in enumerate(stream, 1):
                if "\0" in line:
                    raise InputError("the referenced source is not a UTF-8 text file")
                if number in needed:
                    lines[number] = line.removesuffix("\n")
                if number == last_line:
                    break
    finally:
        os.close(fd)
    return lines


def _excerpt_lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").replace("\r", "\n").removesuffix("\n").split("\n")


def verify_source_references(
    data: dict[str, Any], roots: dict[str, Path], *, line_digests: dict[str, str | None] | None = None
) -> None:
    """Check locations and verbatim excerpts in supplied roots for validated data."""
    for phase, requested_root in roots.items():
        snapshot = data[phase]
        if snapshot is None:
            raise InputError(
                f"--{phase}-root requires an actual {phase} snapshot",
                context=f"{phase} source root '{requested_root}'",
                hint=f"Omit --{phase}-root when {phase} is null.",
            )
        root_context = f"{phase} source root '{requested_root}'"
        root_hint = f"Use --{phase}-root with the directory for the recorded {phase} snapshot."
        try:
            root = Path(os.path.abspath(requested_root))
            for path in reversed((root, *root.parents)):
                _source_component(path, directory=True)
        except SafetyError as exc:
            raise SafetyError(str(exc), context=root_context, hint=root_hint) from exc
        except OSError as exc:
            raise FilesystemError(
                f"cannot access the source root: {exc}", context=root_context, hint=root_hint
            ) from exc

        references: dict[str, list[tuple[str, int, list[str] | None]]] = defaultdict(list)
        for index, edge in enumerate(snapshot["edges"]):
            for record in edge["evidence"]:
                references[record["path"]].append((f"edges[{index}] evidence", record["line"], None))
        for path_index, function_path in enumerate(snapshot.get("function_paths", [])):
            for step_index, step in enumerate(function_path["steps"]):
                references[function_path["file"]].append((
                    f"function_paths[{path_index}] step {step_index + 1} ({step['name']})",
                    step["line"], [step["code"]],
                ))
        for knot in data["knots"]:
            if phase == "before":
                for location in knot["locations"]:
                    references[location["path"]].append((f"knot #{knot['id']} location", location["line"], None))
            if "comparison" in knot:
                for snippet in knot["comparison"][phase]["snippets"]:
                    references[snippet["path"]].append((
                        f"knot #{knot['id']} comparison excerpt", snippet["line"], _excerpt_lines(snippet["code"])
                    ))

        digest = hashlib.sha256() if line_digests is not None and references else None
        for path in sorted(references):
            records = references[path]
            first_label, first_line, _ = records[0]
            context = f"{phase} {first_label} at {path}:{first_line}"
            hint = f"Check the recorded path and line against the snapshot supplied with --{phase}-root."
            needed = set()
            for _, line, excerpt in records:
                needed.update(range(line, line + (len(excerpt) if excerpt is not None else 1)))
            try:
                lines = _read_source_lines(root, path, needed)
            except SafetyError as exc:
                raise SafetyError(str(exc), context=context, hint=hint) from exc
            except UnicodeDecodeError as exc:
                raise InputError("the referenced source is not valid UTF-8", context=context, hint=hint) from exc
            except InputError as exc:
                raise InputError(str(exc), context=context, hint=hint) from exc
            except OSError as exc:
                raise FilesystemError(
                    f"cannot read the referenced source: {exc.strerror}", context=context, hint=hint
                ) from exc

            for label, line, excerpt in records:
                context = f"{phase} {label} at {path}:{line}"
                if line not in lines:
                    raise InputError("line is outside the source file", context=context, hint=hint)
                if excerpt is None:
                    if not lines[line].strip():
                        raise InputError("line is blank", context=context, hint=hint)
                elif [lines.get(line + offset) for offset in range(len(excerpt))] != excerpt:
                    raise InputError("comparison excerpt does not match the source", context=context, hint=hint)

            if digest is not None:
                for number in sorted(needed):
                    record = json.dumps([path, number, lines[number]], ensure_ascii=False, separators=(",", ":"))
                    digest.update((record + "\n").encode("utf-8"))
        if line_digests is not None:
            line_digests[phase] = digest.hexdigest() if digest is not None else None
