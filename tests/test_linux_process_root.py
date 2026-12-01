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
