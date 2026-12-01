"""Debian package ownership, metadata and recorded checksums from the dpkg database.

Every lookup reads the database beneath a filesystem root directory, given as
a file descriptor, and never leaves that root.
"""

from __future__ import annotations

import hashlib
import os
import re
from enum import StrEnum
from typing import Final

from .linux_root_files import (
    ReadLimitExceeded,
    is_missing,
    open_regular_file,
    read_directory_files,
    read_regular_file,
)

_DPKG_INFO_DIR: Final[str] = "/var/lib/dpkg/info"
_DPKG_STATUS: Final[str] = "/var/lib/dpkg/status"
_DPKG_DIVERSIONS: Final[str] = "/var/lib/dpkg/diversions"
# Limits about 5-15x above a desktop system with 1,850 packages.
_MAX_CONTROL_FILE_SIZE: Final[int] = 8 << 20
_MAX_STATUS_FILE_SIZE: Final[int] = 32 << 20
_MAX_FILE_LISTS_SIZE: Final[int] = 256 << 20
_MAX_INFO_ENTRIES: Final[int] = 100_000
_MAX_EXECUTABLE_SIZE: Final[int] = 2 << 30
_MAX_DESKTOP_FILE_SIZE: Final[int] = 256 << 10
_MAX_DESKTOP_FILES: Final[int] = 64
_MAX_TEXT_LENGTH: Final[int] = 200
_READ_CHUNK_SIZE: Final[int] = 1 << 20
_MD5_HEX_DIGITS: Final[frozenset[str]] = frozenset("0123456789abcdef")
_STANZA_FIELD = re.compile(rb"^([A-Za-z0-9-]+):[ \t]*(.*)$", re.MULTILINE)
# Status values whose files and recorded checksums are complete, including
# pending trigger processing.
_INSTALLED_STATES: Final[tuple[bytes, ...]] = (
    b" installed",
    b" triggers-pending",
    b" triggers-awaited",
)
_LOCAL_DIVERSION: Final[bytes] = b":"
# dpkg's package name syntax, optionally architecture-qualified.
_PACKAGE_LIST_NAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9+.-]*(?::[a-z0-9-]+)?\.list")

_GENERIC_MAINTAINERS = frozenset(
    {
        "Ubuntu Developers <ubuntu-devel-discuss@lists.ubuntu.com>",
        "Ubuntu Core Developers <ubuntu-devel-discuss@lists.ubuntu.com>",
    }
)


class PackageOwnershipUncertain(Exception):
    """The package owning a path cannot be determined reliably."""


def find_owning_package(root_fd: int, real_path: str) -> str | None:
    """Return the package that owns the file at real_path, or None if no package owns it.

    A diverted path belongs to the diverting package, or to no package for a
    local diversion. Packages are named as in the dpkg database, including
    an ":arch" qualifier where dpkg uses one.

    Raises:
        PackageOwnershipUncertain: If the diversions cannot be read, the
            diverting package does not list real_path, or the database
            exceeds the lookup limits.
    """
    path = os.fsencode(real_path)
    diverting_package = _diverting_package(root_fd, path)
    if diverting_package == _LOCAL_DIVERSION:
        return None

    # dpkg lets several packages list one path only for diversions and for
    # Multi-Arch "same" instances, whose files are identical.
    try:
        for name, listing in read_directory_files(
            root_fd,
            _DPKG_INFO_DIR,
            ".list",
            max_file_size=_MAX_CONTROL_FILE_SIZE,
            max_total_size=_MAX_FILE_LISTS_SIZE,
            max_entries=_MAX_INFO_ENTRIES,
        ):
            if not _PACKAGE_LIST_NAME_PATTERN.fullmatch(name):
                continue
            package = name.removesuffix(".list")
            is_owner = diverting_package is None or _is_diverting_package(
                package, diverting_package
            )
            if is_owner and _file_list_contains_path(listing, path):
                return package
    except ReadLimitExceeded as exc:
        raise PackageOwnershipUncertain(str(exc)) from exc

    if diverting_package is not None:
        raise PackageOwnershipUncertain(f"Diverting package does not list {real_path}")
    return None


def _file_list_contains_path(listing: bytes, path: bytes) -> bool:
    """Return True if a dpkg file list contains path as a whole line."""
    return (
        listing == path
        or listing.startswith(path + b"\n")
        or listing.endswith(b"\n" + path)
        or b"\n" + path + b"\n" in listing
    )


def _is_diverting_package(package: str, diverting_package: bytes) -> bool:
    """Return True if package is the package named in a diversion record.

    Names must match; ":arch" qualifiers must match only when both have one.
    """
    name, _, architecture = package.encode().partition(b":")
    diverting_name, _, diverting_architecture = diverting_package.partition(b":")
    return name == diverting_name and (
        not architecture or not diverting_architecture or architecture == diverting_architecture
    )


def _diverting_package(root_fd: int, path: bytes) -> bytes | None:
    """Return the package recorded as diverting path, b":" for a local diversion, or None.

    Raises:
        PackageOwnershipUncertain: If the diversions file exists but cannot be read.
    """
    diversions = read_regular_file(root_fd, _DPKG_DIVERSIONS, _MAX_CONTROL_FILE_SIZE)
    if diversions is None:
        if is_missing(root_fd, _DPKG_DIVERSIONS):
            return None
        raise PackageOwnershipUncertain("Diversions file cannot be read")

    # Entries are three lines: diverted path, new path, diverting package.
    lines = diversions.split(b"\n")
    for index in range(0, len(lines) - 2, 3):
        if lines[index] == path:
            return lines[index + 2]
    return None


class ChecksumResult(StrEnum):
    """Outcome of comparing an executable with its package's recorded checksum."""

    MATCH = "match"
    MISMATCH = "mismatch"
    UNAVAILABLE = "unavailable"


def check_executable_checksum(root_fd: int, package: str, real_path: str) -> ChecksumResult:
    """Compare real_path with the MD5 checksum package recorded for it at installation.

    Return MATCH or MISMATCH only when package is installed and a well-formed
    recorded checksum and the file's contents are both available. Return
    UNAVAILABLE when package is not in an installed state, records no
    checksum for real_path, the recorded checksum is malformed, or the file
    cannot be read as a regular file within the size limit for executables.
    """
    # During an upgrade, files and recorded checksums can briefly disagree.
    status = read_regular_file(root_fd, _DPKG_STATUS, _MAX_STATUS_FILE_SIZE)
    fields = _package_fields(status, package) if status is not None else None
    if fields is None or not fields.get(b"Status", b"").endswith(_INSTALLED_STATES):
        return ChecksumResult.UNAVAILABLE

    expected = _recorded_md5(root_fd, package, real_path)
    if expected is None:
        return ChecksumResult.UNAVAILABLE

    actual = _file_md5(root_fd, real_path)
    if actual is None:
        return ChecksumResult.UNAVAILABLE

    return ChecksumResult.MATCH if actual == expected else ChecksumResult.MISMATCH


def _recorded_md5(root_fd: int, package: str, real_path: str) -> str | None:
    """Return the lowercase MD5 recorded for real_path in the package's md5sums file.

    Return None if the file is unavailable, has no entry for real_path, or the
    entry's checksum is not 32 hexadecimal digits.
    """
    md5sums = read_regular_file(
        root_fd, f"{_DPKG_INFO_DIR}/{package}.md5sums", _MAX_CONTROL_FILE_SIZE
    )
    if md5sums is None:
        return None

    # md5sums lines are "<md5>  <path without leading slash>"; some third-party
    # packages (e.g. gh) record the path with a leading "./", which dpkg accepts.
    wanted_path = os.fsencode(real_path.lstrip("/"))
    for line in md5sums.split(b"\n"):
        checksum, separator, path = line.partition(b"  ")
        if separator and path.removeprefix(b"./") == wanted_path:
            recorded = checksum.decode("ascii", errors="replace").lower()
            is_well_formed = len(recorded) == 32 and set(recorded) <= _MD5_HEX_DIGITS
            return recorded if is_well_formed else None
    return None


def _file_md5(root_fd: int, path: str) -> str | None:
    """Return the lowercase MD5 of path's contents.

    Return None if the file cannot be read or exceeds the size limit for
    executables, also when it grows while being read.
    """
    file = open_regular_file(root_fd, path)
    if file is None:
        return None

    # Integrity comparison against dpkg's record, not a security primitive;
    # usedforsecurity=False keeps MD5 available on FIPS-restricted systems.
    digest = hashlib.md5(usedforsecurity=False)
    bytes_read = 0
    try:
        with file:
            if os.fstat(file.fileno()).st_size > _MAX_EXECUTABLE_SIZE:
                return None
            while chunk := file.read(_READ_CHUNK_SIZE):
                bytes_read += len(chunk)
                if bytes_read > _MAX_EXECUTABLE_SIZE:
                    return None
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def find_creator(root_fd: int, package: str) -> str | None:
    """Return package's Maintainer, or None if unavailable or a generic distro team."""
    status = read_regular_file(root_fd, _DPKG_STATUS, _MAX_STATUS_FILE_SIZE)
    if status is None:
        return None

    fields = _package_fields(status, package)
    if fields is None:
        return None

    maintainer = _clean_text(fields.get(b"Maintainer", b"").decode("utf-8", errors="replace"))
    if not maintainer or maintainer in _GENERIC_MAINTAINERS:
        return None
    return maintainer


def _package_fields(status: bytes, package: str) -> dict[bytes, bytes] | None:
    """Return the single-line fields of package's stanza in a dpkg status file.

    package may carry an ":arch" qualifier. Return None if no stanza matches.
    Assumes Package is the first field of each stanza, as dpkg writes it.
    """
    name, _, architecture = package.partition(":")
    package_line = re.compile(rb"^Package: " + re.escape(name.encode()) + rb"$", re.MULTILINE)
    for match in package_line.finditer(status):
        end = status.find(b"\n\n", match.start())
        stanza = status[match.start() : end if end >= 0 else len(status)]
        fields = dict(_STANZA_FIELD.findall(stanza))
        if architecture and fields.get(b"Architecture") != architecture.encode():
            continue
        return fields
    return None


def _package_desktop_files(root_fd: int, package: str) -> list[str]:
    """Return the .desktop paths under /usr/share/applications in package's file list.

    Listed paths need not exist.
    """
    listing = read_regular_file(root_fd, f"{_DPKG_INFO_DIR}/{package}.list", _MAX_CONTROL_FILE_SIZE)
    if listing is None:
        return []
    return [
        os.fsdecode(line)
        for line in listing.split(b"\n")
        if line.startswith(b"/usr/share/applications/") and line.endswith(b".desktop")
    ]


def _parse_primary_desktop_entry(root_fd: int, desktop_path: str) -> str | None:
    """Return Name= from a .desktop file's [Desktop Entry] section, or None if NoDisplay=true."""
    data = read_regular_file(root_fd, desktop_path, _MAX_DESKTOP_FILE_SIZE)
    if data is None:
        return None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None

    name = None
    in_main_section = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("["):
            in_main_section = stripped == "[Desktop Entry]"
            continue
        if not in_main_section or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        key = key.strip()
        if key == "NoDisplay" and value.strip().lower() == "true":
            return None
        if key == "Name" and name is None:
            name = _clean_text(value)
    return name


def find_desktop_name(root_fd: int, package: str) -> str | None:
    """Return package's display name from its one visible .desktop entry.

    Return None if the package lists no visible .desktop entry, more than one,
    or more .desktop files than the lookup limit.
    """
    desktop_files = _package_desktop_files(root_fd, package)
    if len(desktop_files) > _MAX_DESKTOP_FILES:
        return None

    displayed_name = None
    for desktop_file in desktop_files:
        name = _parse_primary_desktop_entry(root_fd, desktop_file)
        if name is None:
            continue
        if displayed_name is not None:
            return None
        displayed_name = name
    return displayed_name


def _clean_text(value: str) -> str:
    """Return value without non-printable characters, stripped and length-limited."""
    printable = "".join(character for character in value if character.isprintable())
    return printable.strip()[:_MAX_TEXT_LENGTH].strip()
