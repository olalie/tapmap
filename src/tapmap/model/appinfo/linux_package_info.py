"""Debian package ownership, metadata and recorded checksum inspection via dpkg."""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
from enum import StrEnum
from typing import BinaryIO, Final

_SUBPROCESS_TIMEOUT_S: Final[float] = 5.0
_DPKG_INFO_DIR: Final[str] = "/var/lib/dpkg/info"
_READ_CHUNK_SIZE: Final[int] = 1 << 20
_MD5_HEX_DIGITS: Final[frozenset[str]] = frozenset("0123456789abcdef")

_GENERIC_MAINTAINERS = frozenset(
    {
        "Ubuntu Developers <ubuntu-devel-discuss@lists.ubuntu.com>",
        "Ubuntu Core Developers <ubuntu-devel-discuss@lists.ubuntu.com>",
    }
)


def find_owning_package(real_path: str) -> str | None:
    """Return the dpkg package owning real_path, or None if unowned/unavailable."""
    try:
        result = subprocess.run(
            ["dpkg", "-S", real_path],
            capture_output=True,
            text=True,
            check=False,
            timeout=_SUBPROCESS_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0 or not result.stdout:
        return None

    package = result.stdout.splitlines()[0].split(": ", 1)[0].strip()
    return package or None


class ChecksumResult(StrEnum):
    """Outcome of comparing an executable with its package's recorded checksum."""

    MATCH = "match"
    MISMATCH = "mismatch"
    UNAVAILABLE = "unavailable"


def check_executable_checksum(package: str, real_path: str) -> ChecksumResult:
    """Compare real_path with the MD5 checksum package recorded for it at installation.

    Return MATCH or MISMATCH only when a well-formed recorded checksum and the
    file's contents are both available. Return UNAVAILABLE when the package
    records no checksum for real_path, the recorded checksum is malformed, or
    the file cannot be read as a regular file.
    """
    expected = _recorded_md5(f"{_DPKG_INFO_DIR}/{package}.md5sums", real_path)
    if expected is None:
        return ChecksumResult.UNAVAILABLE

    actual = _file_md5(real_path)
    if actual is None:
        return ChecksumResult.UNAVAILABLE

    return ChecksumResult.MATCH if actual == expected else ChecksumResult.MISMATCH


def _recorded_md5(md5sums_path: str, real_path: str) -> str | None:
    """Return the lowercase MD5 recorded for real_path in a dpkg md5sums file.

    Return None if the file is unreadable, has no entry for real_path, or the
    entry's checksum is not 32 hexadecimal digits.
    """
    # md5sums lines are "<md5>  <path without leading slash>"; some third-party
    # packages (e.g. gh) record the path with a leading "./", which dpkg accepts.
    wanted_path = os.fsencode(real_path.lstrip("/"))
    md5sums = _open_regular_file(md5sums_path)
    if md5sums is None:
        return None

    try:
        with md5sums:
            for line in md5sums:
                checksum, separator, path = line.rstrip(b"\n").partition(b"  ")
                if separator and path.removeprefix(b"./") == wanted_path:
                    recorded = checksum.decode("ascii", errors="replace").lower()
                    is_well_formed = len(recorded) == 32 and set(recorded) <= _MD5_HEX_DIGITS
                    return recorded if is_well_formed else None
    except OSError:
        return None
    return None


def _file_md5(path: str) -> str | None:
    """Return the lowercase MD5 of path's contents, or None if it cannot be read."""
    file = _open_regular_file(path)
    if file is None:
        return None

    # Integrity comparison against dpkg's record, not a security primitive;
    # usedforsecurity=False keeps MD5 available on FIPS-restricted systems.
    digest = hashlib.md5(usedforsecurity=False)
    try:
        with file:
            while chunk := file.read(_READ_CHUNK_SIZE):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def _open_regular_file(path: str) -> BinaryIO | None:
    """Open a regular file for binary reading, or return None if unavailable."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return None

    try:
        is_regular_file = stat.S_ISREG(os.fstat(fd).st_mode)
    except OSError:
        is_regular_file = False
    if not is_regular_file:
        os.close(fd)
        return None
    return os.fdopen(fd, "rb")


def find_creator(package: str) -> str | None:
    """Return package's Maintainer, or None if unavailable or a generic distro team."""
    try:
        result = subprocess.run(
            ["dpkg-query", "-W", "-f=${Maintainer}", package],
            capture_output=True,
            text=True,
            check=False,
            timeout=_SUBPROCESS_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None

    maintainer = result.stdout.strip()
    if not maintainer or maintainer in _GENERIC_MAINTAINERS:
        return None
    return maintainer


def _package_desktop_files(package: str) -> list[str]:
    """Return package's installed .desktop file paths under /usr/share/applications."""
    try:
        result = subprocess.run(
            ["dpkg", "-L", package],
            capture_output=True,
            text=True,
            check=False,
            timeout=_SUBPROCESS_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode != 0:
        return []
    return [
        line
        for line in result.stdout.splitlines()
        if line.startswith("/usr/share/applications/") and line.endswith(".desktop")
    ]


def _parse_primary_desktop_entry(desktop_path: str) -> str | None:
    """Return Name= from a .desktop file's [Desktop Entry] section, or None if NoDisplay=true."""
    try:
        with open(desktop_path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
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
            name = value.strip()
    return name


def find_desktop_name(package: str) -> str | None:
    """Return package's display name from its one visible .desktop entry, if unambiguous."""
    desktop_files = _package_desktop_files(package)
    displayed_names = [
        name for f in desktop_files if (name := _parse_primary_desktop_entry(f)) is not None
    ]
    return displayed_names[0] if len(displayed_names) == 1 else None
