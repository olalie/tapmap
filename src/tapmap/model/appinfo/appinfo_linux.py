"""Linux AppInfo backend: dpkg package ownership and recorded checksums, and snapd for Snaps."""

from __future__ import annotations

import os
import threading

from . import linux_package_info
from .app_info import ApplicationMetadata, VerificationStatus, _get_creator
from .linux_package_info import ChecksumResult, PackageOwnershipUncertain
from .linux_process_root import UNAVAILABLE_FILESYSTEM, ProcessRoots
from .linux_snap_info import (
    Snapd,
    SnapdResponseError,
    SnapdUnavailable,
    SnapRevision,
    find_snap_revision,
)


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
    """Resolve ApplicationMetadata from the dpkg database of each process's own filesystem.

    With Snap support, resolve executables in Snap revisions mounted in
    TapMap's filesystem from snapd instead.
    """

    def __init__(
        self, *, is_snap_supported: bool = False, reference_pid: int | None = None
    ) -> None:
        """Create a Linux backend with optional Snap support.

        Match sandboxed processes against the filesystem of reference_pid, or
        TapMap's own filesystem when reference_pid is None.

        Raises:
            OSError: If TapMap's own root cannot be read.
        """
        self._roots = ProcessRoots(reference_pid)
        self._snapd = Snapd() if is_snap_supported else None
        # Snap identities awaiting verification, by (filesystem key, executable path).
        self._pending_snaps: dict[tuple[str | None, str], SnapRevision] = {}
        self._pending_snaps_lock = threading.Lock()

    def filesystem_key(self, pid: int | None) -> str | None:
        """Return the key of pid's filesystem root and remember pid as one of its users.

        Return None for TapMap's own filesystem or when pid is None, and
        linux_process_root.UNAVAILABLE_FILESYSTEM when pid's root cannot be read.
        For sandboxed processes, use the reference filesystem when the executable
        is the same file.
        """
        return self._roots.filesystem_key(pid)

    def resolve_identity(self, exe_path: str, filesystem_key: str | None) -> ApplicationMetadata:
        """Resolve application identity for an executable in the given filesystem (uncached).

        Terminal (verification_status set, nothing deferred) when the
        filesystem is unavailable, package ownership is uncertain, the
        executable isn't owned by any dpkg package, or snapd information for
        its Snap is unavailable.
        """
        if self._snapd is not None and filesystem_key != UNAVAILABLE_FILESYSTEM:
            snap_revision = find_snap_revision(exe_path)
            if snap_revision is not None:
                identity = _snap_identity(self._snapd, snap_revision)
                if identity.verification_status is None:
                    with self._pending_snaps_lock:
                        self._pending_snaps[(filesystem_key, exe_path)] = snap_revision
                return identity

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
        comparison cannot be completed. For executables that resolve_identity()
        identified as Snaps, use snapd's publisher information and revision
        assertion instead, and never return FAILED.
        """
        with self._pending_snaps_lock:
            snap_revision = self._pending_snaps.pop((filesystem_key, exe_path), None)
        if self._snapd is not None and snap_revision is not None:
            return _snap_verification(self._snapd, snap_revision, exe_path, identity)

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


def _snap_metadata(
    name: str,
    publisher: str | None,
    status: VerificationStatus,
    signature_state: str,
    signature_state_details: str | None = None,
) -> ApplicationMetadata:
    """Return complete metadata for a Snap executable."""
    return ApplicationMetadata(
        name=name,
        creator=_get_creator(None, publisher),
        verification_status=status,
        signature_state=signature_state,
        signature_state_details=signature_state_details,
    )


def _snap_identity(snapd: Snapd, revision: SnapRevision) -> ApplicationMetadata:
    """Return the Snap's name from snapd, deferring verification.

    Return terminal UNKNOWN metadata named after the instance when snapd
    information is unavailable.
    """
    try:
        name = snapd.snap_info(revision).name
    except (SnapdUnavailable, SnapdResponseError):
        return _snap_metadata(
            revision.instance, None, VerificationStatus.UNKNOWN, "SnapInfoUnavailable"
        )
    return ApplicationMetadata(
        name=name,
        creator=None,
        verification_status=None,
        signature_state=None,
        signature_state_details=None,
    )


def _snap_verification(
    snapd: Snapd, revision: SnapRevision, exe_path: str, identity: ApplicationMetadata
) -> ApplicationMetadata:
    """Return identity completed with the Snap's publisher and revision assertion.

    VERIFIED requires exe_path to still belong to the mounted revision, a Snap
    Store revision whose one snap-revision assertion names the Snap's
    publisher, and a publisher verified by the Snap Store.
    """
    if find_snap_revision(exe_path) != revision:
        return _snap_metadata(
            identity.name, None, VerificationStatus.UNKNOWN, "SnapInfoUnavailable"
        )
    if revision.is_local:
        return _snap_metadata(identity.name, None, VerificationStatus.UNKNOWN, "SnapLocal")

    try:
        info = snapd.snap_info(revision)
        if info.snap_id is None or info.publisher_id is None:
            return _snap_metadata(
                identity.name, None, VerificationStatus.UNKNOWN, "SnapInfoUnavailable"
            )
        developer_id = snapd.revision_developer_id(info.snap_id, revision)
    except (SnapdUnavailable, SnapdResponseError):
        return _snap_metadata(
            identity.name, None, VerificationStatus.UNKNOWN, "SnapInfoUnavailable"
        )

    if developer_id != info.publisher_id:
        return _snap_metadata(
            identity.name, None, VerificationStatus.UNKNOWN, "SnapRevisionUnverified"
        )
    if info.publisher_validation != "verified":
        return _snap_metadata(
            identity.name,
            info.publisher_name,
            VerificationStatus.UNKNOWN,
            "SnapPublisherNotVerified",
            info.publisher_validation,
        )
    return _snap_metadata(
        identity.name, info.publisher_name, VerificationStatus.VERIFIED, "SnapPublisherVerified"
    )
