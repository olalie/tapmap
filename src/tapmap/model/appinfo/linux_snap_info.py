"""Read Snap revision information from the mount table and from snapd."""

from __future__ import annotations

import http.client
import io
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Final
from urllib.parse import quote, urlencode

from .linux_package_info import _clean_text

_SNAP_DIR: Final[str] = "/snap"
_MOUNTINFO: Final[str] = "/proc/self/mountinfo"
_REFERENCE_ROOT_TEMPLATE: Final[str] = "/proc/{pid}/root"
_REFERENCE_MOUNTINFO_TEMPLATE: Final[str] = "/proc/{pid}/mountinfo"
_SNAPD_SOCKET: Final[str] = "/run/snapd.socket"
# The conventional unprivileged "nobody" user and group.
_UNPRIVILEGED_ID: Final[int] = 65534
_SNAPD_TIMEOUT_S: Final[float] = 1.0
_SNAPD_COOLDOWN_S: Final[float] = 60.0
_MAX_RESPONSE_BYTES: Final[int] = 256 * 1024
_RECEIVE_CHUNK_BYTES: Final[int] = 64 * 1024
_MAX_CACHED_REVISIONS: Final[int] = 64

_INSTANCE_PATTERN: Final = re.compile(r"[a-z0-9][a-z0-9-]*(?:_[a-z0-9]+)?")
_REVISION_PATTERN: Final = re.compile(r"x?[0-9]+")
_MOUNTINFO_ESCAPE: Final = re.compile(r"\\([0-7]{3})")


@dataclass(frozen=True)
class SnapRevision:
    """A revision of a Snap instance."""

    instance: str
    revision: str

    @property
    def is_local(self) -> bool:
        """Return True for a revision installed without the Snap Store."""
        return self.revision.startswith("x")


@dataclass(frozen=True)
class SnapInfo:
    """Snap metadata reported by snapd, including publisher information when available."""

    name: str
    snap_id: str | None
    publisher_id: str | None
    publisher_name: str | None
    publisher_validation: str | None


class SnapdUnavailable(Exception):
    """snapd could not be reached or did not respond in time."""


class SnapdResponseError(Exception):
    """snapd returned a response that cannot be used."""


def find_snap_revision(exe_path: str, reference_pid: int | None = None) -> SnapRevision | None:
    """Return the Snap revision that exe_path belongs to in the reference filesystem.

    The reference filesystem is reference_pid's, or TapMap's own when
    reference_pid is None. Require exe_path to be /snap/<instance>/<revision>/...,
    that directory to be a read-only squashfs mount point, and exe_path to
    exist on that mount. Return None otherwise.
    """
    revision = _parse_snap_path(exe_path)
    if revision is None:
        return None
    root, mountinfo_path = (
        ("", _MOUNTINFO)
        if reference_pid is None
        else (
            _REFERENCE_ROOT_TEMPLATE.format(pid=reference_pid),
            _REFERENCE_MOUNTINFO_TEMPLATE.format(pid=reference_pid),
        )
    )
    mount_point = os.path.join(_SNAP_DIR, revision.instance, revision.revision)
    try:
        mount_device = _device(root + mount_point)
        is_mount_point = mount_device != _device(root + os.path.dirname(mount_point))
        is_on_mount = _device(root + exe_path) == mount_device
        with open(mountinfo_path, "rb") as mountinfo:
            mount_table = mountinfo.read()
    except OSError:
        return None
    if is_mount_point and is_on_mount and _is_read_only_squashfs(mount_table, mount_point):
        return revision
    return None


def snapd_socket_path(reference_pid: int | None = None) -> str:
    """Return the path of snapd's socket in reference_pid's filesystem, or TapMap's own."""
    if reference_pid is None:
        return _SNAPD_SOCKET
    return _REFERENCE_ROOT_TEMPLATE.format(pid=reference_pid) + _SNAPD_SOCKET


def _parse_snap_path(exe_path: str) -> SnapRevision | None:
    """Return the instance and revision named by a /snap/<instance>/<revision>/... path."""
    try:
        parts = PurePosixPath(exe_path).relative_to(_SNAP_DIR).parts
    except ValueError:
        return None
    if len(parts) < 3:
        return None
    instance, revision = parts[0], parts[1]
    if not _INSTANCE_PATTERN.fullmatch(instance) or not _REVISION_PATTERN.fullmatch(revision):
        return None
    return SnapRevision(instance=instance, revision=revision)


def _device(path: str) -> int:
    """Return the device of the file at path."""
    return os.stat(path).st_dev


def _is_read_only_squashfs(mount_table: bytes, mount_point: str) -> bool:
    """Return True if the last mountinfo entry for mount_point is a read-only squashfs."""
    is_read_only_squashfs = False
    for line in mount_table.splitlines():
        fields = os.fsdecode(line).split(" ")
        if "-" not in fields:
            continue
        separator = fields.index("-")
        if separator < 6 or separator + 1 >= len(fields):
            continue
        if _unescape_mountinfo(fields[4]) != mount_point:
            continue
        # Treat the last matching mount entry as the visible mount.
        is_read_only_squashfs = fields[separator + 1] == "squashfs" and "ro" in fields[5].split(",")
    return is_read_only_squashfs


def _unescape_mountinfo(field: str) -> str:
    """Return a mountinfo path field with its octal escapes decoded."""
    return _MOUNTINFO_ESCAPE.sub(lambda match: chr(int(match.group(1), 8)), field)


class _ReceivedResponse:
    """Socket stand-in that lets http.client parse an already received response."""

    def __init__(self, data: bytes) -> None:
        """Hold the received response bytes."""
        self._data = data

    def makefile(self, mode: str = "rb") -> io.BytesIO:
        """Return the received response as a binary file."""
        return io.BytesIO(self._data)


class Snapd:
    """Query snapd for Snap metadata and revision assertions.

    Cache results per Snap revision in bounded caches. Limit socket
    communication for each request to timeout_s. After snapd is unreachable
    or times out, report it as unavailable without contacting it until the
    cooldown period ends. Thread-safe; requests are serialized.
    """

    def __init__(
        self,
        *,
        socket_path: str = _SNAPD_SOCKET,
        is_unprivileged: bool = False,
        timeout_s: float = _SNAPD_TIMEOUT_S,
        cooldown_s: float = _SNAPD_COOLDOWN_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Create a client for the snapd socket at socket_path. clock drives the cooldown.

        When is_unprivileged is True, connect through a helper process running
        as the unprivileged user. snapd uses the helper's credentials to
        identify the client. This requires TapMap to run as root.
        """
        self._socket_path = socket_path
        self._is_unprivileged = is_unprivileged
        self._timeout_s = timeout_s
        self._cooldown_s = cooldown_s
        self._clock = clock
        self._unavailable_until_s: float | None = None
        self._snap_infos: OrderedDict[SnapRevision, SnapInfo] = OrderedDict()
        self._developer_ids: OrderedDict[tuple[str, str], str | None] = OrderedDict()
        self._lock = threading.Lock()

    def snap_info(self, revision: SnapRevision) -> SnapInfo:
        """Return snapd's metadata for revision's Snap instance.

        Raises:
            SnapdUnavailable: If snapd cannot be reached, times out, or is in
                its cooldown period.
            SnapdResponseError: If snapd's response cannot be used.
        """
        with self._lock:
            cached = self._snap_infos.get(revision)
            if cached is not None:
                return cached
            status, _, body = self._request(f"/v2/snaps/{quote(revision.instance)}")
            info = _parse_snap_info(status, body, revision.instance)
            _put_bounded(self._snap_infos, revision, info)
            return info

    def revision_developer_id(self, snap_id: str, revision: SnapRevision) -> str | None:
        """Return the developer of snapd's one snap-revision assertion for snap_id and revision.

        Return None unless exactly one matching assertion identifies a developer.

        Raises:
            SnapdUnavailable: If snapd cannot be reached, times out, or is in
                its cooldown period.
            SnapdResponseError: If snapd's response cannot be used.
        """
        key = (snap_id, revision.revision)
        with self._lock:
            if key in self._developer_ids:
                return self._developer_ids[key]
            query = urlencode({"snap-id": snap_id, "snap-revision": revision.revision})
            status, count, body = self._request(f"/v2/assertions/snap-revision?{query}")
            developer_id = _parse_revision_developer_id(status, count, body, key)
            _put_bounded(self._developer_ids, key, developer_id)
            return developer_id

    def _request(self, path: str) -> tuple[int, str | None, bytes]:
        """Return the status, assertion count header, and body of a GET request to snapd.

        Start the cooldown period when snapd cannot be reached or times out.

        Raises:
            SnapdUnavailable: If snapd cannot be reached, times out, or is in
                its cooldown period.
            SnapdResponseError: If the response is malformed or too large.
        """
        if self._unavailable_until_s is not None and self._clock() < self._unavailable_until_s:
            raise SnapdUnavailable("snapd is in its cooldown period")
        try:
            raw = self._exchange(
                f"GET {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode()
            )
        except OSError as error:
            self._unavailable_until_s = self._clock() + self._cooldown_s
            raise SnapdUnavailable(str(error)) from error
        if len(raw) > _MAX_RESPONSE_BYTES:
            raise SnapdResponseError("snapd response is too large")
        try:
            response = http.client.HTTPResponse(_ReceivedResponse(raw))
            response.begin()
            body = response.read()
        except http.client.HTTPException as error:
            raise SnapdResponseError(str(error)) from error
        return response.status, response.getheader("X-Ubuntu-Assertions-Count"), body

    def _exchange(self, request: bytes) -> bytes:
        """Send request to snapd and return the raw response, communicating within timeout_s.

        Stop reading once the response exceeds _MAX_RESPONSE_BYTES.

        Raises:
            OSError: If snapd cannot be reached or the deadline passes.
        """
        deadline_s = time.monotonic() + self._timeout_s
        response = bytearray()
        with self._connect(deadline_s) as sock:
            sock.settimeout(_remaining_s(deadline_s))
            sock.sendall(request)
            while len(response) <= _MAX_RESPONSE_BYTES:
                sock.settimeout(_remaining_s(deadline_s))
                chunk = sock.recv(_RECEIVE_CHUNK_BYTES)
                if not chunk:
                    break
                response += chunk
        return bytes(response)

    def _connect(self, deadline_s: float) -> socket.socket:
        """Return a socket connected to snapd by the deadline.

        Raises:
            OSError: If snapd cannot be reached or the deadline passes.
        """
        if self._is_unprivileged:
            return _connect_unprivileged(self._socket_path, deadline_s)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(_remaining_s(deadline_s))
            sock.connect(self._socket_path)
        except OSError:
            sock.close()
            raise
        return sock


# Connects to the socket at the O_PATH handle argv[1] and returns the connection
# through the socket argv[2]. Standard library only; runs isolated with -I.
_CONNECT_HELPER: Final[str] = (
    "import socket, sys\n"
    "handle, channel = int(sys.argv[1]), int(sys.argv[2])\n"
    "connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)\n"
    "connection.connect(f'/proc/self/fd/{handle}')\n"
    "socket.send_fds(socket.socket(fileno=channel), [b'.'], [connection.fileno()])\n"
)


def _connect_unprivileged(socket_path: str, deadline_s: float) -> socket.socket:
    """Return a socket connected to socket_path by a helper running as the unprivileged user.

    snapd identifies a client by the credentials of the process that
    connected. Always stop the helper and close the handle and channel.

    Raises:
        OSError: If the helper cannot connect or the deadline passes.
    """
    # TapMap resolves the path; the helper may not be allowed to.
    handle = os.open(socket_path, os.O_PATH)
    try:
        parent, child = socket.socketpair()
        with parent, child:
            helper = subprocess.Popen(
                [sys.executable, "-I", "-c", _CONNECT_HELPER, str(handle), str(child.fileno())],
                pass_fds=(handle, child.fileno()),
                user=_UNPRIVILEGED_ID,
                group=_UNPRIVILEGED_ID,
                extra_groups=[],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                child.close()
                parent.settimeout(_remaining_s(deadline_s))
                _, fds, _, _ = socket.recv_fds(parent, 1, 1)
            finally:
                if helper.poll() is None:
                    helper.kill()
                helper.wait()
    finally:
        os.close(handle)
    if len(fds) != 1:
        for fd in fds:
            os.close(fd)
        raise ConnectionError("snapd connection helper returned no connection")
    return socket.socket(fileno=fds[0])


def _remaining_s(deadline_s: float) -> float:
    """Return the seconds left until the monotonic time deadline_s.

    Raises:
        TimeoutError: If the deadline has passed.
    """
    remaining_s = deadline_s - time.monotonic()
    if remaining_s <= 0:
        raise TimeoutError("snapd did not respond in time")
    return remaining_s


def _parse_snap_info(status: int, body: bytes, instance: str) -> SnapInfo:
    """Return SnapInfo from a /v2/snaps/<instance> response.

    Raises:
        SnapdResponseError: If the response is not a successful snap description.
    """
    if status != http.client.OK:
        raise SnapdResponseError(f"snapd returned HTTP {status}")
    try:
        result = json.loads(body)["result"]
    except (ValueError, KeyError, TypeError) as error:
        raise SnapdResponseError("malformed snapd response") from error
    if not isinstance(result, dict):
        raise SnapdResponseError("malformed snapd response")
    publisher = result.get("publisher")
    if not isinstance(publisher, dict):
        publisher = {}
    return SnapInfo(
        name=_text(result.get("title")) or _text(result.get("name")) or instance,
        snap_id=_text(result.get("id")),
        publisher_id=_text(publisher.get("id")),
        publisher_name=_text(publisher.get("display-name")) or _text(publisher.get("username")),
        publisher_validation=_text(publisher.get("validation")),
    )


def _parse_revision_developer_id(
    status: int, count: str | None, body: bytes, key: tuple[str, str]
) -> str | None:
    """Return developer-id from a snap-revision assertion response matching key.

    key is (snap_id, revision). Return None unless the response holds exactly
    one assertion, its headers match key, and it names a developer.

    Raises:
        SnapdResponseError: If the response is not a successful assertion list.
    """
    if status != http.client.OK or count is None or not count.strip().isdigit():
        raise SnapdResponseError(f"snapd returned HTTP {status} with count {count!r}")
    if int(count) != 1:
        return None
    headers = _assertion_headers(body)
    snap_id, revision = key
    if (
        headers.get("type") != "snap-revision"
        or headers.get("snap-id") != snap_id
        or headers.get("snap-revision") != revision
    ):
        return None
    return headers.get("developer-id") or None


def _assertion_headers(body: bytes) -> dict[str, str]:
    """Return the single-line headers of the first assertion in body."""
    header_block = body.decode("utf-8", errors="replace").split("\n\n", 1)[0]
    headers: dict[str, str] = {}
    for line in header_block.splitlines():
        if line.startswith(" ") or ": " not in line:
            continue
        name, value = line.split(": ", 1)
        headers.setdefault(name, value.strip())
    return headers


def _text(value: Any) -> str | None:
    """Return value as cleaned text, or None if it is not a non-empty string."""
    if not isinstance(value, str):
        return None
    return _clean_text(value) or None


def _put_bounded(cache: OrderedDict[Any, Any], key: Any, value: Any) -> None:
    """Insert into cache and drop the oldest entries beyond the revision limit."""
    cache[key] = value
    while len(cache) > _MAX_CACHED_REVISIONS:
        cache.popitem(last=False)
