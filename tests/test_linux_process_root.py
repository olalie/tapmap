"""Test identification and opening of observed processes' filesystem roots."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from tapmap.model.appinfo import linux_process_root
from tapmap.model.appinfo.linux_process_root import UNAVAILABLE_FILESYSTEM, ProcessRoots

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="process roots use POSIX directory file descriptors"
)


@pytest.fixture
def proc_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point /proc/<pid>/root lookups at <tmp>/proc/<pid>/root."""
    directory = tmp_path / "proc"
    directory.mkdir()
    monkeypatch.setattr(linux_process_root, "_PROC_ROOT_TEMPLATE", f"{directory}/{{pid}}/root")
    return directory


def _filesystem(tmp_path: Path, name: str, marker: bytes) -> Path:
    """Create a filesystem root directory containing a marker file."""
    root = tmp_path / name
    root.mkdir()
    (root / "marker").write_bytes(marker)
    return root


def _start_process(proc_dir: Path, pid: int, root: Path) -> None:
    """Emulate process pid running in root."""
    (proc_dir / str(pid)).mkdir(exist_ok=True)
    (proc_dir / str(pid) / "root").symlink_to(root)


def _exit_process(proc_dir: Path, pid: int) -> None:
    """Emulate process pid exiting."""
    (proc_dir / str(pid) / "root").unlink()


def _marker(fd: int) -> bytes:
    """Return the marker file contents beneath fd, then close fd."""
    try:
        with open(os.open("marker", os.O_RDONLY, dir_fd=fd), "rb") as marker:
            return marker.read()
    finally:
        os.close(fd)


def test_own_and_unspecified_processes_use_tapmap_own_filesystem() -> None:
    """TapMap's own process and a missing pid map to TapMap's own filesystem."""
    roots = ProcessRoots()

    if sys.platform == "linux":
        assert roots.filesystem_key(os.getpid()) is None
    assert roots.filesystem_key(None) is None


def test_open_root_for_own_filesystem_opens_tapmap_root() -> None:
    """The None key opens TapMap's own root directory."""
    fd = ProcessRoots().open_root(None)
    try:
        assert os.path.samestat(os.fstat(fd), os.stat("/"))
    finally:
        os.close(fd)


def test_unreadable_process_root_is_unavailable(proc_dir: Path) -> None:
    """A process whose root cannot be read has no usable filesystem."""
    roots = ProcessRoots()

    assert roots.filesystem_key(101) == UNAVAILABLE_FILESYSTEM
    with pytest.raises(OSError):
        roots.open_root(UNAVAILABLE_FILESYSTEM)


def test_foreign_root_is_identified_and_opened(proc_dir: Path, tmp_path: Path) -> None:
    """Processes sharing a foreign root share one key that opens that root."""
    container = _filesystem(tmp_path, "container", b"container")
    _start_process(proc_dir, 101, container)
    _start_process(proc_dir, 102, container)
    roots = ProcessRoots()

    key = roots.filesystem_key(101)

    assert key is not None and key != UNAVAILABLE_FILESYSTEM
    assert roots.filesystem_key(102) == key
    assert _marker(roots.open_root(key)) == b"container"


def test_open_root_uses_another_process_after_the_latest_exits(
    proc_dir: Path, tmp_path: Path
) -> None:
    """The root stays available while any remembered process still uses it."""
    container = _filesystem(tmp_path, "container", b"container")
    _start_process(proc_dir, 101, container)
    _start_process(proc_dir, 102, container)
    roots = ProcessRoots()
    roots.filesystem_key(101)
    key = roots.filesystem_key(102)

    _exit_process(proc_dir, 102)

    assert _marker(roots.open_root(key)) == b"container"


def test_open_root_rejects_a_pid_reused_in_another_root(proc_dir: Path, tmp_path: Path) -> None:
    """A remembered pid now running in a different root is never used for the old key."""
    container = _filesystem(tmp_path, "container", b"container")
    other = _filesystem(tmp_path, "other", b"other")
    _start_process(proc_dir, 101, container)
    roots = ProcessRoots()
    key = roots.filesystem_key(101)

    _exit_process(proc_dir, 101)
    _start_process(proc_dir, 101, other)

    with pytest.raises(OSError):
        roots.open_root(key)
    assert roots.filesystem_key(101) != key


def test_only_the_most_recently_registered_filesystems_are_remembered(
    proc_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The least recently registered filesystem is forgotten beyond the limit."""
    monkeypatch.setattr(linux_process_root, "_MAX_FILESYSTEMS", 2)
    for pid, name in ((101, "first"), (102, "second"), (103, "third")):
        _start_process(proc_dir, pid, _filesystem(tmp_path, name, name.encode()))
    roots = ProcessRoots()
    first = roots.filesystem_key(101)
    second = roots.filesystem_key(102)
    roots.filesystem_key(101)
    third = roots.filesystem_key(103)

    assert _marker(roots.open_root(first)) == b"first"
    assert _marker(roots.open_root(third)) == b"third"
    with pytest.raises(OSError):
        roots.open_root(second)


def test_forgetting_stale_pids_keeps_pids_registered_meanwhile(
    proc_dir: Path, tmp_path: Path
) -> None:
    """Only the pids found stale are forgotten, not the filesystem with a newer pid."""
    container = _filesystem(tmp_path, "container", b"container")
    _start_process(proc_dir, 101, container)
    _start_process(proc_dir, 102, container)
    roots = ProcessRoots()
    key = roots.filesystem_key(101)
    _exit_process(proc_dir, 101)
    roots.filesystem_key(102)

    roots._forget_stale_pids(key, [101])

    assert _marker(roots.open_root(key)) == b"container"


def test_only_the_most_recent_pids_of_a_filesystem_are_remembered(
    proc_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Beyond the per-filesystem limit, the oldest remembered pid is forgotten."""
    monkeypatch.setattr(linux_process_root, "_RECENT_PIDS_PER_FILESYSTEM", 2)
    container = _filesystem(tmp_path, "container", b"container")
    for pid in (101, 102, 103):
        _start_process(proc_dir, pid, container)
    roots = ProcessRoots()
    key = roots.filesystem_key(101)
    roots.filesystem_key(102)
    roots.filesystem_key(103)

    _exit_process(proc_dir, 102)
    _exit_process(proc_dir, 103)

    with pytest.raises(OSError):
        roots.open_root(key)


@pytest.fixture
def procfs(proc_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Treat tmp_path as TapMap's procfs and point /proc/<pid>/exe at <tmp>/proc/<pid>/exe."""
    monkeypatch.setattr(linux_process_root, "_PROC_DIR", str(tmp_path))
    monkeypatch.setattr(linux_process_root, "_PROC_EXE_TEMPLATE", f"{proc_dir}/{{pid}}/exe")
    sandbox = tmp_path / "fdinfo"
    sandbox.mkdir()
    return sandbox


def _run_executable(proc_dir: Path, pid: int, executable: Path) -> None:
    """Emulate process pid running executable."""
    (proc_dir / str(pid) / "exe").symlink_to(executable)


def test_procfs_root_running_the_file_at_its_path_uses_tapmap_own_filesystem(
    proc_dir: Path, procfs: Path, tmp_path: Path
) -> None:
    """A sandboxed process running the file at its executable path uses TapMap's filesystem."""
    executable = tmp_path / "firefox"
    executable.write_bytes(b"firefox")
    _start_process(proc_dir, 101, procfs)
    _run_executable(proc_dir, 101, executable)

    assert ProcessRoots().filesystem_key(101) is None


def test_procfs_root_running_another_file_is_unavailable(
    proc_dir: Path, procfs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sandboxed process whose executable differs from the file at its path is unavailable."""
    executed = tmp_path / "executed-firefox"
    executed.write_bytes(b"executed firefox")
    at_path = tmp_path / "firefox"
    at_path.write_bytes(b"host firefox")
    _start_process(proc_dir, 101, procfs)
    _run_executable(proc_dir, 101, executed)
    # The kernel reports the executable path, which TapMap resolves in its own filesystem.
    monkeypatch.setattr(linux_process_root.os, "readlink", lambda _path: str(at_path))

    assert ProcessRoots().filesystem_key(101) == UNAVAILABLE_FILESYSTEM


def test_procfs_root_with_missing_executable_is_unavailable(proc_dir: Path, procfs: Path) -> None:
    """A sandboxed process without an executable link is unavailable."""
    _start_process(proc_dir, 101, procfs)

    assert ProcessRoots().filesystem_key(101) == UNAVAILABLE_FILESYSTEM


def test_root_outside_procfs_keeps_its_filesystem_even_for_the_same_executable(
    proc_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A foreign root running a file shared with TapMap's filesystem keeps its own key."""
    monkeypatch.setattr(linux_process_root, "_PROC_EXE_TEMPLATE", f"{proc_dir}/{{pid}}/exe")
    container = _filesystem(tmp_path, "container", b"container")
    executable = tmp_path / "firefox"
    executable.write_bytes(b"firefox")
    _start_process(proc_dir, 101, container)
    _run_executable(proc_dir, 101, executable)
    roots = ProcessRoots()

    key = roots.filesystem_key(101)

    assert key is not None and key != UNAVAILABLE_FILESYSTEM
    assert _marker(roots.open_root(key)) == b"container"


def test_missing_procfs_leaves_foreign_roots_unchanged(
    proc_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without /proc in TapMap's filesystem, foreign roots keep their own keys."""
    monkeypatch.setattr(linux_process_root, "_PROC_DIR", str(tmp_path / "missing"))
    container = _filesystem(tmp_path, "container", b"container")
    _start_process(proc_dir, 101, container)
    roots = ProcessRoots()

    key = roots.filesystem_key(101)

    assert _marker(roots.open_root(key)) == b"container"


def test_uninspectable_procfs_leaves_foreign_roots_unchanged(
    proc_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When /proc cannot be inspected, foreign roots keep their own keys."""
    not_a_directory = tmp_path / "file"
    not_a_directory.write_bytes(b"")
    monkeypatch.setattr(linux_process_root, "_PROC_DIR", str(not_a_directory / "proc"))
    container = _filesystem(tmp_path, "container", b"container")
    _start_process(proc_dir, 101, container)
    roots = ProcessRoots()

    key = roots.filesystem_key(101)

    assert _marker(roots.open_root(key)) == b"container"
