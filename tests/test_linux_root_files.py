"""Test read-only file access confined beneath a filesystem root directory."""

from __future__ import annotations

import errno
import os
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from tapmap.model.appinfo.linux_root_files import (
    ReadLimitExceeded,
    is_missing,
    open_regular_file,
    read_directory_files,
    read_regular_file,
)

pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="confined lookup uses Linux O_PATH descriptors and /proc"
)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """Return an empty directory used as the filesystem root."""
    directory = tmp_path / "root"
    directory.mkdir()
    return directory


@pytest.fixture
def root_fd(root: Path) -> Iterator[int]:
    """Yield a directory file descriptor for root."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    yield fd
    os.close(fd)


def _write(root: Path, path: str, content: bytes) -> Path:
    """Write content to path beneath root, creating parent directories."""
    target = root / path.lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def _read_files(
    root_fd: int,
    path: str,
    suffix: str = ".list",
    *,
    max_file_size: int = 64,
    max_total_size: int = 1 << 20,
    max_entries: int = 1000,
) -> list[tuple[str, bytes]]:
    """Return everything read_directory_files yields, with generous default limits."""
    return list(
        read_directory_files(
            root_fd,
            path,
            suffix,
            max_file_size=max_file_size,
            max_total_size=max_total_size,
            max_entries=max_entries,
        )
    )


def _read(root_fd: int, path: str) -> bytes | None:
    """Return the contents read through open_regular_file, or None."""
    file = open_regular_file(root_fd, path)
    if file is None:
        return None
    with file:
        return file.read()


def test_open_regular_file_reads_a_file_beneath_the_root(root: Path, root_fd: int) -> None:
    """An absolute path is resolved relative to the root."""
    _write(root, "/var/lib/dpkg/status", b"inside")

    assert _read(root_fd, "/var/lib/dpkg/status") == b"inside"


def test_open_regular_file_none_when_missing(root_fd: int) -> None:
    """A missing file is unavailable."""
    assert _read(root_fd, "/var/lib/dpkg/status") is None


def test_absolute_symlink_target_resolves_beneath_the_root(
    root: Path, root_fd: int, tmp_path: Path
) -> None:
    """An absolute symlink target restarts at the root, never at TapMap's own root."""
    _write(root, "/opt/app/app.desktop", b"inside")
    outside = tmp_path / "outside.desktop"
    outside.write_bytes(b"outside")
    (root / "inside-link").symlink_to("/opt/app/app.desktop")
    (root / "escape-link").symlink_to(str(outside))

    assert _read(root_fd, "/inside-link") == b"inside"
    assert _read(root_fd, "/escape-link") is None


def test_parent_references_never_leave_the_root(root: Path, root_fd: int, tmp_path: Path) -> None:
    """A ".." at the root stays at the root, in paths and in relative symlink targets."""
    _write(root, "/data/file", b"inside")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "file").write_bytes(b"outside")
    (root / "data" / "link").symlink_to("../../../../data/file")

    assert _read(root_fd, "/../data/file") == b"inside"
    assert _read(root_fd, "/data/link") == b"inside"


def test_symlinked_directory_resolves_beneath_the_root(root: Path, root_fd: int) -> None:
    """A symlink in an intermediate component is followed within the root."""
    _write(root, "/opt/apps/app.desktop", b"inside")
    (root / "usr" / "share").mkdir(parents=True)
    (root / "usr" / "share" / "applications").symlink_to("/opt/apps")

    assert _read(root_fd, "/usr/share/applications/app.desktop") == b"inside"
    assert _read_files(root_fd, "/usr/share/applications", ".desktop") == [
        ("app.desktop", b"inside")
    ]


def test_symlink_loop_is_unavailable(root: Path, root_fd: int) -> None:
    """A symlink loop fails instead of recursing indefinitely."""
    (root / "a").symlink_to("/b")
    (root / "b").symlink_to("/a")

    assert _read(root_fd, "/a") is None


def test_regular_file_in_place_of_a_directory_is_unavailable(root: Path, root_fd: int) -> None:
    """A regular file used as an intermediate component is not a directory."""
    _write(root, "/var", b"not a directory")

    assert _read(root_fd, "/var/lib/dpkg/status") is None


def test_open_regular_file_rejects_a_fifo_without_blocking(root: Path, root_fd: int) -> None:
    """A FIFO is not read and does not block."""
    os.mkfifo(root / "fifo")

    assert _read(root_fd, "/fifo") is None


def test_open_regular_file_rejects_a_directory(root: Path, root_fd: int) -> None:
    """A directory is not a regular file."""
    (root / "directory").mkdir()

    assert _read(root_fd, "/directory") is None
    assert _read(root_fd, "/") is None


def test_read_regular_file_enforces_the_size_limit(root: Path, root_fd: int) -> None:
    """A file up to max_size bytes is read; a larger one is unavailable."""
    _write(root, "/exact", b"x" * 8)
    _write(root, "/larger", b"x" * 9)

    assert read_regular_file(root_fd, "/exact", 8) == b"x" * 8
    assert read_regular_file(root_fd, "/larger", 8) is None


def test_read_directory_files_yields_matching_files_in_name_order(root: Path, root_fd: int) -> None:
    """Regular files with the suffix are yielded with their contents, sorted by name."""
    _write(root, "/var/lib/dpkg/info/zstd.list", b"z")
    _write(root, "/var/lib/dpkg/info/curl.list", b"c")
    _write(root, "/var/lib/dpkg/info/curl.md5sums", b"m")

    assert _read_files(root_fd, "/var/lib/dpkg/info") == [("curl.list", b"c"), ("zstd.list", b"z")]


def test_read_directory_files_skips_symlinks_special_and_oversized_entries(
    root: Path, root_fd: int, tmp_path: Path
) -> None:
    """Symlinked, non-regular and oversized entries are skipped without blocking."""
    _write(root, "/info/regular.list", b"ok")
    _write(root, "/info/large.list", b"x" * 65)
    outside = tmp_path / "outside.list"
    outside.write_bytes(b"outside")
    (root / "info" / "link.list").symlink_to(str(outside))
    (root / "info" / "directory.list").mkdir()
    os.mkfifo(root / "info" / "fifo.list")

    assert _read_files(root_fd, "/info") == [("regular.list", b"ok")]


def test_read_directory_files_yields_nothing_when_unavailable(root: Path, root_fd: int) -> None:
    """A missing directory or a non-directory yields no entries."""
    _write(root, "/file", b"")

    assert _read_files(root_fd, "/missing") == []
    assert _read_files(root_fd, "/file") == []


def test_read_directory_files_limits_enumerated_entries(root: Path, root_fd: int) -> None:
    """Every directory entry counts toward the limit, whatever its suffix."""
    for name in ("a.list", "b.md5sums", "c.postinst", "d.conffiles"):
        _write(root, f"/info/{name}", b"")

    assert len(_read_files(root_fd, "/info", max_entries=4)) == 1
    with pytest.raises(ReadLimitExceeded):
        _read_files(root_fd, "/info", max_entries=3)


def test_read_directory_files_limits_cumulative_bytes(root: Path, root_fd: int) -> None:
    """The bytes read across all files are limited."""
    for name in ("a.list", "b.list", "c.list"):
        _write(root, f"/info/{name}", b"x" * 10)

    assert len(_read_files(root_fd, "/info", max_total_size=30)) == 3
    with pytest.raises(ReadLimitExceeded):
        _read_files(root_fd, "/info", max_total_size=25)


@pytest.fixture
def proc_fd() -> Iterator[int]:
    """Yield a directory file descriptor for /proc.

    /proc/self/status is a regular file whose reported size (0) is smaller
    than its contents, like a file that grows while being read.
    """
    fd = os.open("/proc", os.O_RDONLY | os.O_DIRECTORY)
    yield fd
    os.close(fd)


def test_size_limits_hold_for_files_larger_than_reported(proc_fd: int) -> None:
    """A file holding more than its reported size is still limited, and its bytes count."""
    assert len(read_regular_file(proc_fd, "/self/status", 1 << 20) or b"") > 64
    assert read_regular_file(proc_fd, "/self/status", 64) is None

    files = _read_files(proc_fd, "/self", "status", max_file_size=64)
    assert "status" not in [name for name, _ in files]
    with pytest.raises(ReadLimitExceeded):
        _read_files(proc_fd, "/self", "status", max_file_size=64, max_total_size=32)


def _is_waiting_in_fifo_open(thread: threading.Thread) -> bool:
    """Return True once thread waits in open() for a FIFO's other end, or False after 5 s."""
    wchan_path = f"/proc/self/task/{thread.native_id}/wchan"
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            with open(wchan_path) as wchan:
                # Linux kernel function in which a FIFO open() waits.
                if wchan.read() == "wait_for_partner":
                    return True
        except OSError:
            return False
        time.sleep(0.01)
    return False


def test_fifo_is_never_opened(root: Path, root_fd: int) -> None:
    """A FIFO is rejected without being opened, so a writer waiting for a reader stays blocked."""
    fifo = root / "info" / "fifo.list"
    fifo.parent.mkdir()
    os.mkfifo(fifo)
    writer = threading.Thread(target=lambda: os.close(os.open(fifo, os.O_WRONLY)), daemon=True)
    writer.start()
    try:
        if not _is_waiting_in_fifo_open(writer):
            pytest.skip("cannot observe a thread waiting in a FIFO open()")

        assert _read(root_fd, "/info/fifo.list") is None
        assert _read_files(root_fd, "/info") == []
        writer.join(timeout=0.2)
        assert writer.is_alive()
    finally:
        os.close(os.open(fifo, os.O_RDONLY | os.O_NONBLOCK))
        writer.join(timeout=5)


def test_resolution_closes_the_descriptor_when_fstat_fails(
    root: Path, root_fd: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A descriptor opened during path resolution is closed when fstat fails."""
    _write(root, "/file", b"x")
    before = len(os.listdir("/proc/self/fd"))

    def failing_fstat(fd: int) -> os.stat_result:
        """Fail like an I/O error."""
        raise OSError(errno.EIO, "Input/output error")

    with monkeypatch.context() as patch:
        patch.setattr(os, "fstat", failing_fstat)
        result = _read(root_fd, "/file")

    assert result is None
    assert len(os.listdir("/proc/self/fd")) == before


@pytest.mark.skipif(
    sys.platform == "linux" and os.geteuid() == 0, reason="root bypasses file permissions"
)
def test_is_missing_does_not_treat_permission_errors_as_missing(root: Path, root_fd: int) -> None:
    """A path that cannot be searched is not reported as missing."""
    _write(root, "/locked/diversions", b"")
    (root / "locked").chmod(0o000)
    try:
        assert not is_missing(root_fd, "/locked/diversions")
    finally:
        (root / "locked").chmod(0o700)


def test_is_missing_distinguishes_missing_from_existing_paths(root: Path, root_fd: int) -> None:
    """Only a path that does not exist is missing; an unresolvable one is not."""
    _write(root, "/var/lib/dpkg/diversions", b"")
    os.mkfifo(root / "fifo")

    assert is_missing(root_fd, "/var/lib/dpkg/status")
    assert is_missing(root_fd, "/missing/diversions")
    assert not is_missing(root_fd, "/var/lib/dpkg/diversions")
    assert not is_missing(root_fd, "/fifo")
    assert not is_missing(root_fd, "/var/lib/dpkg/diversions/child")


def test_read_directory_files_counts_bytes_of_a_failing_read(
    root: Path, root_fd: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bytes read before a read error count toward the limit; the file is not yielded."""
    _write(root, "/info/a.list", b"x" * 20)
    real_read = os.read
    calls: list[int] = []

    def read_then_fail(fd: int, size: int) -> bytes:
        """Return the first 10 bytes, then fail."""
        calls.append(fd)
        if len(calls) > 1:
            raise OSError(5, "Input/output error")
        return real_read(fd, 10)

    monkeypatch.setattr(os, "read", read_then_fail)

    assert _read_files(root_fd, "/info", max_total_size=10) == []
    calls.clear()
    with pytest.raises(ReadLimitExceeded):
        _read_files(root_fd, "/info", max_total_size=9)


def test_no_descriptor_is_left_open(root: Path, root_fd: int) -> None:
    """Successful, rejected and failed lookups leave no descriptor open."""
    _write(root, "/info/a.list", b"a")
    (root / "info" / "directory").mkdir()
    os.mkfifo(root / "info" / "fifo")
    (root / "loop").symlink_to("/loop")
    before = len(os.listdir("/proc/self/fd"))

    for path in ("/info/a.list", "/info/directory", "/info/fifo", "/loop", "/missing/x"):
        file = open_regular_file(root_fd, path)
        if file is not None:
            file.close()
        read_regular_file(root_fd, path, 64)
        is_missing(root_fd, path)
    _read_files(root_fd, "/info", "")

    assert len(os.listdir("/proc/self/fd")) == before
