"""Identify and open the filesystem root that an observed process runs in."""

from __future__ import annotations

import os
import threading
from collections import OrderedDict, deque
from typing import Final

# Filesystem key for a process whose root cannot be determined.
UNAVAILABLE_FILESYSTEM: Final[str] = "unavailable"

_PROC_DIR: Final[str] = "/proc"
_PROC_ROOT_TEMPLATE: Final[str] = "/proc/{pid}/root"
_PROC_EXE_TEMPLATE: Final[str] = "/proc/{pid}/exe"
_OWN_ROOT: Final[str] = "/"
_RECENT_PIDS_PER_FILESYSTEM: Final[int] = 8
_MAX_FILESYSTEMS: Final[int] = 64


class ProcessRoots:
    """Remember which observed processes use which filesystem root.

    Bounded: keeps the most recently seen roots and processes per root.
    Thread-safe. Holds no file descriptors between calls.
    """

    def __init__(self, reference_pid: int | None = None) -> None:
        """Create an empty registry relative to TapMap's own root.

        Match sandboxed processes against the filesystem of reference_pid, or
        TapMap's own filesystem when reference_pid is None.

        Raises:
            OSError: If TapMap's own root cannot be read.
        """
        self._own_key = _root_key(os.stat(_OWN_ROOT))
        self._reference_pid = reference_pid
        self._reference_root = (
            _OWN_ROOT if reference_pid is None else _PROC_ROOT_TEMPLATE.format(pid=reference_pid)
        )
        self._reference_key, self._procfs_device = _reference_filesystem(self._reference_root)
        self._recent_pids: OrderedDict[str, deque[int]] = OrderedDict()
        self._lock = threading.Lock()

    def filesystem_key(self, pid: int | None) -> str | None:
        """Return the key of pid's filesystem root and remember pid as one of its users.

        Return None for TapMap's own root or when pid is None, and
        UNAVAILABLE_FILESYSTEM when pid's root cannot be read. For a root in
        the reference filesystem's procfs, return the reference filesystem's
        key when pid runs the file at its executable path there, otherwise
        UNAVAILABLE_FILESYSTEM.
        """
        if pid is None:
            return None
        try:
            root_stat = os.stat(_PROC_ROOT_TEMPLATE.format(pid=pid))
        except OSError:
            return UNAVAILABLE_FILESYSTEM
        key = _root_key(root_stat)
        if key == self._own_key:
            return None
        # Some sandboxed processes use a procfs root without a package database.
        if root_stat.st_dev == self._procfs_device:
            return self._sandbox_filesystem_key(pid)

        self._remember(key, pid)
        return key

    def _sandbox_filesystem_key(self, pid: int) -> str | None:
        """Return the reference filesystem's key if pid runs the file at its executable path there.

        Return None for TapMap's own filesystem, and UNAVAILABLE_FILESYSTEM when
        that file differs or cannot be read.
        """
        exe_link = _PROC_EXE_TEMPLATE.format(pid=pid)
        try:
            reference_path = _in_root(self._reference_root, os.readlink(exe_link))
            is_same_file = os.path.samestat(os.stat(exe_link), os.stat(reference_path))
        except OSError:
            return UNAVAILABLE_FILESYSTEM
        if not is_same_file or self._reference_key is None:
            return UNAVAILABLE_FILESYSTEM
        if self._reference_pid is None or self._reference_key == self._own_key:
            return None
        self._remember(self._reference_key, self._reference_pid)
        return self._reference_key

    def _remember(self, filesystem_key: str, pid: int) -> None:
        """Remember pid as the most recent user of filesystem_key."""
        with self._lock:
            pids = self._recent_pids.setdefault(
                filesystem_key, deque(maxlen=_RECENT_PIDS_PER_FILESYSTEM)
            )
            self._recent_pids.move_to_end(filesystem_key)
            if len(self._recent_pids) > _MAX_FILESYSTEMS:
                self._recent_pids.popitem(last=False)
            if pid in pids:
                pids.remove(pid)
            pids.append(pid)

    def open_root(self, filesystem_key: str | None) -> int:
        """Return a new directory file descriptor for the root identified by filesystem_key.

        The caller closes the descriptor. Forget remembered processes that no
        longer use that root, and filesystem_key once none remain.

        Raises:
            OSError: If no remembered process still uses that root.
        """
        if filesystem_key is None:
            return os.open(_OWN_ROOT, os.O_RDONLY | os.O_DIRECTORY)

        with self._lock:
            candidates = list(reversed(self._recent_pids.get(filesystem_key, ())))

        stale_pids: list[int] = []
        try:
            for pid in candidates:
                try:
                    fd = os.open(_PROC_ROOT_TEMPLATE.format(pid=pid), os.O_RDONLY | os.O_DIRECTORY)
                except OSError:
                    stale_pids.append(pid)
                    continue
                # The pid may have exited and been reused by a process in another root.
                try:
                    is_same_root = _root_key(os.fstat(fd)) == filesystem_key
                except OSError:
                    is_same_root = False
                if is_same_root:
                    return fd
                os.close(fd)
                stale_pids.append(pid)
        finally:
            self._forget_stale_pids(filesystem_key, stale_pids)
        raise FileNotFoundError(f"No observed process uses filesystem {filesystem_key}")

    def _forget_stale_pids(self, filesystem_key: str, stale_pids: list[int]) -> None:
        """Forget stale_pids for filesystem_key, and the key once it has no pids left."""
        if not stale_pids:
            return
        with self._lock:
            pids = self._recent_pids.get(filesystem_key)
            if pids is None:
                return
            for pid in stale_pids:
                if pid in pids:
                    pids.remove(pid)
            if not pids:
                del self._recent_pids[filesystem_key]


def _reference_filesystem(reference_root: str) -> tuple[str | None, int | None]:
    """Return the filesystem key and procfs device of reference_root.

    Return (None, None) when reference_root or its /proc cannot be inspected.
    """
    try:
        key = _root_key(os.stat(reference_root))
        procfs_device = os.stat(_in_root(reference_root, _PROC_DIR)).st_dev
    except OSError:
        return None, None
    return key, procfs_device


def _in_root(root: str, path: str) -> str:
    """Return absolute path as seen through root, a TapMap path to a filesystem root."""
    return path if root == _OWN_ROOT else root + path


def _root_key(root_stat: os.stat_result) -> str:
    """Return the filesystem key for a root directory's stat result."""
    return f"{root_stat.st_dev}:{root_stat.st_ino}"
