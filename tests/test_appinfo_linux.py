"""Test the Linux AppInfo backend: name resolution, verification-status mapping, and orchestration."""  # noqa: E501

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path

import pytest

from tapmap.model.appinfo import VerificationStatus, appinfo_linux
from tapmap.model.appinfo import linux_package_info as pkg_info
from tapmap.model.appinfo.app_info import ApplicationMetadata
from tapmap.model.appinfo.appinfo_linux import LinuxAppInfoBackend, _get_best_app_name
from tapmap.model.appinfo.linux_process_root import UNAVAILABLE_FILESYSTEM
from tapmap.ui.formatting import humanize_camel_case

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="the Linux backend opens POSIX directory file descriptors"
)

# --- pure helpers: name resolution ---


def test_get_best_app_name_prefers_desktop_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """The package's .desktop display name wins over the package name and filename."""
    monkeypatch.setattr(
        pkg_info, "find_desktop_name", lambda root_fd, package: "Visual Studio Code"
    )

    assert _get_best_app_name(-1, "/usr/share/code/code", "code") == "Visual Studio Code"


def test_get_best_app_name_falls_back_to_package_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """The dpkg package name is used when there's no .desktop entry (e.g. a CLI tool)."""
    monkeypatch.setattr(pkg_info, "find_desktop_name", lambda root_fd, package: None)

    assert _get_best_app_name(-1, "/usr/bin/curl", "curl") == "curl"


# --- LinuxAppInfoBackend.resolve_identity(): fast, synchronous, always runs ---


def test_resolve_identity_owned_package_defers_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A package-owned executable resolves name/creator but defers verification_status."""
    monkeypatch.setattr(pkg_info, "find_owning_package", lambda root_fd, path: "curl")
    monkeypatch.setattr(pkg_info, "find_desktop_name", lambda root_fd, package: None)
    monkeypatch.setattr(pkg_info, "find_creator", lambda root_fd, package: None)
    backend = LinuxAppInfoBackend()

    identity = backend.resolve_identity("/usr/bin/curl", None)

    assert identity.name == "curl"
    assert identity.creator == "Unknown"
    assert identity.verification_status is None
    assert identity.signature_state is None


def test_resolve_identity_unpackaged_executable_is_terminal_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An executable owned by no dpkg package is a terminal UNKNOWN - nothing to defer."""
    monkeypatch.setattr(pkg_info, "find_owning_package", lambda root_fd, path: None)
    backend = LinuxAppInfoBackend()

    identity = backend.resolve_identity("/snap/firefox/current/usr/lib/firefox/firefox", None)

    assert identity.name == "firefox"
    assert identity.creator == "Unknown"
    assert identity.verification_status == VerificationStatus.UNKNOWN
    assert identity.signature_state == "Unpackaged"
    assert humanize_camel_case(identity.signature_state) == "Unpackaged"


@pytest.mark.skipif(
    platform.system() != "Linux",
    reason="exercises Linux executable symlink resolution",
)
def test_resolve_identity_uses_realpath_before_package_lookup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A symlinked executable is resolved to its real path before dpkg ownership lookup."""
    backend = LinuxAppInfoBackend()

    target = tmp_path / "python3.12"
    target.write_bytes(b"")
    symlink = tmp_path / "python3"
    symlink.symlink_to(target)

    seen_paths: list[str] = []

    def record_and_reject(root_fd: int, path: str) -> None:
        seen_paths.append(path)
        return None

    monkeypatch.setattr(pkg_info, "find_owning_package", record_and_reject)

    backend.resolve_identity(str(symlink), None)

    assert seen_paths == [os.path.realpath(str(symlink))]
    assert seen_paths[0] != str(symlink)


# --- LinuxAppInfoBackend.resolve_verification(): expensive, deferred, orchestration ---


def _identity(*, name: str = "curl", creator: str = "Unknown") -> ApplicationMetadata:
    """Return a minimal deferred identity result, as resolve_identity() would produce."""
    return ApplicationMetadata(
        name=name,
        creator=creator,
        verification_status=None,
        signature_state=None,
        signature_state_details=None,
    )


def test_resolve_verification_matching_checksum_is_verified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A package-owned executable matching its recorded checksum is PackageVerified/VERIFIED."""
    backend = LinuxAppInfoBackend()

    monkeypatch.setattr(pkg_info, "find_owning_package", lambda root_fd, path: "tapmap")
    monkeypatch.setattr(
        pkg_info,
        "check_executable_checksum",
        lambda root_fd, package, real_path: pkg_info.ChecksumResult.MATCH,
    )

    metadata = backend.resolve_verification(
        "/usr/bin/tapmap", None, _identity(name="tapmap", creator="Ola Lie <ola@tip.no>")
    )

    assert metadata.name == "tapmap"
    assert metadata.creator == "Ola Lie <ola@tip.no>"
    assert metadata.verification_status == VerificationStatus.VERIFIED
    assert metadata.signature_state == "PackageVerified"
    assert metadata.signature_state_details is None
    assert humanize_camel_case(metadata.signature_state) == "Package verified"


def test_resolve_verification_checksum_mismatch_fails_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A package-owned executable whose contents differ from the recorded checksum is FAILED."""
    backend = LinuxAppInfoBackend()

    monkeypatch.setattr(pkg_info, "find_owning_package", lambda root_fd, path: "curl")
    monkeypatch.setattr(
        pkg_info,
        "check_executable_checksum",
        lambda root_fd, package, real_path: pkg_info.ChecksumResult.MISMATCH,
    )

    metadata = backend.resolve_verification("/usr/bin/curl", None, _identity())

    assert metadata.verification_status == VerificationStatus.FAILED
    assert metadata.signature_state == "PackageModified"
    assert humanize_camel_case(metadata.signature_state) == "Package modified"


def test_resolve_verification_unavailable_checksum_is_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing checksum evidence is UNKNOWN, never FAILED."""
    backend = LinuxAppInfoBackend()

    monkeypatch.setattr(pkg_info, "find_owning_package", lambda root_fd, path: "curl")
    monkeypatch.setattr(
        pkg_info,
        "check_executable_checksum",
        lambda root_fd, package, real_path: pkg_info.ChecksumResult.UNAVAILABLE,
    )

    metadata = backend.resolve_verification("/usr/bin/curl", None, _identity())

    assert metadata.verification_status == VerificationStatus.UNKNOWN
    assert metadata.signature_state == "PackageChecksumUnavailable"
    assert humanize_camel_case(metadata.signature_state) == "Package checksum unavailable"


def test_resolve_verification_handles_package_removed_between_identity_and_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A package removed after resolve_identity() ran resolves to a terminal UNKNOWN, not a crash."""  # noqa: E501
    backend = LinuxAppInfoBackend()

    monkeypatch.setattr(pkg_info, "find_owning_package", lambda root_fd, path: None)

    metadata = backend.resolve_verification("/usr/bin/curl", None, _identity())

    assert metadata.verification_status == VerificationStatus.UNKNOWN
    assert metadata.signature_state == "Unpackaged"
    assert metadata.name == "curl"
    assert metadata.creator == "Unknown"


@pytest.mark.skipif(
    platform.system() != "Linux",
    reason="exercises Linux executable symlink resolution",
)
def test_resolve_verification_checks_integrity_against_the_resolved_real_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A package-owned symlinked executable's integrity is checked against its real path."""
    backend = LinuxAppInfoBackend()

    target = tmp_path / "curl-3.2.1"
    target.write_bytes(b"")
    symlink = tmp_path / "curl"
    symlink.symlink_to(target)

    seen: list[tuple[str, str]] = []

    def record_and_confirm(root_fd: int, package: str, real_path: str) -> pkg_info.ChecksumResult:
        """Record the checksum lookup arguments and return a match."""
        seen.append((package, real_path))
        return pkg_info.ChecksumResult.MATCH

    monkeypatch.setattr(pkg_info, "find_owning_package", lambda root_fd, path: "curl")
    monkeypatch.setattr(pkg_info, "check_executable_checksum", record_and_confirm)

    backend.resolve_verification(str(symlink), None, _identity())

    assert seen == [("curl", os.path.realpath(str(symlink)))]


# Process filesystems


def _use_foreign_root(
    monkeypatch: pytest.MonkeyPatch, backend: LinuxAppInfoBackend, root: Path
) -> list[int]:
    """Make backend open root for any filesystem key; return the descriptors it opened."""
    opened: list[int] = []

    def open_root(filesystem_key: str | None) -> int:
        """Open root and remember its descriptor."""
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        opened.append(fd)
        return fd

    monkeypatch.setattr(backend._roots, "open_root", open_root)
    return opened


def _is_closed(fd: int) -> bool:
    """Return True if fd is no longer an open descriptor."""
    try:
        os.fstat(fd)
    except OSError:
        return True
    return False


def test_resolve_identity_reads_the_foreign_filesystem_without_resolving_symlinks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A foreign filesystem's exe path is looked up unchanged beneath that root, then released."""
    backend = LinuxAppInfoBackend()
    opened = _use_foreign_root(monkeypatch, backend, tmp_path)
    seen: list[tuple[int, str]] = []

    def record_owner(root_fd: int, path: str) -> str:
        """Record the ownership lookup arguments and return curl."""
        seen.append((root_fd, path))
        return "curl"

    monkeypatch.setattr(pkg_info, "find_owning_package", record_owner)
    monkeypatch.setattr(pkg_info, "find_desktop_name", lambda root_fd, package: None)
    monkeypatch.setattr(pkg_info, "find_creator", lambda root_fd, package: None)

    identity = backend.resolve_identity("/usr/bin/python3", "12:34")

    assert identity.name == "curl"
    assert seen == [(opened[0], "/usr/bin/python3")]
    assert _is_closed(opened[0])


def test_unavailable_filesystem_identity_is_terminal_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without a readable root the result is named after the file, not looked up elsewhere."""
    backend = LinuxAppInfoBackend()

    def find_owning_package(root_fd: int, path: str) -> str:
        """Fail the test if any package lookup happens."""
        raise AssertionError("no lookup without a filesystem")

    monkeypatch.setattr(pkg_info, "find_owning_package", find_owning_package)

    identity = backend.resolve_identity("/usr/bin/curl", UNAVAILABLE_FILESYSTEM)

    assert identity.name == "curl"
    assert identity.creator == "Unknown"
    assert identity.verification_status == VerificationStatus.UNKNOWN
    assert identity.signature_state is None


def test_verification_without_a_remaining_process_is_unknown() -> None:
    """A filesystem whose processes have all exited leaves the checksum unavailable."""
    backend = LinuxAppInfoBackend()

    metadata = backend.resolve_verification("/usr/bin/curl", "12:34", _identity())

    assert metadata.verification_status == VerificationStatus.UNKNOWN
    assert metadata.signature_state == "PackageChecksumUnavailable"
    assert metadata.name == "curl"


def test_resolve_verification_checks_the_foreign_filesystem_and_releases_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verification compares the checksum beneath the foreign root and closes it afterwards."""
    backend = LinuxAppInfoBackend()
    opened = _use_foreign_root(monkeypatch, backend, tmp_path)
    seen: list[tuple[int, str, str]] = []

    def record_checksum(root_fd: int, package: str, real_path: str) -> pkg_info.ChecksumResult:
        """Record the checksum lookup arguments and return a mismatch."""
        seen.append((root_fd, package, real_path))
        return pkg_info.ChecksumResult.MISMATCH

    monkeypatch.setattr(pkg_info, "find_owning_package", lambda root_fd, path: "curl")
    monkeypatch.setattr(pkg_info, "check_executable_checksum", record_checksum)

    metadata = backend.resolve_verification("/usr/bin/python3", "12:34", _identity())

    assert metadata.verification_status == VerificationStatus.FAILED
    assert seen == [(opened[0], "curl", "/usr/bin/python3")]
    assert _is_closed(opened[0])


def test_uncertain_package_ownership_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    """Uncertain ownership gives UNKNOWN in both identity and verification, never FAILED."""
    backend = LinuxAppInfoBackend()

    def find_owning_package(root_fd: int, path: str) -> str:
        """Report uncertain ownership."""
        raise pkg_info.PackageOwnershipUncertain("several owners")

    monkeypatch.setattr(pkg_info, "find_owning_package", find_owning_package)

    identity = backend.resolve_identity("/usr/bin/curl", None)
    metadata = backend.resolve_verification("/usr/bin/curl", None, _identity())

    assert identity.name == "curl"
    assert identity.verification_status == VerificationStatus.UNKNOWN
    assert identity.signature_state is None
    assert metadata.verification_status == VerificationStatus.UNKNOWN
    assert metadata.signature_state == "PackageChecksumUnavailable"


def test_backend_matches_sandboxed_processes_against_the_reference_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The backend's process filesystem registry uses the given reference process."""
    references: list[int | None] = []

    def process_roots(reference_pid: int | None = None) -> object:
        """Record the reference process and return a stand-in registry."""
        references.append(reference_pid)
        return object()

    monkeypatch.setattr(appinfo_linux, "ProcessRoots", process_roots)

    LinuxAppInfoBackend(reference_pid=1)
    LinuxAppInfoBackend()

    assert references == [1, None]
