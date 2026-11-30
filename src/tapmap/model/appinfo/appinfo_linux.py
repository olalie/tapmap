"""Linux AppInfo backend: dpkg package ownership and recorded checksums (Debian/Ubuntu only)."""

from __future__ import annotations

import os

from . import linux_package_info
from .app_info import ApplicationMetadata, VerificationStatus, _get_creator
from .linux_package_info import ChecksumResult


def _get_best_app_name(exe_path: str, package: str) -> str:
    """Return the best application name for display.

    Preference:
      1. The package's one unambiguous, visible .desktop entry name.
      2. The dpkg package name.
      3. Executable filename.
    """
    desktop_name = linux_package_info.find_desktop_name(package)
    return desktop_name or package or os.path.splitext(os.path.basename(exe_path))[0]


class LinuxAppInfoBackend:
    """Resolve ApplicationMetadata using dpkg package ownership and recorded checksums."""

    def resolve_identity(self, exe_path: str) -> ApplicationMetadata:
        """Resolve name/creator for one executable path (uncached).

        Terminal (verification_status set, nothing deferred) when the
        executable isn't owned by any dpkg package.
        """
        real_path = os.path.realpath(exe_path)
        package = linux_package_info.find_owning_package(real_path)

        if package is None:
            return ApplicationMetadata(
                name=os.path.splitext(os.path.basename(exe_path))[0],
                creator=_get_creator(None, None),
                verification_status=VerificationStatus.UNKNOWN,
                signature_state="Unpackaged",
                signature_state_details=None,
            )

        name = _get_best_app_name(exe_path, package)
        creator = _get_creator(linux_package_info.find_creator(package), None)
        return ApplicationMetadata(
            name=name,
            creator=creator,
            verification_status=None,
            signature_state=None,
            signature_state_details=None,
        )

    def resolve_verification(
        self, exe_path: str, identity: ApplicationMetadata
    ) -> ApplicationMetadata:
        """Resolve verification status using the executable's recorded package checksum.

        Return FAILED on a confirmed mismatch and UNKNOWN when the
        comparison cannot be completed.
        """
        real_path = os.path.realpath(exe_path)
        package = linux_package_info.find_owning_package(real_path)

        if package is None:
            # Package may have been removed since resolve_identity() ran.
            return ApplicationMetadata(
                name=identity.name,
                creator=identity.creator,
                verification_status=VerificationStatus.UNKNOWN,
                signature_state="Unpackaged",
                signature_state_details=None,
            )

        checksum_result = linux_package_info.check_executable_checksum(package, real_path)

        if checksum_result is ChecksumResult.MISMATCH:
            return ApplicationMetadata(
                name=identity.name,
                creator=identity.creator,
                verification_status=VerificationStatus.FAILED,
                signature_state="PackageModified",
                signature_state_details=None,
            )

        if checksum_result is ChecksumResult.UNAVAILABLE:
            return ApplicationMetadata(
                name=identity.name,
                creator=identity.creator,
                verification_status=VerificationStatus.UNKNOWN,
                signature_state="PackageChecksumUnavailable",
                signature_state_details=None,
            )

        return ApplicationMetadata(
            name=identity.name,
            creator=identity.creator,
            verification_status=VerificationStatus.VERIFIED,
            signature_state="PackageVerified",
            signature_state_details=None,
        )
