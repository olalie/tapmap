"""Linux AppInfo backend: dpkg package ownership and recorded checksums (Debian/Ubuntu only)."""

from __future__ import annotations

import os

from . import linux_package_info
from .app_info import ApplicationMetadata, VerificationStatus, _get_creator
from .linux_package_info import ChecksumResult, PackageOwnershipUncertain
from .linux_process_root import ProcessRoots


def _get_best_app_name(root_fd: int, exe_path: str, package: str) -> str:
    """Return the best application name for display.

    Preference:
      1. The package's one unambiguous, visible .desktop entry name.
      2. The dpkg package name.
      3. Executable filename.
    """
    desktop_name = linux_package_info.find_desktop_name(root_fd, package)
    return desktop_name or package or os.path.splitext(os.path.basename(exe_path))[0]


def _filename_metadata(exe_path: str, signature_state: str | None) -> ApplicationMetadata:
    """Return terminal UNKNOWN metadata named after the executable's filename."""
    return ApplicationMetadata(
        name=os.path.splitext(os.path.basename(exe_path))[0],
        creator=_get_creator(None, None),
        verification_status=VerificationStatus.UNKNOWN,
        signature_state=signature_state,
        signature_state_details=None,
    )


class LinuxAppInfoBackend:
    """Resolve ApplicationMetadata from the dpkg database of each process's own filesystem."""

    def __init__(self) -> None:
        """Create a backend with an empty process filesystem registry.

        Raises:
            OSError: If TapMap's own root cannot be read.
        """
        self._roots = ProcessRoots()

    def filesystem_key(self, pid: int | None) -> str | None:
        """Return the key of pid's filesystem root and remember pid as one of its users.

        Return None for TapMap's own filesystem or when pid is None, and
        linux_process_root.UNAVAILABLE_FILESYSTEM when pid's root cannot be read.
        For sandboxed processes, use TapMap's own filesystem when the executable
        is the same file.
        """
        return self._roots.filesystem_key(pid)

    def resolve_identity(self, exe_path: str, filesystem_key: str | None) -> ApplicationMetadata:
        """Resolve name/creator for one executable path in the given filesystem (uncached).

        Terminal (verification_status set, nothing deferred) when the
        filesystem is unavailable, package ownership is uncertain, or the
        executable isn't owned by any dpkg package.
        """
        try:
            root_fd = self._roots.open_root(filesystem_key)
        except OSError:
            return _filename_metadata(exe_path, None)

        try:
            real_path = _real_path(exe_path, filesystem_key)
            package = linux_package_info.find_owning_package(root_fd, real_path)
            if package is None:
                return _filename_metadata(exe_path, "Unpackaged")

            name = _get_best_app_name(root_fd, exe_path, package)
            creator = _get_creator(linux_package_info.find_creator(root_fd, package), None)
        except PackageOwnershipUncertain:
            return _filename_metadata(exe_path, None)
        finally:
            os.close(root_fd)

        return ApplicationMetadata(
            name=name,
            creator=creator,
            verification_status=None,
            signature_state=None,
            signature_state_details=None,
        )

    def resolve_verification(
        self, exe_path: str, filesystem_key: str | None, identity: ApplicationMetadata
    ) -> ApplicationMetadata:
        """Resolve verification status using the executable's recorded package checksum.

        Return FAILED on a confirmed mismatch and UNKNOWN when the
        comparison cannot be completed.
        """
        try:
            root_fd = self._roots.open_root(filesystem_key)
        except OSError:
            return _verification_metadata(
                identity, VerificationStatus.UNKNOWN, "PackageChecksumUnavailable"
            )

        try:
            real_path = _real_path(exe_path, filesystem_key)
            package = linux_package_info.find_owning_package(root_fd, real_path)
            if package is None:
                # Package may have been removed since resolve_identity() ran.
                return _verification_metadata(identity, VerificationStatus.UNKNOWN, "Unpackaged")

            checksum_result = linux_package_info.check_executable_checksum(
                root_fd, package, real_path
            )
        except PackageOwnershipUncertain:
            checksum_result = ChecksumResult.UNAVAILABLE
        finally:
            os.close(root_fd)

        if checksum_result is ChecksumResult.MISMATCH:
            return _verification_metadata(identity, VerificationStatus.FAILED, "PackageModified")
        if checksum_result is ChecksumResult.UNAVAILABLE:
            return _verification_metadata(
                identity, VerificationStatus.UNKNOWN, "PackageChecksumUnavailable"
            )
        return _verification_metadata(identity, VerificationStatus.VERIFIED, "PackageVerified")


def _real_path(exe_path: str, filesystem_key: str | None) -> str:
    """Return exe_path with symlinks resolved when it belongs to TapMap's own filesystem."""
    # realpath follows symlinks in TapMap's filesystem, not the process's.
    return os.path.realpath(exe_path) if filesystem_key is None else exe_path


def _verification_metadata(
    identity: ApplicationMetadata, status: VerificationStatus, signature_state: str
) -> ApplicationMetadata:
    """Return identity completed with a verification result."""
    return ApplicationMetadata(
        name=identity.name,
        creator=identity.creator,
        verification_status=status,
        signature_state=signature_state,
        signature_state_details=None,
    )
