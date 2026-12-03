"""Read-only file access confined beneath a filesystem root directory (Linux only)."""

from __future__ import annotations

import errno
import os
import stat
from collections.abc import Iterator
from typing import BinaryIO, Final

# Same limit as the Linux kernel's symlink resolution.
_MAX_SYMLINKS: Final[int] = 40
_MIN_READ_SIZE: Final[int] = 64 << 10


class ReadLimitExceeded(Exception):
    """A cumulative byte or directory entry limit was exceeded."""


def open_regular_file(root_fd: int, path: str) -> BinaryIO | None:
    """Open path beneath root_fd for binary reading if it is a regular file.

    Return None if path does not resolve to a regular file beneath the root.
    Special files are never opened for reading.
    """
    try:
        path_fd = _resolve_beneath(root_fd, path)
    except OSError:
        return None

    try:
        if not stat.S_ISREG(os.fstat(path_fd).st_mode):
            return None
        # open() owns the new descriptor, also if it fails.
        return open(_proc_fd_path(path_fd), "rb")
    except OSError:
        return None
    finally:
        os.close(path_fd)


def read_regular_file(root_fd: int, path: str, max_size: int) -> bytes | None:
    """Return the contents of a regular file beneath root_fd.

    Return None if the file is unavailable or larger than max_size bytes.
    """
    try:
        path_fd = _resolve_beneath(root_fd, path)
    except OSError:
        return None
    fd = _reopen_if_regular(path_fd)
    if fd is None:
        return None
    data, is_complete = _read_at_most(fd, max_size)
    return data if is_complete and len(data) <= max_size else None


def stat_file(root_fd: int, path: str) -> os.stat_result | None:
    """Return the status of path beneath root_fd, or None if it cannot be resolved."""
    try:
        path_fd = _resolve_beneath(root_fd, path)
    except OSError:
        return None
    try:
        return os.fstat(path_fd)
    except OSError:
        return None
    finally:
        os.close(path_fd)


def is_missing(root_fd: int, path: str) -> bool:
    """Return True if path does not exist beneath root_fd.

    Return False when path exists or its existence cannot be determined.
    """
    try:
        path_fd = _resolve_beneath(root_fd, path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    os.close(path_fd)
    return False


def read_directory_files(
    root_fd: int,
    path: str,
    suffix: str,
    *,
    max_file_size: int,
    max_total_size: int,
    max_entries: int,
) -> Iterator[tuple[str, bytes]]:
    """Yield name and contents of the regular files named *suffix in a directory beneath root_fd.

    Yield in name order. Skip symlinks, special files, files larger than
    max_file_size bytes and files that cannot be read completely. Yield
    nothing if the directory is unavailable. The cumulative limit is checked
    after each file, so up to max_file_size + 1 bytes beyond max_total_size
    can be read.

    Raises:
        ReadLimitExceeded: If the directory has more than max_entries entries,
            or the bytes read, including rejected files, exceed max_total_size.
    """
    try:
        directory_fd = _open_directory(root_fd, path)
    except OSError:
        return

    try:
        names = _entry_names(directory_fd, max_entries)
        total_bytes_read = 0
        for name in sorted(names):
            if not name.endswith(suffix):
                continue
            try:
                path_fd = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=directory_fd)
            except OSError:
                continue
            fd = _reopen_if_regular(path_fd)
            if fd is None:
                continue
            data, is_complete = _read_at_most(fd, max_file_size)
            total_bytes_read += len(data)
            if total_bytes_read > max_total_size:
                raise ReadLimitExceeded(f"More than {max_total_size} bytes read beneath {path}")
            if is_complete and len(data) <= max_file_size:
                yield name, data
    finally:
        os.close(directory_fd)


def _entry_names(directory_fd: int, max_entries: int) -> list[str]:
    """Return the entry names of an open directory.

    Raises:
        ReadLimitExceeded: If the directory has more than max_entries entries.
    """
    names: list[str] = []
    try:
        with os.scandir(directory_fd) as entries:
            for entry in entries:
                if len(names) >= max_entries:
                    raise ReadLimitExceeded(f"More than {max_entries} directory entries")
                names.append(entry.name)
    except OSError:
        return []
    return names


def _open_directory(root_fd: int, path: str) -> int:
    """Return a readable file descriptor for a directory beneath root_fd.

    Raises:
        OSError: If path does not resolve to a directory beneath the root.
    """
    path_fd = _resolve_beneath(root_fd, path)
    try:
        if not stat.S_ISDIR(os.fstat(path_fd).st_mode):
            raise NotADirectoryError(errno.ENOTDIR, "Not a directory", path)
        return _reopen(path_fd, os.O_RDONLY | os.O_DIRECTORY)
    finally:
        os.close(path_fd)


def _reopen_if_regular(path_fd: int) -> int | None:
    """Return a readable descriptor if the O_PATH descriptor path_fd refers to a regular file.

    Always close path_fd. Return None otherwise; special files are never
    opened for reading.
    """
    try:
        if not stat.S_ISREG(os.fstat(path_fd).st_mode):
            return None
        return _reopen(path_fd, os.O_RDONLY)
    except OSError:
        return None
    finally:
        os.close(path_fd)


def _reopen(path_fd: int, flags: int) -> int:
    """Open the file an O_PATH descriptor refers to, without resolving its path again."""
    return os.open(_proc_fd_path(path_fd), flags)


def _proc_fd_path(fd: int) -> str:
    """Return the /proc path that reopens descriptor fd."""
    return f"/proc/self/fd/{fd}"


def _read_at_most(fd: int, max_size: int) -> tuple[bytes, bool]:
    """Read at most max_size + 1 bytes from fd and close it.

    Return the bytes read and whether reading completed without error.
    Completed does not mean end of file was reached: data longer than
    max_size means the file holds more than max_size bytes, so callers must
    also check the length. Not completed when the file reports more than
    max_size bytes (nothing is read) or a read fails (the bytes read so far
    are returned).
    """
    chunks: list[bytes] = []
    try:
        expected_size = os.fstat(fd).st_size
        if expected_size > max_size:
            return b"", False
        remaining = max_size + 1
        # Sized by fstat: one read(max_size + 1) would allocate max_size bytes per file.
        chunk_size = max(expected_size + 1, _MIN_READ_SIZE)
        while remaining > 0 and (chunk := os.read(fd, min(remaining, chunk_size))):
            chunks.append(chunk)
            remaining -= len(chunk)
    except OSError:
        return b"".join(chunks), False
    finally:
        os.close(fd)
    return b"".join(chunks), True


def _resolve_beneath(root_fd: int, path: str) -> int:
    """Resolve path as if root_fd were "/", and return an O_PATH file descriptor for it.

    Resolve every component without following symlinks implicitly: absolute
    symlink targets restart at root_fd and ".." never leaves it.

    Raises:
        OSError: If path cannot be resolved beneath root_fd.
    """
    pending = [part for part in reversed(path.split("/")) if part not in ("", ".")]
    directories: list[int] = []
    symlink_count = 0

    try:
        while True:
            parent = directories[-1] if directories else root_fd
            if not pending:
                return os.open(".", os.O_PATH, dir_fd=parent)

            name = pending.pop()
            if name == "..":
                if directories:
                    os.close(directories.pop())
                continue

            fd = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
            try:
                mode = os.fstat(fd).st_mode
            except OSError:
                os.close(fd)
                raise
            if stat.S_ISLNK(mode):
                os.close(fd)
                symlink_count += 1
                if symlink_count > _MAX_SYMLINKS:
                    raise OSError(errno.ELOOP, "Too many symlinks", path)
                target = os.readlink(name, dir_fd=parent)
                if target.startswith("/"):
                    while directories:
                        os.close(directories.pop())
                pending.extend(
                    part for part in reversed(target.split("/")) if part not in ("", ".")
                )
                continue

            if not pending:
                return fd
            if not stat.S_ISDIR(mode):
                os.close(fd)
                raise NotADirectoryError(errno.ENOTDIR, "Not a directory", path)
            directories.append(fd)
    finally:
        for fd in directories:
            os.close(fd)
