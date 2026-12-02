"""Test identification and opening of observed processes' filesystem roots."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

from tapmap.model.appinfo import linux_package_info, linux_process_root
from tapmap.model.appinfo.app_info import AppInfo
from tapmap.model.appinfo.linux_package_info import ChecksumResult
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


# Reference filesystem tests for Docker with the host PID namespace.

_REFERENCE_PID = 1


@pytest.fixture
def host(proc_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Emulate PID 1's filesystem with a /proc and an executable at /usr/bin/app."""
    root = _filesystem(tmp_path, "host", b"host")
    (root / "proc").mkdir()
    (root / "usr" / "bin").mkdir(parents=True)
    (root / "usr" / "bin" / "app").write_bytes(b"host app")
    _start_process(proc_dir, _REFERENCE_PID, root)
    monkeypatch.setattr(linux_process_root, "_PROC_EXE_TEMPLATE", f"{proc_dir}/{{pid}}/exe")
    # The kernel reports the executable path as seen in the host filesystem.
    monkeypatch.setattr(linux_process_root.os, "readlink", lambda _path: "/usr/bin/app")
    return root


def _start_sandbox(proc_dir: Path, tmp_path: Path, pid: int, executable: Path) -> None:
    """Emulate a sandboxed process running an executable in a procfs root."""
    sandbox = tmp_path / f"sandbox-{pid}"
    sandbox.mkdir()
    _start_process(proc_dir, pid, sandbox)
    _run_executable(proc_dir, pid, executable)


def test_sandbox_running_the_reference_file_uses_the_reference_filesystem(
    proc_dir: Path, host: Path, tmp_path: Path
) -> None:
    """A sandboxed process running the reference filesystem's file gets that filesystem."""
    _start_sandbox(proc_dir, tmp_path, 101, host / "usr" / "bin" / "app")
    roots = ProcessRoots(reference_pid=_REFERENCE_PID)

    key = roots.filesystem_key(101)

    assert key is not None and key != UNAVAILABLE_FILESYSTEM
    assert _marker(roots.open_root(key)) == b"host"


def test_sandbox_running_another_file_at_the_same_path_is_unavailable(
    proc_dir: Path, host: Path, tmp_path: Path
) -> None:
    """A different executable at the same path cannot inherit the host filesystem key."""
    container = _filesystem(tmp_path, "container", b"container")
    (container / "usr" / "bin").mkdir(parents=True)
    (container / "usr" / "bin" / "app").write_bytes(b"container app")
    _start_sandbox(proc_dir, tmp_path, 101, container / "usr" / "bin" / "app")

    assert ProcessRoots(reference_pid=_REFERENCE_PID).filesystem_key(101) == UNAVAILABLE_FILESYSTEM


def test_sandbox_uses_tapmap_own_filesystem_when_it_is_the_reference(
    proc_dir: Path, host: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When PID 1 shares TapMap's root, as in default Docker, the result is TapMap's own."""
    monkeypatch.setattr(linux_process_root, "_OWN_ROOT", str(host))
    _start_sandbox(proc_dir, tmp_path, 101, host / "usr" / "bin" / "app")

    assert ProcessRoots(reference_pid=_REFERENCE_PID).filesystem_key(101) is None


def test_unreadable_reference_leaves_sandbox_roots_unchanged(
    proc_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a readable reference filesystem, a sandbox root is an ordinary foreign root."""
    monkeypatch.setattr(linux_process_root, "_PROC_EXE_TEMPLATE", f"{proc_dir}/{{pid}}/exe")
    executable = tmp_path / "app"
    executable.write_bytes(b"app")
    _start_sandbox(proc_dir, tmp_path, 101, executable)
    roots = ProcessRoots(reference_pid=_REFERENCE_PID)

    key = roots.filesystem_key(101)

    assert key is not None and key != UNAVAILABLE_FILESYSTEM
    fd = roots.open_root(key)
    try:
        assert os.path.samestat(os.fstat(fd), os.stat(tmp_path / "sandbox-101"))
    finally:
        os.close(fd)


def test_sandbox_running_another_file_does_not_inherit_a_cached_verified_identity(
    proc_dir: Path, host: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cached Verified host application is not reused for a different file at its path."""
    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.setattr(linux_package_info, "find_owning_package", lambda root_fd, path: "app")
    monkeypatch.setattr(linux_package_info, "find_desktop_name", lambda root_fd, package: "App")
    monkeypatch.setattr(linux_package_info, "find_creator", lambda root_fd, package: "Vendor")
    monkeypatch.setattr(
        linux_package_info,
        "check_executable_checksum",
        lambda root_fd, package, path: ChecksumResult.MATCH,
    )
    container = _filesystem(tmp_path, "container", b"container")
    (container / "usr" / "bin").mkdir(parents=True)
    (container / "usr" / "bin" / "app").write_bytes(b"container app")
    _start_sandbox(proc_dir, tmp_path, 101, host / "usr" / "bin" / "app")
    _start_sandbox(proc_dir, tmp_path, 102, container / "usr" / "bin" / "app")
    app_info = AppInfo(tmp_path, is_docker=True)
    genuine = [{"exe": "/usr/bin/app", "pid": 101}]
    sandboxed = [{"exe": "/usr/bin/app", "pid": 102}]
    try:
        deadline_s = time.monotonic() + 5
        while genuine[0].get("app_verification_status") is None and time.monotonic() < deadline_s:
            app_info.enrich(genuine)
            time.sleep(0.01)
        app_info.enrich(sandboxed)
    finally:
        app_info.close()

    assert genuine[0]["app_filesystem_key"] not in (None, UNAVAILABLE_FILESYSTEM)
    assert (genuine[0]["app_name"], genuine[0]["app_verification_status"]) == ("App", "verified")
    assert sandboxed[0]["app_filesystem_key"] == UNAVAILABLE_FILESYSTEM
    assert (sandboxed[0]["app_name"], sandboxed[0]["app_verification_status"]) == ("app", "unknown")
