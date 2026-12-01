"""Test Snap revision detection, the snapd client, and Snap results of the Linux backend."""

from __future__ import annotations

import json
import os
import socket
import socketserver
import sys
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

from tapmap.model.appinfo import VerificationStatus, appinfo_linux, linux_snap_info
from tapmap.model.appinfo import linux_package_info as pkg_info
from tapmap.model.appinfo.app_info import ApplicationMetadata
from tapmap.model.appinfo.appinfo_linux import LinuxAppInfoBackend
from tapmap.model.appinfo.linux_package_info import ChecksumResult
from tapmap.model.appinfo.linux_process_root import UNAVAILABLE_FILESYSTEM
from tapmap.model.appinfo.linux_snap_info import (
    Snapd,
    SnapdResponseError,
    SnapdUnavailable,
    SnapRevision,
    find_snap_revision,
)
from tapmap.ui.formatting import humanize_camel_case

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="snapd is reached through a Unix domain socket"
)

FIREFOX = SnapRevision(instance="firefox", revision="8754")
FIREFOX_EXE = "/snap/firefox/8754/usr/lib/firefox/firefox"
FIREFOX_ID = "3wdHCAVyZEmYsCMFDE9qt92UV8rC8Wdk"
MOZILLA_ID = "OgeoZuqQpVvSr9eGKJzNCrFGSaKXpkey"
UV_ID = "sIDcER1W2Zzyh1fdjsRSydCItvqAyr6V"
UV_PUBLISHER_ID = "ZOh5xzbLS7I5J41Awx202j3B1RbAAePq"


def _snap_response(
    *, title: str, snap_id: str, publisher_id: str, display_name: str, validation: str
) -> tuple[int, dict[str, str], bytes]:
    """Return a /v2/snaps/<name> response as snapd sends it."""
    result = {
        "name": title.lower(),
        "title": title,
        "id": snap_id,
        "publisher": {
            "id": publisher_id,
            "username": display_name.lower(),
            "display-name": display_name,
            "validation": validation,
        },
    }
    body = json.dumps({"type": "sync", "status-code": 200, "result": result}).encode()
    return 200, {"Content-Type": "application/json"}, body


def _assertion_response(
    *assertions: tuple[str, str, str],
) -> tuple[int, dict[str, str], bytes]:
    """Return a snap-revision assertion list of (snap_id, revision, developer_id) entries."""
    body = b"".join(
        (
            "type: snap-revision\n"
            "authority-id: canonical\n"
            f"developer-id: {developer_id}\n"
            f"snap-id: {snap_id}\n"
            f"snap-revision: {revision}\n"
            "\n"
            "AcLBUgQAAQoABgUCanpxbwAAHvwQAJpQ\n\n"
        ).encode()
        for snap_id, revision, developer_id in assertions
    )
    headers = {
        "Content-Type": "application/x.ubuntu.assertion; bundle=y",
        "X-Ubuntu-Assertions-Count": str(len(assertions)),
    }
    return 200, headers, body


def _assertion_path(snap_id: str, revision: str) -> str:
    """Return the snapd request path for one snap-revision assertion."""
    return f"/v2/assertions/snap-revision?snap-id={snap_id}&snap-revision={revision}"


FIREFOX_ROUTES = {
    "/v2/snaps/firefox": _snap_response(
        title="firefox",
        snap_id=FIREFOX_ID,
        publisher_id=MOZILLA_ID,
        display_name="Mozilla",
        validation="verified",
    ),
    _assertion_path(FIREFOX_ID, "8754"): _assertion_response((FIREFOX_ID, "8754", MOZILLA_ID)),
}


class FakeSnapd:
    """Serve fixed HTTP responses on a Unix domain socket and record request paths."""

    def __init__(self, socket_path: str) -> None:
        """Start serving on socket_path in a background thread."""
        self.socket_path = socket_path
        self.routes: dict[str, tuple[int, dict[str, str], bytes]] = {}
        self.requests: list[str] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            """Answer each GET request from the configured routes, or with 404."""

            def do_GET(self) -> None:
                """Record the request path and send its configured response."""
                fake.requests.append(self.path)
                status, headers, body = fake.routes.get(
                    self.path, (404, {"Content-Type": "application/json"}, b'{"result": {}}')
                )
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                """Discard request logging."""

        self._server = socketserver.UnixStreamServer(socket_path, Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )
        self._thread.start()

    def close(self) -> None:
        """Stop serving and close the listening socket."""
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def socket_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return a directory with a path short enough for Unix domain sockets."""
    return tmp_path_factory.mktemp("s")


@pytest.fixture
def snapd_server(socket_dir: Path) -> Iterator[FakeSnapd]:
    """Run a fake snapd serving Firefox from the Snap Store."""
    server = FakeSnapd(str(socket_dir / "snapd.socket"))
    server.routes.update(FIREFOX_ROUTES)
    yield server
    server.close()


class FakeClock:
    """Monotonic clock advanced by tests."""

    def __init__(self) -> None:
        """Start at an arbitrary monotonic time."""
        self.now_s = 1000.0

    def __call__(self) -> float:
        """Return the current time in seconds."""
        return self.now_s


# Snap path and mount detection


@pytest.mark.parametrize(
    ("exe_path", "expected"),
    [
        (FIREFOX_EXE, FIREFOX),
        ("/snap/firefox_beta/x12/usr/bin/firefox", SnapRevision("firefox_beta", "x12")),
        ("/snap/firefox/current/usr/lib/firefox/firefox", None),
        ("/snap/firefox/8754", None),
        ("/snap/bin/firefox", None),
        ("/usr/lib/firefox/firefox", None),
        ("/snap/Firefox/8754/usr/bin/firefox", None),
    ],
)
def test_parse_snap_path(exe_path: str, expected: SnapRevision | None) -> None:
    """Only /snap/<instance>/<revision>/<file> paths name a Snap revision."""
    assert linux_snap_info._parse_snap_path(exe_path) == expected


def _mountinfo_line(mount_point: str, options: str, fstype: str) -> str:
    """Return one /proc/self/mountinfo line for mount_point."""
    return (
        f"36 25 7:10 / {mount_point} {options},nodev,relatime shared:1 - {fstype} /dev/loop10 ro\n"
    )


@pytest.mark.parametrize(
    ("mountinfo", "expected"),
    [
        (_mountinfo_line("/snap/firefox/8754", "ro", "squashfs"), True),
        (_mountinfo_line("/snap/firefox/8754", "rw", "squashfs"), False),
        (_mountinfo_line("/snap/firefox/8754", "ro", "ext4"), False),
        (_mountinfo_line("/snap/firefox/875", "ro", "squashfs"), False),
        (
            _mountinfo_line("/snap/firefox/8754", "ro", "squashfs")
            + _mountinfo_line("/snap/firefox/8754", "rw", "tmpfs"),
            False,
        ),
        (_mountinfo_line("/snap/my\\040app/1", "ro", "squashfs"), False),
        ("malformed line\n", False),
    ],
)
def test_is_read_only_squashfs(mountinfo: str, expected: bool) -> None:
    """The topmost mount at the mount point must be a read-only squashfs."""
    assert linux_snap_info._is_read_only_squashfs(mountinfo.encode(), "/snap/firefox/8754") is (
        expected
    )


def test_is_read_only_squashfs_decodes_escaped_mount_points() -> None:
    """Escaped characters in mountinfo mount points are decoded before comparison."""
    mountinfo = _mountinfo_line("/snap/my\\040app/1", "ro", "squashfs").encode()

    assert linux_snap_info._is_read_only_squashfs(mountinfo, "/snap/my app/1") is True


@pytest.fixture
def snap_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Emulate /snap/firefox/8754 in tmp_path; return a mutable path-to-device map."""
    snap_dir = tmp_path / "snap"
    executable = snap_dir / "firefox" / "8754" / "usr" / "lib" / "firefox" / "firefox"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"firefox")
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(_mountinfo_line(f"{snap_dir}/firefox/8754", "ro", "squashfs"))
    devices = {
        f"{snap_dir}/firefox": 1,
        f"{snap_dir}/firefox/8754": 2,
        str(executable): 2,
    }

    def device(path: str) -> int:
        """Return the emulated device of path, or raise FileNotFoundError."""
        if path not in devices:
            raise FileNotFoundError(path)
        return devices[path]

    monkeypatch.setattr(linux_snap_info, "_SNAP_DIR", str(snap_dir))
    monkeypatch.setattr(linux_snap_info, "_MOUNTINFO", str(mountinfo))
    monkeypatch.setattr(linux_snap_info, "_device", device)
    return devices


def _tree_exe(devices: dict[str, int]) -> str:
    """Return the emulated Firefox executable path."""
    return next(path for path in devices if path.endswith("/firefox/firefox"))


def test_find_snap_revision_accepts_a_file_on_its_mounted_revision(
    snap_tree: dict[str, int],
) -> None:
    """A file on the read-only squashfs mounted at its revision directory is a Snap file."""
    assert find_snap_revision(_tree_exe(snap_tree)) == FIREFOX


def test_find_snap_revision_requires_a_mount_point(snap_tree: dict[str, int]) -> None:
    """A revision directory on the same device as its parent is not a mounted revision."""
    snap_tree[next(p for p in snap_tree if p.endswith("/firefox"))] = 2

    assert find_snap_revision(_tree_exe(snap_tree)) is None


def test_find_snap_revision_requires_the_file_on_the_mount(snap_tree: dict[str, int]) -> None:
    """A file on another device below the revision directory is not part of the Snap."""
    snap_tree[_tree_exe(snap_tree)] = 3

    assert find_snap_revision(_tree_exe(snap_tree)) is None


def test_find_snap_revision_requires_an_existing_file(snap_tree: dict[str, int]) -> None:
    """A missing file is not part of the Snap."""
    exe = _tree_exe(snap_tree)
    del snap_tree[exe]

    assert find_snap_revision(exe) is None


def test_find_snap_revision_requires_a_read_only_squashfs(
    snap_tree: dict[str, int], tmp_path: Path
) -> None:
    """A writable mount at the revision directory is not a Snap revision."""
    mount_point = next(p for p in snap_tree if p.endswith("/8754"))
    (tmp_path / "mountinfo").write_text(_mountinfo_line(mount_point, "rw", "squashfs"))

    assert find_snap_revision(_tree_exe(snap_tree)) is None


# snapd client


def test_snap_info_reads_title_and_publisher(snapd_server: FakeSnapd) -> None:
    """The title, Snap ID, and publisher from snapd are returned and cached per revision."""
    snapd = Snapd(socket_path=snapd_server.socket_path)

    info = snapd.snap_info(FIREFOX)
    snapd.snap_info(FIREFOX)

    assert info.name == "firefox"
    assert info.snap_id == FIREFOX_ID
    assert info.publisher_id == MOZILLA_ID
    assert info.publisher_name == "Mozilla"
    assert info.publisher_validation == "verified"
    assert snapd_server.requests == ["/v2/snaps/firefox"]


def test_snap_info_falls_back_to_the_instance_name(snapd_server: FakeSnapd) -> None:
    """A Snap without title or name is named after its instance; missing publishers are None."""
    snapd_server.routes["/v2/snaps/local-tool"] = (200, {}, b'{"result": {"name": ""}}')

    info = Snapd(socket_path=snapd_server.socket_path).snap_info(SnapRevision("local-tool", "x1"))

    assert info.name == "local-tool"
    assert info.snap_id is None
    assert info.publisher_id is None
    assert info.publisher_name is None


@pytest.mark.parametrize(
    "response",
    [
        (404, {}, b'{"result": {"message": "snap not installed"}}'),
        (200, {}, b"not json"),
        (200, {}, b'{"result": []}'),
        (200, {}, b'{"result": {"title": "x"}}' + b" " * (256 * 1024)),
    ],
)
def test_snap_info_rejects_unusable_responses(
    snapd_server: FakeSnapd, response: tuple[int, dict[str, str], bytes]
) -> None:
    """Error statuses, malformed JSON, and oversized bodies raise SnapdResponseError."""
    snapd_server.routes["/v2/snaps/firefox"] = response
    snapd = Snapd(socket_path=snapd_server.socket_path)

    with pytest.raises(SnapdResponseError):
        snapd.snap_info(FIREFOX)
    with pytest.raises(SnapdResponseError):
        snapd.snap_info(FIREFOX)
    assert len(snapd_server.requests) == 2


def test_missing_socket_is_unavailable_and_starts_the_cooldown(socket_dir: Path) -> None:
    """Without a snapd socket, a request fails at once and starts the cooldown for all requests."""
    clock = FakeClock()
    socket_path = str(socket_dir / "snapd.socket")
    snapd = Snapd(socket_path=socket_path, clock=clock)

    with pytest.raises(SnapdUnavailable):
        snapd.snap_info(FIREFOX)

    server = FakeSnapd(socket_path)
    server.routes.update(FIREFOX_ROUTES)
    try:
        with pytest.raises(SnapdUnavailable, match="cooldown"):
            snapd.snap_info(FIREFOX)
        with pytest.raises(SnapdUnavailable, match="cooldown"):
            snapd.revision_developer_id(FIREFOX_ID, FIREFOX)
        assert server.requests == []
    finally:
        server.close()


def test_requests_succeed_after_the_cooldown_ends(socket_dir: Path) -> None:
    """Metadata and assertion requests reach snapd again once the cooldown period has passed."""
    clock = FakeClock()
    socket_path = str(socket_dir / "snapd.socket")
    snapd = Snapd(socket_path=socket_path, cooldown_s=60.0, clock=clock)
    with pytest.raises(SnapdUnavailable):
        snapd.snap_info(FIREFOX)

    server = FakeSnapd(socket_path)
    server.routes.update(FIREFOX_ROUTES)
    try:
        clock.now_s += 59.0
        with pytest.raises(SnapdUnavailable):
            snapd.revision_developer_id(FIREFOX_ID, FIREFOX)
        clock.now_s += 1.0
        assert snapd.snap_info(FIREFOX).name == "firefox"
        assert snapd.revision_developer_id(FIREFOX_ID, FIREFOX) == MOZILLA_ID
        assert server.requests == ["/v2/snaps/firefox", _assertion_path(FIREFOX_ID, "8754")]
    finally:
        server.close()


class SilentSnapd:
    """Accept connections on a Unix domain socket and never answer."""

    def __init__(self, socket_path: str) -> None:
        """Listen on socket_path and accept connections in a background thread."""
        self.connections: list[socket.socket] = []
        self._is_closing = threading.Event()
        self._listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._listener.bind(socket_path)
        self._listener.listen(8)
        # Closing a socket does not wake a thread blocked in accept() on Linux.
        self._listener.settimeout(0.01)
        self._thread = threading.Thread(target=self._accept, daemon=True)
        self._thread.start()

    def _accept(self) -> None:
        """Accept and hold connections until close() is called."""
        while not self._is_closing.is_set():
            try:
                connection, _ = self._listener.accept()
            except TimeoutError:
                continue
            self.connections.append(connection)

    def close(self) -> None:
        """Stop accepting, then close the listener and all accepted connections."""
        self._is_closing.set()
        self._thread.join()
        self._listener.close()
        for connection in self.connections:
            connection.close()


@pytest.fixture
def silent_snapd(socket_dir: Path) -> Iterator[SilentSnapd]:
    """Run a snapd stand-in that accepts connections and never answers."""
    server = SilentSnapd(str(socket_dir / "snapd.socket"))
    yield server
    server.close()


def test_unresponsive_snapd_times_out_and_starts_the_cooldown(
    silent_snapd: SilentSnapd, socket_dir: Path
) -> None:
    """A snapd that accepts but never answers times out and starts the cooldown."""
    clock = FakeClock()
    snapd = Snapd(socket_path=str(socket_dir / "snapd.socket"), timeout_s=0.1, clock=clock)

    with pytest.raises(SnapdUnavailable):
        snapd.snap_info(FIREFOX)
    clock.now_s += 1.0
    with pytest.raises(SnapdUnavailable, match="cooldown"):
        snapd.revision_developer_id(FIREFOX_ID, FIREFOX)
    assert len(silent_snapd.connections) == 1


def test_slowly_answering_snapd_is_limited_by_the_total_deadline(socket_dir: Path) -> None:
    """A response trickling in slower than the deadline times out after the deadline."""
    socket_path = str(socket_dir / "snapd.socket")
    response = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(socket_path)
    listener.listen(1)
    listener.settimeout(1.0)

    def trickle() -> None:
        """Accept one request and send the response one byte at a time."""
        connection, _ = listener.accept()
        with connection:
            connection.recv(4096)
            for byte in response:
                time.sleep(0.02)
                try:
                    connection.sendall(bytes([byte]))
                except OSError:
                    return

    thread = threading.Thread(target=trickle, daemon=True)
    thread.start()
    try:
        snapd = Snapd(socket_path=socket_path, timeout_s=0.2)
        started_s = time.monotonic()
        with pytest.raises(SnapdUnavailable):
            snapd.snap_info(FIREFOX)
        elapsed_s = time.monotonic() - started_s
    finally:
        thread.join()
        listener.close()

    assert 0.2 <= elapsed_s < 0.5


def test_expired_deadline_stops_the_request_before_connecting(socket_dir: Path) -> None:
    """Connecting is part of the request deadline: an expired deadline prevents connecting."""
    socket_path = str(socket_dir / "snapd.socket")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(socket_path)
    listener.listen(1)
    listener.settimeout(0.05)
    try:
        with pytest.raises(SnapdUnavailable):
            Snapd(socket_path=socket_path, timeout_s=0.0).snap_info(FIREFOX)
        with pytest.raises(TimeoutError):
            listener.accept()
    finally:
        listener.close()


def test_revision_developer_id_reads_the_matching_assertion(snapd_server: FakeSnapd) -> None:
    """The developer of the one matching snap-revision assertion is returned and cached."""
    snapd = Snapd(socket_path=snapd_server.socket_path)

    assert snapd.revision_developer_id(FIREFOX_ID, FIREFOX) == MOZILLA_ID
    assert snapd.revision_developer_id(FIREFOX_ID, FIREFOX) == MOZILLA_ID
    assert snapd_server.requests == [_assertion_path(FIREFOX_ID, "8754")]


@pytest.mark.parametrize(
    "response",
    [
        _assertion_response(),
        _assertion_response((FIREFOX_ID, "8755", MOZILLA_ID)),
        _assertion_response((UV_ID, "8754", MOZILLA_ID)),
        _assertion_response((FIREFOX_ID, "8754", MOZILLA_ID), (FIREFOX_ID, "8754", UV_ID)),
    ],
)
def test_revision_developer_id_requires_exactly_one_matching_assertion(
    snapd_server: FakeSnapd, response: tuple[int, dict[str, str], bytes]
) -> None:
    """Zero matches, a mismatched assertion, or several assertions name no developer."""
    snapd_server.routes[_assertion_path(FIREFOX_ID, "8754")] = response

    developer_id = Snapd(socket_path=snapd_server.socket_path).revision_developer_id(
        FIREFOX_ID, FIREFOX
    )

    assert developer_id is None


@pytest.mark.parametrize(
    "response",
    [
        (400, {"X-Ubuntu-Assertions-Count": "0"}, b'{"result": {}}'),
        (200, {}, b""),
        (200, {"X-Ubuntu-Assertions-Count": "many"}, b""),
    ],
)
def test_revision_developer_id_rejects_unusable_responses(
    snapd_server: FakeSnapd, response: tuple[int, dict[str, str], bytes]
) -> None:
    """Error statuses and missing or invalid assertion counts raise SnapdResponseError."""
    snapd_server.routes[_assertion_path(FIREFOX_ID, "8754")] = response

    with pytest.raises(SnapdResponseError):
        Snapd(socket_path=snapd_server.socket_path).revision_developer_id(FIREFOX_ID, FIREFOX)


# Linux backend with Snap support


@pytest.fixture
def snap_backend(snapd_server: FakeSnapd, monkeypatch: pytest.MonkeyPatch) -> LinuxAppInfoBackend:
    """Return a backend with Snap support using the fake snapd and treating /snap paths as Snaps."""
    monkeypatch.setattr(appinfo_linux, "Snapd", lambda: Snapd(socket_path=snapd_server.socket_path))
    monkeypatch.setattr(appinfo_linux, "find_snap_revision", linux_snap_info._parse_snap_path)
    return LinuxAppInfoBackend(is_snap_supported=True)


def _resolve(
    backend: LinuxAppInfoBackend, exe_path: str, filesystem_key: str | None = None
) -> tuple[ApplicationMetadata, ApplicationMetadata]:
    """Return the identity and verification results for one executable."""
    identity = backend.resolve_identity(exe_path, filesystem_key)
    return identity, backend.resolve_verification(exe_path, filesystem_key, identity)


def test_store_snap_with_verified_publisher_is_verified(
    snap_backend: LinuxAppInfoBackend, snapd_server: FakeSnapd
) -> None:
    """A Store revision asserted for its verified publisher is VERIFIED with one request each."""
    identity, result = _resolve(snap_backend, FIREFOX_EXE)
    _resolve(snap_backend, "/snap/firefox/8754/usr/lib/firefox/crashhelper", "61:1")

    assert identity == ApplicationMetadata("firefox", None, None, None, None)
    assert result == ApplicationMetadata(
        "firefox", "Mozilla", VerificationStatus.VERIFIED, "SnapPublisherVerified", None
    )
    assert snapd_server.requests == ["/v2/snaps/firefox", _assertion_path(FIREFOX_ID, "8754")]


def test_snap_title_names_the_application(
    snap_backend: LinuxAppInfoBackend, snapd_server: FakeSnapd
) -> None:
    """The Snap's title from snapd is the application name."""
    snapd_server.routes["/v2/snaps/snap-store"] = _snap_response(
        title="App Center",
        snap_id="store-id",
        publisher_id="canonical",
        display_name="Canonical",
        validation="verified",
    )
    snapd_server.routes[_assertion_path("store-id", "1509")] = _assertion_response(
        ("store-id", "1509", "canonical")
    )

    _, result = _resolve(snap_backend, "/snap/snap-store/1509/usr/bin/snap-store")

    assert (result.name, result.creator, result.verification_status) == (
        "App Center",
        "Canonical",
        VerificationStatus.VERIFIED,
    )


@pytest.mark.parametrize("validation", ["starred", "unproven"])
def test_publisher_not_verified_is_unknown_but_shown(
    snap_backend: LinuxAppInfoBackend, snapd_server: FakeSnapd, validation: str
) -> None:
    """Starred and unproven publishers are shown as creator with an UNKNOWN status."""
    snapd_server.routes["/v2/snaps/astral-uv"] = _snap_response(
        title="uv",
        snap_id=UV_ID,
        publisher_id=UV_PUBLISHER_ID,
        display_name="Alex Lowe",
        validation=validation,
    )
    snapd_server.routes[_assertion_path(UV_ID, "1864")] = _assertion_response(
        (UV_ID, "1864", UV_PUBLISHER_ID)
    )

    _, result = _resolve(snap_backend, "/snap/astral-uv/1864/bin/uv")

    assert result == ApplicationMetadata(
        "uv", "Alex Lowe", VerificationStatus.UNKNOWN, "SnapPublisherNotVerified", validation
    )


def test_revision_without_assertion_is_unverified(
    snap_backend: LinuxAppInfoBackend, snapd_server: FakeSnapd
) -> None:
    """A running revision without a snap-revision assertion is UNKNOWN with an Unknown creator."""
    snapd_server.routes[_assertion_path(FIREFOX_ID, "8754")] = _assertion_response()

    _, result = _resolve(snap_backend, FIREFOX_EXE)

    assert result == ApplicationMetadata(
        "firefox", "Unknown", VerificationStatus.UNKNOWN, "SnapRevisionUnverified", None
    )


def test_revision_asserted_for_another_developer_is_unverified(
    snap_backend: LinuxAppInfoBackend, snapd_server: FakeSnapd
) -> None:
    """A revision asserted for a developer other than the current publisher is UNKNOWN."""
    snapd_server.routes[_assertion_path(FIREFOX_ID, "8754")] = _assertion_response(
        (FIREFOX_ID, "8754", UV_PUBLISHER_ID)
    )

    _, result = _resolve(snap_backend, FIREFOX_EXE)

    assert (result.creator, result.verification_status, result.signature_state) == (
        "Unknown",
        VerificationStatus.UNKNOWN,
        "SnapRevisionUnverified",
    )


def test_local_revision_is_unknown_without_assertion_request(
    snap_backend: LinuxAppInfoBackend, snapd_server: FakeSnapd
) -> None:
    """A locally installed revision is UNKNOWN and no assertion is requested."""
    _, result = _resolve(snap_backend, "/snap/firefox/x3/usr/lib/firefox/firefox")

    assert result == ApplicationMetadata(
        "firefox", "Unknown", VerificationStatus.UNKNOWN, "SnapLocal", None
    )
    assert snapd_server.requests == ["/v2/snaps/firefox"]


def test_snap_unknown_to_snapd_is_terminal_unknown(
    snap_backend: LinuxAppInfoBackend, snapd_server: FakeSnapd
) -> None:
    """A Snap snapd does not report is named after its instance and is UNKNOWN at once."""
    identity = snap_backend.resolve_identity("/snap/gone/12/bin/gone", None)

    assert identity == ApplicationMetadata(
        "gone", "Unknown", VerificationStatus.UNKNOWN, "SnapInfoUnavailable", None
    )


def test_unavailable_snapd_is_terminal_and_contacted_once_per_cooldown(
    silent_snapd: SilentSnapd, socket_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While snapd does not answer, one connection leaves the observed executables UNKNOWN.

    Each observed executable and filesystem key of the revision is named after the instance.
    """
    socket_path = str(socket_dir / "snapd.socket")
    monkeypatch.setattr(
        appinfo_linux, "Snapd", lambda: Snapd(socket_path=socket_path, timeout_s=0.1)
    )
    monkeypatch.setattr(appinfo_linux, "find_snap_revision", linux_snap_info._parse_snap_path)
    backend = LinuxAppInfoBackend(is_snap_supported=True)
    executables = [
        (FIREFOX_EXE, None),
        (FIREFOX_EXE, "61:1"),
        ("/snap/firefox/8754/usr/lib/firefox/crashhelper", None),
    ]

    identities = [backend.resolve_identity(exe, key) for exe, key in executables]

    assert {identity.name for identity in identities} == {"firefox"}
    assert all(
        identity
        == ApplicationMetadata(
            "firefox", "Unknown", VerificationStatus.UNKNOWN, "SnapInfoUnavailable", None
        )
        for identity in identities
    )
    assert len(silent_snapd.connections) == 1


def test_assertion_request_respects_the_cooldown(
    socket_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After an assertion request times out, verifying another executable does not connect."""
    socket_path = str(socket_dir / "snapd.socket")
    snapd = Snapd(socket_path=socket_path, timeout_s=0.1)
    monkeypatch.setattr(appinfo_linux, "Snapd", lambda: snapd)
    monkeypatch.setattr(appinfo_linux, "find_snap_revision", linux_snap_info._parse_snap_path)
    backend = LinuxAppInfoBackend(is_snap_supported=True)
    crashhelper = "/snap/firefox/8754/usr/lib/firefox/crashhelper"
    server = FakeSnapd(socket_path)
    server.routes.update(FIREFOX_ROUTES)
    try:
        identities = {
            exe: backend.resolve_identity(exe, None) for exe in (FIREFOX_EXE, crashhelper)
        }
    finally:
        server.close()
    os.unlink(socket_path)
    silent = SilentSnapd(socket_path)
    try:
        results = [backend.resolve_verification(exe, None, identities[exe]) for exe in identities]
    finally:
        silent.close()

    assert [result.signature_state for result in results] == ["SnapInfoUnavailable"] * 2
    assert server.requests == ["/v2/snaps/firefox"]
    assert len(silent.connections) == 1


def test_revision_unmounted_before_verification_is_unknown(
    snapd_server: FakeSnapd, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Snap whose revision is no longer mounted at verification never falls through to dpkg."""
    mounted = {FIREFOX_EXE: FIREFOX}

    def fail(*_args: object) -> None:
        """Reject any dpkg lookup."""
        raise AssertionError("dpkg must not be consulted")

    monkeypatch.setattr(appinfo_linux, "Snapd", lambda: Snapd(socket_path=snapd_server.socket_path))
    monkeypatch.setattr(appinfo_linux, "find_snap_revision", mounted.get)
    monkeypatch.setattr(appinfo_linux.linux_package_info, "find_owning_package", fail)
    backend = LinuxAppInfoBackend(is_snap_supported=True)
    identity = backend.resolve_identity(FIREFOX_EXE, None)
    del mounted[FIREFOX_EXE]

    result = backend.resolve_verification(FIREFOX_EXE, None, identity)

    assert result == ApplicationMetadata(
        "firefox", "Unknown", VerificationStatus.UNKNOWN, "SnapInfoUnavailable", None
    )
    assert snapd_server.requests == ["/v2/snaps/firefox"]


def test_dpkg_application_at_a_snap_like_path_keeps_dpkg_verification(
    snapd_server: FakeSnapd, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An executable not identified as a Snap is verified by dpkg, whatever its path."""
    monkeypatch.setattr(appinfo_linux, "Snapd", lambda: Snapd(socket_path=snapd_server.socket_path))
    monkeypatch.setattr(appinfo_linux, "find_snap_revision", lambda exe_path: None)
    monkeypatch.setattr(pkg_info, "find_owning_package", lambda root_fd, path: "firefox-deb")
    monkeypatch.setattr(pkg_info, "find_desktop_name", lambda root_fd, package: "Firefox")
    monkeypatch.setattr(pkg_info, "find_creator", lambda root_fd, package: "Mozilla")
    monkeypatch.setattr(
        pkg_info, "check_executable_checksum", lambda root_fd, package, path: ChecksumResult.MATCH
    )
    backend = LinuxAppInfoBackend(is_snap_supported=True)

    _, result = _resolve(backend, FIREFOX_EXE)

    assert result == ApplicationMetadata(
        "Firefox", "Mozilla", VerificationStatus.VERIFIED, "PackageVerified", None
    )
    assert snapd_server.requests == []


def test_snap_branch_is_skipped_for_unavailable_filesystems(
    snap_backend: LinuxAppInfoBackend, snapd_server: FakeSnapd
) -> None:
    """An unavailable filesystem keeps its existing UNKNOWN result without querying snapd."""
    identity = snap_backend.resolve_identity(FIREFOX_EXE, UNAVAILABLE_FILESYSTEM)

    assert identity.verification_status is VerificationStatus.UNKNOWN
    assert identity.signature_state is None
    assert snapd_server.requests == []


def test_snap_support_is_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without Snap support, Snap paths are never inspected as Snaps."""

    def fail(exe_path: str) -> None:
        """Reject any Snap detection."""
        raise AssertionError("Snap detection must not run")

    monkeypatch.setattr(appinfo_linux, "find_snap_revision", fail)
    monkeypatch.setattr(appinfo_linux.linux_package_info, "find_owning_package", lambda *a: None)

    identity = LinuxAppInfoBackend().resolve_identity(FIREFOX_EXE, None)

    assert identity.signature_state == "Unpackaged"


@pytest.mark.parametrize(
    ("signature_state", "label"),
    [
        ("SnapPublisherVerified", "Snap publisher verified"),
        ("SnapPublisherNotVerified", "Snap publisher not verified"),
        ("SnapLocal", "Snap local"),
        ("SnapRevisionUnverified", "Snap revision unverified"),
        ("SnapInfoUnavailable", "Snap info unavailable"),
    ],
)
def test_snap_signature_states_display_as_text(signature_state: str, label: str) -> None:
    """Snap signature states read as plain text in technical details."""
    assert humanize_camel_case(signature_state) == label
