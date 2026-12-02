"""Test the AppInfo facade: backend selection, cache, deferred verification, and enrichment."""

from __future__ import annotations

import os
import platform
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

from tapmap.model.appinfo import AppInfo, VerificationStatus
from tapmap.model.appinfo.app_info import ApplicationMetadata, _get_creator

# --- _get_creator: platform-independent creator resolution ---


def test_get_creator_prefers_company_name() -> None:
    """CompanyName wins over publisher."""
    assert _get_creator("Contoso Ltd", "Some Signer") == "Contoso Ltd"


def test_get_creator_falls_back_to_publisher() -> None:
    """Publisher is used when CompanyName is absent."""
    assert _get_creator(None, "Some Signer") == "Some Signer"


def test_get_creator_falls_back_to_unknown() -> None:
    """Unknown is returned when neither CompanyName nor publisher is available."""
    assert _get_creator(None, None) == "Unknown"


# --- backend selection ---
#
# Only the non-Windows / disabled paths are exercised here. A test that
# constructs a real WindowsAppInfoBackend against the actual wrapper DLL was
# considered and rejected: loading it is a real, process-wide, one-time side
# effect (see windows_signature_info.load()) that would leak into later
# tests in the same process, since it can't be undone. That path is already
# covered by manual verification against the real DLL, not automated here.


def test_select_backend_returns_none_on_unsupported_os(monkeypatch, tmp_path: Path) -> None:
    """No backend is selected on an OS with no implementation."""
    monkeypatch.setattr("platform.system", lambda: "FreeBSD")

    app_info = AppInfo(tmp_path)

    assert app_info._backend is None
    assert app_info.enabled is False


@pytest.mark.skipif(sys.platform == "win32", reason="the Linux backend requires POSIX")
@pytest.mark.parametrize(
    ("is_docker", "expected_options"),
    [
        (False, {"reference_pid": None, "is_snapd_client_unprivileged": False}),
        (True, {"reference_pid": 1, "is_snapd_client_unprivileged": True}),
    ],
)
def test_linux_backend_options_for_native_and_docker(
    monkeypatch, tmp_path: Path, is_docker: bool, expected_options: dict[str, Any]
) -> None:
    """The Linux backend's reference filesystem and snapd client depend on Docker.

    Natively, TapMap's own filesystem is the reference and snapd is queried
    directly. In Docker, PID 1's filesystem is the reference and snapd is
    queried as the unprivileged user.
    """
    from tapmap.model.appinfo import appinfo_linux

    options: list[dict[str, Any]] = []

    def create_backend(**kwargs: Any) -> object:
        """Record the backend options and return a stand-in backend."""
        options.append(kwargs)
        return object()

    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.setattr(appinfo_linux, "LinuxAppInfoBackend", create_backend)

    AppInfo(tmp_path, is_docker=is_docker).close()

    assert options == [expected_options]


# --- AppInfo: disabled mode (no backend available) ---


def test_disabled_when_dll_missing(monkeypatch, tmp_path: Path) -> None:
    """AppInfo reports disabled when the Windows backend cannot be constructed."""
    monkeypatch.setattr("platform.system", lambda: "Windows")

    app_info = AppInfo(tmp_path / "does_not_exist")
    assert app_info.enabled is False


def test_lookup_disabled_falls_back_to_filename_metadata(monkeypatch, tmp_path: Path) -> None:
    """Disabled AppInfo still resolves a usable name/creator/verification_status from the path."""
    monkeypatch.setattr("platform.system", lambda: "FreeBSD")
    app_info = AppInfo(tmp_path / "does_not_exist")

    metadata = app_info.lookup("/apps/foo.exe")

    assert metadata.name == "foo"
    assert metadata.creator == "Unknown"
    assert metadata.verification_status == VerificationStatus.UNKNOWN
    assert metadata.signature_state is None
    assert metadata.signature_state_details is None


@pytest.mark.skipif(
    platform.system() != "Windows",
    reason="exercises os.path.normcase's case-insensitive behavior, which is Windows-specific",
)
def test_lookup_caches_by_normalized_path(tmp_path: Path) -> None:
    """Repeated lookups for the same path (any case) return the cached object."""
    app_info = AppInfo(tmp_path / "does_not_exist")

    first = app_info.lookup(r"C:\Apps\Foo.exe")
    second = app_info.lookup(r"C:\Apps\Foo.exe")
    third = app_info.lookup(r"C:\APPS\FOO.EXE")

    assert first is second
    assert first is third


def test_cache_size_zero_disables_caching(tmp_path: Path) -> None:
    """cache_size=0 recomputes on every lookup instead of caching."""
    app_info = AppInfo(tmp_path / "does_not_exist", cache_size=0)

    first = app_info.lookup(r"C:\Apps\Foo.exe")
    second = app_info.lookup(r"C:\Apps\Foo.exe")

    assert first == second
    assert first is not second


def test_lru_eviction_drops_least_recently_used(tmp_path: Path) -> None:
    """The oldest entry is evicted once the cache exceeds its size."""
    app_info = AppInfo(tmp_path / "does_not_exist", cache_size=1)

    first = app_info.lookup(r"C:\Apps\Foo.exe")
    app_info.lookup(r"C:\Apps\Bar.exe")
    first_again = app_info.lookup(r"C:\Apps\Foo.exe")

    assert first == first_again
    assert first is not first_again


def test_enrich_returns_non_list_unchanged(tmp_path: Path) -> None:
    """enrich() is a no-op for non-list or empty input."""
    app_info = AppInfo(tmp_path / "does_not_exist")

    assert app_info.enrich(None) is None  # type: ignore[arg-type]
    assert app_info.enrich([]) == []


def test_enrich_skips_connections_without_exe(tmp_path: Path) -> None:
    """Connections with no exe path are left unenriched."""
    app_info = AppInfo(tmp_path / "does_not_exist")

    conns = [{"exe": None}, {"exe": ""}, {"pid": 1}]
    app_info.enrich(conns)

    for conn in conns:
        assert "app_name" not in conn


def test_enrich_flattens_metadata_into_connections(monkeypatch, tmp_path: Path) -> None:
    """enrich() flattens ApplicationMetadata onto each connection dict as plain strings."""
    monkeypatch.setattr("platform.system", lambda: "FreeBSD")
    app_info = AppInfo(tmp_path / "does_not_exist")

    conns = [{"exe": "/Apps/Foo.exe"}]
    app_info.enrich(conns)

    conn = conns[0]
    assert conn["app_name"] == "Foo"
    assert conn["app_creator"] == "Unknown"
    assert conn["app_verification_status"] == "unknown"
    assert isinstance(conn["app_verification_status"], str)
    assert conn["app_signature_state"] is None
    assert conn["app_signature_state_details"] is None


# --- Background verification: fake backend, deferred/in-flight/dedupe behavior ---
#
# A fake AppInfoBackend is installed by monkeypatching AppInfo._select_backend,
# so these tests exercise the real locking/in-flight/executor machinery in
# AppInfo without depending on any real platform backend.


class _FakeBackend:
    """Controllable AppInfoBackend: defers verification unless told not to."""

    def __init__(self, *, defer: bool = True, block: threading.Event | None = None) -> None:
        self.defer = defer
        self.block = block
        self.identity_calls: list[str] = []
        self.verification_calls: list[str] = []
        self.verification_filesystem_keys: list[str | None] = []
        self.filesystem_keys: dict[int, str] = {}
        self.fail_verification = False

    def filesystem_key(self, pid: int | None) -> str | None:
        """Return the key configured for pid, or None for TapMap's own filesystem."""
        return self.filesystem_keys.get(pid) if pid is not None else None

    def resolve_identity(self, exe_path: str, filesystem_key: str | None) -> ApplicationMetadata:
        """Record the call and name the result after the file and its filesystem."""
        self.identity_calls.append(exe_path)
        name = os.path.splitext(os.path.basename(exe_path))[0]
        if filesystem_key is not None:
            name = f"{name}@{filesystem_key}"
        return ApplicationMetadata(
            name=name,
            creator="Some Vendor" if not self.defer else None,
            verification_status=None if self.defer else VerificationStatus.VERIFIED,
            signature_state=None,
            signature_state_details=None,
        )

    def resolve_verification(
        self, exe_path: str, filesystem_key: str | None, identity: ApplicationMetadata
    ) -> ApplicationMetadata:
        """Record the call and return VERIFIED, optionally blocking or raising first."""
        self.verification_calls.append(exe_path)
        self.verification_filesystem_keys.append(filesystem_key)
        if self.block is not None:
            self.block.wait(timeout=5)
        if self.fail_verification:
            raise RuntimeError("boom")
        return ApplicationMetadata(
            name=identity.name,
            creator="Some Vendor",
            verification_status=VerificationStatus.VERIFIED,
            signature_state="Signed",
            signature_state_details=None,
        )


def _install_fake_backend(monkeypatch: pytest.MonkeyPatch, backend: _FakeBackend) -> None:
    """Make every AppInfo created in the test use backend."""
    monkeypatch.setattr(AppInfo, "_select_backend", lambda self, path, **_options: backend)


def test_lookup_defers_and_returns_pending_immediately(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A first-sight lookup returns immediately with verification_status None."""
    backend = _FakeBackend(defer=True)
    _install_fake_backend(monkeypatch, backend)
    app_info = AppInfo(tmp_path)

    pending = app_info.lookup("/apps/foo.exe")

    assert pending.name == "foo"
    assert pending.verification_status is None
    assert backend.identity_calls == ["/apps/foo.exe"]

    app_info._executor.shutdown(wait=True)  # type: ignore[union-attr]


def test_lookup_resolves_once_background_verification_completes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A later lookup for the same exe sees the resolved result once the job finishes."""
    backend = _FakeBackend(defer=True)
    _install_fake_backend(monkeypatch, backend)
    app_info = AppInfo(tmp_path)

    app_info.lookup("/apps/foo.exe")
    app_info._executor.shutdown(wait=True)  # type: ignore[union-attr]

    resolved = app_info.lookup("/apps/foo.exe")

    assert resolved.verification_status == VerificationStatus.VERIFIED
    assert resolved.signature_state == "Signed"
    assert backend.verification_calls == ["/apps/foo.exe"]


def test_lookup_does_not_resubmit_while_verification_is_in_flight(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Repeated lookups for the same exe while verification is running do not resubmit."""
    block = threading.Event()
    backend = _FakeBackend(defer=True, block=block)
    _install_fake_backend(monkeypatch, backend)
    app_info = AppInfo(tmp_path)

    app_info.lookup("/apps/foo.exe")
    still_pending = app_info.lookup("/apps/foo.exe")
    app_info.lookup("/apps/foo.exe")

    assert still_pending.verification_status is None
    assert backend.identity_calls == ["/apps/foo.exe"]
    assert backend.verification_calls == ["/apps/foo.exe"]

    block.set()
    app_info._executor.shutdown(wait=True)  # type: ignore[union-attr]

    assert backend.verification_calls == ["/apps/foo.exe"]


def test_lookup_dedupes_concurrent_threads(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Several threads racing on one brand-new exe verify it exactly once."""
    backend = _FakeBackend(defer=True)
    _install_fake_backend(monkeypatch, backend)
    app_info = AppInfo(tmp_path)

    thread_count = 8
    barrier = threading.Barrier(thread_count)
    results: list[ApplicationMetadata] = []
    results_lock = threading.Lock()

    def worker() -> None:
        barrier.wait(timeout=5)
        result = app_info.lookup("/apps/foo.exe")
        with results_lock:
            results.append(result)

    threads = [threading.Thread(target=worker) for _ in range(thread_count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)

    app_info._executor.shutdown(wait=True)  # type: ignore[union-attr]

    assert len(results) == thread_count
    assert backend.verification_calls == ["/apps/foo.exe"]


def test_run_verification_failure_produces_terminal_unknown_and_logs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A raising resolve_verification produces a logged, terminal UNKNOWN result."""
    backend = _FakeBackend(defer=True)
    backend.fail_verification = True
    _install_fake_backend(monkeypatch, backend)
    app_info = AppInfo(tmp_path)

    with caplog.at_level("ERROR"):
        app_info.lookup("/apps/foo.exe")
        app_info._executor.shutdown(wait=True)  # type: ignore[union-attr]

    resolved = app_info.lookup("/apps/foo.exe")
    assert resolved.verification_status == VerificationStatus.UNKNOWN
    assert resolved.creator == "Unknown"
    assert "background verification failed" in caplog.text

    # Not stuck pending, and not resubmitted on a later lookup.
    assert backend.verification_calls == ["/apps/foo.exe"]


def test_resolved_for_returns_only_terminal_entries(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """resolved_for() omits pending/unseen applications and never triggers new work."""
    block = threading.Event()
    backend = _FakeBackend(defer=True, block=block)
    _install_fake_backend(monkeypatch, backend)
    app_info = AppInfo(tmp_path)

    app_info.lookup("/apps/pending.exe")

    result = app_info.resolved_for([(None, "/apps/pending.exe"), (None, "/apps/never_seen.exe")])

    assert result == {}
    assert backend.identity_calls == ["/apps/pending.exe"]  # resolved_for triggered nothing new

    block.set()
    app_info._executor.shutdown(wait=True)  # type: ignore[union-attr]

    result = app_info.resolved_for([(None, "/apps/pending.exe"), (None, "/apps/never_seen.exe")])
    assert set(result) == {(None, "/apps/pending.exe")}
    assert result[(None, "/apps/pending.exe")].verification_status == VerificationStatus.VERIFIED


def test_close_shuts_down_executor_without_blocking(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """close() returns promptly, and a later lookup doesn't crash."""
    block = threading.Event()
    backend = _FakeBackend(defer=True, block=block)
    _install_fake_backend(monkeypatch, backend)
    app_info = AppInfo(tmp_path)

    app_info.lookup("/apps/foo.exe")

    app_info.close()  # must not block waiting on the still-running job
    block.set()

    # A lookup after close() is handled gracefully (submission is dropped, not raised).
    app_info.lookup("/apps/bar.exe")


def test_enrich_flattens_pending_verification_status_as_none(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """enrich() flattens a still-pending verification_status as None, not a string."""
    backend = _FakeBackend(defer=True)
    _install_fake_backend(monkeypatch, backend)
    app_info = AppInfo(tmp_path)

    conns = [{"exe": "/apps/foo.exe"}]
    app_info.enrich(conns)

    conn = conns[0]
    assert conn["app_verification_status"] is None
    assert conn["app_name"] == "foo"

    app_info._executor.shutdown(wait=True)  # type: ignore[union-attr]


def test_lookup_caches_the_same_exe_path_separately_per_filesystem(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """One exe path in two foreign filesystems and TapMap's own is resolved three times."""
    backend = _FakeBackend(defer=True)
    _install_fake_backend(monkeypatch, backend)
    app_info = AppInfo(tmp_path)

    names = [
        app_info.lookup("/usr/bin/curl", "fs-a").name,
        app_info.lookup("/usr/bin/curl", "fs-b").name,
        app_info.lookup("/usr/bin/curl").name,
        app_info.lookup("/usr/bin/curl", "fs-a").name,
    ]
    app_info._executor.shutdown(wait=True)  # type: ignore[union-attr]

    assert names == ["curl@fs-a", "curl@fs-b", "curl", "curl@fs-a"]
    assert len(backend.identity_calls) == 3
    assert set(backend.verification_filesystem_keys) == {None, "fs-a", "fs-b"}
    assert app_info.lookup("/usr/bin/curl", "fs-b").name == "curl@fs-b"


def test_resolved_for_keeps_filesystems_separate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """resolved_for() returns each filesystem's own result, keyed by the caller's exe path."""
    backend = _FakeBackend(defer=False)
    _install_fake_backend(monkeypatch, backend)
    app_info = AppInfo(tmp_path)

    app_info.lookup("/usr/bin/curl", "fs-a")
    app_info.lookup("/usr/bin/curl", "fs-b")
    result = app_info.resolved_for(
        [("fs-a", "/usr/bin/curl"), ("fs-b", "/usr/bin/curl"), (None, "/usr/bin/curl")]
    )

    assert {key: metadata.name for key, metadata in result.items()} == {
        ("fs-a", "/usr/bin/curl"): "curl@fs-a",
        ("fs-b", "/usr/bin/curl"): "curl@fs-b",
    }


def test_enrich_resolves_each_connection_in_its_process_filesystem(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """enrich() resolves and records each connection's filesystem key from its integer pid."""
    backend = _FakeBackend(defer=False)
    backend.filesystem_keys = {101: "fs-a"}
    _install_fake_backend(monkeypatch, backend)
    app_info = AppInfo(tmp_path)

    conns = [
        {"exe": "/usr/bin/curl", "pid": 101},
        {"exe": "/usr/bin/curl", "pid": None},
        {"exe": "/usr/bin/curl"},
    ]
    app_info.enrich(conns)

    assert [conn["app_name"] for conn in conns] == ["curl@fs-a", "curl", "curl"]
    assert [conn["app_filesystem_key"] for conn in conns] == ["fs-a", None, None]


def test_filesystem_key_is_none_without_a_backend(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Without a backend, every process refers to TapMap's own filesystem."""
    monkeypatch.setattr("platform.system", lambda: "FreeBSD")
    app_info = AppInfo(tmp_path)

    assert app_info.filesystem_key(101) is None
