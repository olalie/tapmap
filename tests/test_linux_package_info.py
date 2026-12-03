"""Test dpkg package ownership, metadata and recorded checksum lookups beneath a root."""

from __future__ import annotations

import hashlib
import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from tapmap.model.appinfo import linux_package_info as pkg_info

pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="dpkg lookups use Linux O_PATH descriptors and /proc"
)

_INFO = "/var/lib/dpkg/info"
_UBUNTU_DEVELOPERS = "Ubuntu Developers <ubuntu-devel-discuss@lists.ubuntu.com>"
_UBUNTU_CORE_DEVELOPERS = "Ubuntu Core Developers <ubuntu-devel-discuss@lists.ubuntu.com>"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """Return an empty directory used as the filesystem root."""
    directory = tmp_path / "root"
    directory.mkdir()
    return directory


@pytest.fixture
def root_fd(root: Path) -> Iterator[int]:
    """Yield a directory file descriptor for root."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    yield fd
    os.close(fd)


def _write(root: Path, path: str, content: bytes) -> Path:
    """Write content to path beneath root, creating parent directories."""
    target = root / path.lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def _write_list(root: Path, package: str, paths: list[str]) -> None:
    """Write a dpkg file list for package."""
    _write(root, f"{_INFO}/{package}.list", "".join(f"{p}\n" for p in paths).encode())


def _write_installed_package_md5sums(root: Path, package: str, lines: list[str]) -> None:
    """Write a dpkg md5sums control file for package and record package as installed."""
    _write(root, f"{_INFO}/{package}.md5sums", "".join(f"{line}\n" for line in lines).encode())
    name, _, architecture = package.partition(":")
    _write_status(root, [_stanza(name, "Maintainer", architecture=architecture or "amd64")])


def _md5sums_line(path: str, content: bytes) -> str:
    """Return the md5sums line dpkg records for a file at path with the given content."""
    return f"{hashlib.md5(content).hexdigest()}  {path.lstrip('/')}"


def _stanza(
    package: str,
    maintainer: str,
    *,
    status: str = "install ok installed",
    architecture: str = "amd64",
) -> str:
    """Return a dpkg status file stanza."""
    return (
        f"Package: {package}\n"
        f"Status: {status}\n"
        f"Architecture: {architecture}\n"
        f"Maintainer: {maintainer}\n"
        "Description: test package\n"
        " continuation line\n"
    )


def _write_status(root: Path, stanzas: list[str]) -> None:
    """Write a dpkg status file from stanzas."""
    _write(root, "/var/lib/dpkg/status", "\n".join(stanzas).encode())


# find_owning_package


def test_find_owning_package_returns_the_listing_package(root: Path, root_fd: int) -> None:
    """The package whose file list contains the exact path owns it."""
    _write_list(root, "curl", ["/usr", "/usr/bin", "/usr/bin/curl"])
    _write_list(root, "libcurl4t64:amd64", ["/usr/lib/x86_64-linux-gnu/libcurl.so.4"])

    assert pkg_info.find_owning_package(root_fd, "/usr/bin/curl") == "curl"
    assert (
        pkg_info.find_owning_package(root_fd, "/usr/lib/x86_64-linux-gnu/libcurl.so.4")
        == "libcurl4t64:amd64"
    )


def test_find_owning_package_matches_whole_lines_only(root: Path, root_fd: int) -> None:
    """A path that is only a prefix or suffix of a listed path is not owned."""
    _write_list(root, "curl", ["/usr/bin/curl-config", "/opt/usr/bin/curl"])

    assert pkg_info.find_owning_package(root_fd, "/usr/bin/curl") is None


def test_find_owning_package_treats_glob_characters_literally(root: Path, root_fd: int) -> None:
    """A path containing glob characters, such as coreutils' "[", is matched literally."""
    _write_list(root, "coreutils", ["/usr/bin/[", "/usr/bin/a"])

    assert pkg_info.find_owning_package(root_fd, "/usr/bin/[") == "coreutils"
    assert pkg_info.find_owning_package(root_fd, "/usr/bin/?") is None


def test_find_owning_package_reads_a_last_line_without_newline(root: Path, root_fd: int) -> None:
    """The final entry of a file list is found even without a trailing newline."""
    _write(root, f"{_INFO}/curl.list", b"/usr/bin\n/usr/bin/curl")

    assert pkg_info.find_owning_package(root_fd, "/usr/bin/curl") == "curl"


def test_find_owning_package_ignores_other_control_files(root: Path, root_fd: int) -> None:
    """Only *.list files declare ownership."""
    _write(root, f"{_INFO}/curl.conffiles", b"/usr/bin/curl\n")

    assert pkg_info.find_owning_package(root_fd, "/usr/bin/curl") is None


def test_find_owning_package_none_without_dpkg_database(root_fd: int) -> None:
    """A filesystem without a dpkg database owns nothing."""
    assert pkg_info.find_owning_package(root_fd, "/usr/bin/curl") is None


def _write_diversions(root: Path, entries: list[tuple[str, str, str]]) -> None:
    """Write a dpkg diversions file from (diverted path, new path, package) entries."""
    lines = [line for entry in entries for line in entry]
    _write(root, "/var/lib/dpkg/diversions", "".join(f"{line}\n" for line in lines).encode())


def test_find_owning_package_uses_the_diverting_package(root: Path, root_fd: int) -> None:
    """A diverted path belongs to the diverting package, also under an ":arch" list name."""
    _write_list(root, "bash", ["/usr/bin/sh"])
    _write_list(root, "dash:amd64", ["/usr/bin/sh"])
    _write_diversions(root, [("/usr/bin/sh", "/usr/bin/sh.distrib", "dash")])

    assert pkg_info.find_owning_package(root_fd, "/usr/bin/sh") == "dash:amd64"


def test_find_owning_package_none_for_a_local_diversion(root: Path, root_fd: int) -> None:
    """A path diverted by the administrator belongs to no package."""
    _write_list(root, "man-db", ["/usr/bin/man"])
    _write_diversions(
        root,
        [
            ("/usr/bin/other", "/usr/bin/other.real", "other"),
            ("/usr/bin/man", "/usr/bin/man.REAL", ":"),
        ],
    )

    assert pkg_info.find_owning_package(root_fd, "/usr/bin/man") is None


@pytest.mark.parametrize(
    ("record", "lists", "expected"),
    [
        ("dash:i386", ["dash:amd64", "dash:i386"], "dash:i386"),
        ("dash:amd64", ["dash"], "dash"),
        ("dash", ["dash:i386"], "dash:i386"),
    ],
)
def test_find_owning_package_matches_qualified_diversion_records(
    root: Path, root_fd: int, record: str, lists: list[str], expected: str
) -> None:
    """Architecture qualifiers are compared when both the record and the list name have one."""
    for package in lists:
        _write_list(root, package, ["/usr/bin/sh"])
    _write_diversions(root, [("/usr/bin/sh", "/usr/bin/sh.distrib", record)])

    assert pkg_info.find_owning_package(root_fd, "/usr/bin/sh") == expected


def test_find_owning_package_uncertain_for_another_architecture_than_diverted(
    root: Path, root_fd: int
) -> None:
    """A diversion by one architecture is not satisfied by another architecture's list."""
    _write_list(root, "dash:amd64", ["/usr/bin/sh"])
    _write_diversions(root, [("/usr/bin/sh", "/usr/bin/sh.distrib", "dash:i386")])

    with pytest.raises(pkg_info.PackageOwnershipUncertain):
        pkg_info.find_owning_package(root_fd, "/usr/bin/sh")


def test_find_owning_package_uncertain_when_diversions_cannot_be_read(
    root: Path, root_fd: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An existing diversions file that cannot be read completely leaves ownership uncertain."""
    _write_list(root, "man-db", ["/usr/bin/man"])
    _write_diversions(root, [("/usr/bin/man", "/usr/bin/man.REAL", ":")])
    monkeypatch.setattr(pkg_info, "_MAX_CONTROL_FILE_SIZE", 16)

    with pytest.raises(pkg_info.PackageOwnershipUncertain):
        pkg_info.find_owning_package(root_fd, "/usr/bin/man")

    (root / "var" / "lib" / "dpkg" / "diversions").unlink()
    os.mkfifo(root / "var" / "lib" / "dpkg" / "diversions")
    with pytest.raises(pkg_info.PackageOwnershipUncertain):
        pkg_info.find_owning_package(root_fd, "/usr/bin/man")


def test_find_owning_package_ignores_lists_with_invalid_package_names(
    root: Path, root_fd: int
) -> None:
    """File lists whose names are not dpkg package names, including non-UTF-8 ones, are skipped."""
    info = root / "var" / "lib" / "dpkg" / "info"
    info.mkdir(parents=True)
    (Path(os.fsdecode(bytes(info))) / os.fsdecode(b"bad\xff.list")).write_bytes(b"/usr/bin/tool\n")
    _write_list(root, "Upper", ["/usr/bin/tool"])
    _write_list(root, "-dash", ["/usr/bin/tool"])

    assert pkg_info.find_owning_package(root_fd, "/usr/bin/tool") is None

    _write_list(root, "g++-13:amd64", ["/usr/bin/tool"])
    assert pkg_info.find_owning_package(root_fd, "/usr/bin/tool") == "g++-13:amd64"


def test_find_owning_package_uncertain_when_the_diverting_package_lists_no_file(
    root: Path, root_fd: int
) -> None:
    """A diversion whose package does not list the path leaves ownership uncertain."""
    _write_list(root, "man-db", ["/usr/bin/man"])
    _write_diversions(root, [("/usr/bin/man", "/usr/bin/man.real", "wrapper")])

    with pytest.raises(pkg_info.PackageOwnershipUncertain):
        pkg_info.find_owning_package(root_fd, "/usr/bin/man")


def test_find_owning_package_takes_the_first_list_in_name_order(root: Path, root_fd: int) -> None:
    """Several undiverted lists of one path, which dpkg prevents, resolve deterministically."""
    _write_list(root, "second", ["/usr/bin/tool"])
    _write_list(root, "first", ["/usr/bin/tool"])

    assert pkg_info.find_owning_package(root_fd, "/usr/bin/tool") == "first"


def test_find_owning_package_accepts_multiarch_instances(root: Path, root_fd: int) -> None:
    """Instances of one Multi-Arch package for several architectures share their files."""
    _write_list(root, "libtool:i386", ["/usr/share/doc/libtool/copyright"])
    _write_list(root, "libtool:amd64", ["/usr/share/doc/libtool/copyright"])

    assert (
        pkg_info.find_owning_package(root_fd, "/usr/share/doc/libtool/copyright") == "libtool:amd64"
    )


def test_find_owning_package_uncertain_beyond_the_read_limit(
    root: Path, root_fd: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """File lists exceeding the cumulative read limit leave ownership uncertain."""
    monkeypatch.setattr(pkg_info, "_MAX_FILE_LISTS_SIZE", 16)
    _write_list(root, "alpha", ["/usr/bin/alpha-tool"])
    _write_list(root, "beta", ["/usr/bin/tool"])

    with pytest.raises(pkg_info.PackageOwnershipUncertain):
        pkg_info.find_owning_package(root_fd, "/usr/bin/tool")


def test_find_owning_package_uncertain_beyond_the_entry_limit(
    root: Path, root_fd: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dpkg info directory with too many entries leaves ownership uncertain."""
    monkeypatch.setattr(pkg_info, "_MAX_INFO_ENTRIES", 2)
    _write_list(root, "curl", ["/usr/bin/curl"])
    _write_installed_package_md5sums(root, "curl", [])
    _write_list(root, "zstd", ["/usr/bin/zstd"])

    with pytest.raises(pkg_info.PackageOwnershipUncertain):
        pkg_info.find_owning_package(root_fd, "/usr/bin/curl")


# check_executable_checksum


def test_check_executable_checksum_match(root: Path, root_fd: int) -> None:
    """An executable whose contents equal the recorded checksum matches."""
    _write(root, "/usr/bin/curl", b"curl binary")
    _write_installed_package_md5sums(root, "curl", [_md5sums_line("/usr/bin/curl", b"curl binary")])

    result = pkg_info.check_executable_checksum(root_fd, "curl", "/usr/bin/curl")

    assert result is pkg_info.ChecksumResult.MATCH


def test_check_executable_checksum_mismatch(root: Path, root_fd: int) -> None:
    """An executable whose contents differ from the recorded checksum is a mismatch."""
    _write(root, "/usr/bin/curl", b"modified binary")
    _write_installed_package_md5sums(root, "curl", [_md5sums_line("/usr/bin/curl", b"curl binary")])

    result = pkg_info.check_executable_checksum(root_fd, "curl", "/usr/bin/curl")

    assert result is pkg_info.ChecksumResult.MISMATCH


def test_check_executable_checksum_ignores_other_files_of_the_package(
    root: Path, root_fd: int
) -> None:
    """Only the executable's own entry decides the result."""
    _write(root, "/usr/bin/curl", b"curl binary")
    _write_installed_package_md5sums(
        root,
        "curl",
        [
            _md5sums_line("/etc/curlrc", b"other content"),
            _md5sums_line("/usr/bin/curl", b"curl binary"),
        ],
    )

    result = pkg_info.check_executable_checksum(root_fd, "curl", "/usr/bin/curl")

    assert result is pkg_info.ChecksumResult.MATCH


def test_check_executable_checksum_uses_multiarch_control_file_name(
    root: Path, root_fd: int
) -> None:
    """A multi-arch package name ('pkg:arch') selects 'pkg:arch.md5sums'."""
    _write(root, "/usr/lib/libtool.so", b"library")
    _write_installed_package_md5sums(
        root, "libtool:amd64", [_md5sums_line("/usr/lib/libtool.so", b"library")]
    )

    result = pkg_info.check_executable_checksum(root_fd, "libtool:amd64", "/usr/lib/libtool.so")

    assert result is pkg_info.ChecksumResult.MATCH


def test_check_executable_checksum_accepts_dot_slash_recorded_paths(
    root: Path, root_fd: int
) -> None:
    """A recorded path written as './usr/...' (as some third-party packages do) still matches."""
    _write(root, "/usr/bin/gh", b"gh binary")
    checksum = hashlib.md5(b"gh binary").hexdigest()
    _write_installed_package_md5sums(root, "gh", [f"{checksum}  ./usr/bin/gh"])

    result = pkg_info.check_executable_checksum(root_fd, "gh", "/usr/bin/gh")

    assert result is pkg_info.ChecksumResult.MATCH


def test_check_executable_checksum_handles_paths_with_spaces(root: Path, root_fd: int) -> None:
    """A recorded path containing spaces is matched exactly."""
    _write(root, "/opt/My App/my app", b"app binary")
    _write_installed_package_md5sums(
        root, "my-app", [_md5sums_line("/opt/My App/my app", b"app binary")]
    )

    result = pkg_info.check_executable_checksum(root_fd, "my-app", "/opt/My App/my app")

    assert result is pkg_info.ChecksumResult.MATCH


def test_check_executable_checksum_reads_files_larger_than_one_chunk(
    root: Path, root_fd: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file spanning several read chunks is hashed completely."""
    monkeypatch.setattr(pkg_info, "_READ_CHUNK_SIZE", 4)
    content = b"0123456789abcdef-tail"
    _write(root, "/usr/bin/tool", content)
    _write_installed_package_md5sums(root, "tool", [_md5sums_line("/usr/bin/tool", content)])

    result = pkg_info.check_executable_checksum(root_fd, "tool", "/usr/bin/tool")

    assert result is pkg_info.ChecksumResult.MATCH


def test_check_executable_checksum_unavailable_without_md5sums_file(
    root: Path, root_fd: int
) -> None:
    """A package without a md5sums control file gives no evidence either way."""
    _write(root, "/usr/bin/tool", b"binary")

    result = pkg_info.check_executable_checksum(root_fd, "tool", "/usr/bin/tool")

    assert result is pkg_info.ChecksumResult.UNAVAILABLE


def test_check_executable_checksum_unavailable_without_entry_for_executable(
    root: Path, root_fd: int
) -> None:
    """A md5sums file without an entry for the executable gives no evidence either way."""
    _write(root, "/usr/bin/tool", b"binary")
    _write_installed_package_md5sums(root, "tool", [_md5sums_line("/usr/bin/other", b"other")])

    result = pkg_info.check_executable_checksum(root_fd, "tool", "/usr/bin/tool")

    assert result is pkg_info.ChecksumResult.UNAVAILABLE


@pytest.mark.parametrize(
    "recorded_checksum",
    [
        "not-a-checksum",
        "0" * 31,
        "0" * 33,
        "g" * 32,
        "",
    ],
)
def test_check_executable_checksum_unavailable_for_malformed_recorded_checksum(
    root: Path, root_fd: int, recorded_checksum: str
) -> None:
    """A malformed reference checksum is missing evidence, never a mismatch."""
    _write(root, "/usr/bin/tool", b"binary")
    _write_installed_package_md5sums(root, "tool", [f"{recorded_checksum}  usr/bin/tool"])

    result = pkg_info.check_executable_checksum(root_fd, "tool", "/usr/bin/tool")

    assert result is pkg_info.ChecksumResult.UNAVAILABLE


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("install ok half-installed", pkg_info.ChecksumResult.UNAVAILABLE),
        ("install ok unpacked", pkg_info.ChecksumResult.UNAVAILABLE),
        ("install ok triggers-pending", pkg_info.ChecksumResult.MATCH),
        ("hold ok installed", pkg_info.ChecksumResult.MATCH),
    ],
)
def test_check_executable_checksum_requires_an_installed_package(
    root: Path, root_fd: int, status: str, expected: pkg_info.ChecksumResult
) -> None:
    """Checksums are compared only for packages whose files are completely installed."""
    _write(root, "/usr/bin/tool", b"binary")
    _write_installed_package_md5sums(root, "tool", [_md5sums_line("/usr/bin/tool", b"binary")])
    _write_status(root, [_stanza("tool", "Maintainer", status=status)])

    assert pkg_info.check_executable_checksum(root_fd, "tool", "/usr/bin/tool") is expected


def test_check_executable_checksum_unavailable_above_the_executable_size_limit(
    root: Path, root_fd: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An executable larger than the limit is not hashed."""
    monkeypatch.setattr(pkg_info, "_MAX_EXECUTABLE_SIZE", 4)
    _write(root, "/usr/bin/tool", b"binary")
    _write_installed_package_md5sums(root, "tool", [_md5sums_line("/usr/bin/tool", b"binary")])

    result = pkg_info.check_executable_checksum(root_fd, "tool", "/usr/bin/tool")

    assert result is pkg_info.ChecksumResult.UNAVAILABLE


def test_file_md5_limit_holds_for_files_larger_than_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A file holding more than its reported size is still limited while hashing."""
    monkeypatch.setattr(pkg_info, "_MAX_EXECUTABLE_SIZE", 64)
    # /proc/self/status reports size 0 but holds more than 64 bytes.
    proc_fd = os.open("/proc", os.O_RDONLY | os.O_DIRECTORY)
    try:
        assert pkg_info._file_md5(proc_fd, "/self/status") is None
    finally:
        os.close(proc_fd)


def test_check_executable_checksum_unavailable_for_oversized_md5sums(
    root: Path, root_fd: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A md5sums file above the size limit is not read."""
    _write(root, "/usr/bin/tool", b"binary")
    _write_installed_package_md5sums(root, "tool", [_md5sums_line("/usr/bin/tool", b"binary")])
    monkeypatch.setattr(pkg_info, "_MAX_CONTROL_FILE_SIZE", 16)

    result = pkg_info.check_executable_checksum(root_fd, "tool", "/usr/bin/tool")

    assert result is pkg_info.ChecksumResult.UNAVAILABLE


def test_check_executable_checksum_unavailable_when_executable_is_missing(
    root: Path, root_fd: int
) -> None:
    """A recorded executable that no longer exists gives no evidence either way."""
    _write_installed_package_md5sums(root, "tool", [_md5sums_line("/usr/bin/tool", b"binary")])

    result = pkg_info.check_executable_checksum(root_fd, "tool", "/usr/bin/tool")

    assert result is pkg_info.ChecksumResult.UNAVAILABLE


@pytest.mark.skipif(
    sys.platform != "win32" and os.geteuid() == 0, reason="root bypasses file permissions"
)
def test_check_executable_checksum_unavailable_when_executable_is_unreadable(
    root: Path, root_fd: int
) -> None:
    """An executable the current user cannot read gives no evidence either way."""
    exe = _write(root, "/usr/bin/tool", b"binary")
    exe.chmod(0o000)
    _write_installed_package_md5sums(root, "tool", [_md5sums_line("/usr/bin/tool", b"binary")])

    try:
        result = pkg_info.check_executable_checksum(root_fd, "tool", "/usr/bin/tool")
    finally:
        exe.chmod(0o600)

    assert result is pkg_info.ChecksumResult.UNAVAILABLE


def test_check_executable_checksum_unavailable_for_fifo_without_blocking(
    root: Path, root_fd: int
) -> None:
    """A FIFO at the executable path is not read and does not block."""
    (root / "usr" / "bin").mkdir(parents=True)
    os.mkfifo(root / "usr" / "bin" / "tool")
    _write_installed_package_md5sums(root, "tool", [_md5sums_line("/usr/bin/tool", b"binary")])

    result = pkg_info.check_executable_checksum(root_fd, "tool", "/usr/bin/tool")

    assert result is pkg_info.ChecksumResult.UNAVAILABLE


# find_creator


def test_find_creator_returns_real_maintainer(root: Path, root_fd: int) -> None:
    """A package-specific maintainer is returned as-is."""
    _write_status(
        root, [_stanza("curl", _UBUNTU_DEVELOPERS), _stanza("tapmap", "Ola Lie <ola@tip.no>")]
    )

    assert pkg_info.find_creator(root_fd, "tapmap") == "Ola Lie <ola@tip.no>"


@pytest.mark.parametrize("maintainer", [_UBUNTU_DEVELOPERS, _UBUNTU_CORE_DEVELOPERS])
def test_find_creator_none_for_generic_ubuntu_teams(
    root: Path, root_fd: int, maintainer: str
) -> None:
    """Ubuntu's distro packaging teams are not the application's creator."""
    _write_status(root, [_stanza("curl", maintainer)])

    assert pkg_info.find_creator(root_fd, "curl") is None


def test_find_creator_does_not_depend_on_installation_state(root: Path, root_fd: int) -> None:
    """The maintainer is known while a package is only unpacked, for example during an upgrade."""
    _write_status(root, [_stanza("tool", "Tool Maintainer", status="install ok unpacked")])

    assert pkg_info.find_creator(root_fd, "tool") == "Tool Maintainer"


def test_find_creator_selects_the_qualified_architecture(root: Path, root_fd: int) -> None:
    """A 'pkg:arch' name selects the stanza for that architecture."""
    _write_status(
        root,
        [
            _stanza("libtool", "i386 Maintainer", architecture="i386"),
            _stanza("libtool", "amd64 Maintainer", architecture="amd64"),
        ],
    )

    assert pkg_info.find_creator(root_fd, "libtool:amd64") == "amd64 Maintainer"
    assert pkg_info.find_creator(root_fd, "libtool") == "i386 Maintainer"


def test_find_creator_matches_package_names_literally(root: Path, root_fd: int) -> None:
    """Package names containing regular expression characters are matched literally."""
    _write_status(root, [_stanza("gxx", "Wrong Maintainer"), _stanza("g++", "GCC Maintainer")])

    assert pkg_info.find_creator(root_fd, "g++") == "GCC Maintainer"


def test_find_creator_removes_control_characters_and_limits_length(
    root: Path, root_fd: int
) -> None:
    """A maintainer value is reduced to printable text of bounded length."""
    _write_status(root, [_stanza("tool", "Evil\x1b[31m Maintainer" + "x" * 300)])

    creator = pkg_info.find_creator(root_fd, "tool")

    assert creator is not None
    assert creator.startswith("Evil[31m Maintainer")
    assert len(creator) == pkg_info._MAX_TEXT_LENGTH


def test_find_creator_none_without_status_file(root_fd: int) -> None:
    """A filesystem without a dpkg status file has no maintainer information."""
    assert pkg_info.find_creator(root_fd, "curl") is None


# find_desktop_name


def _write_desktop_entry(root: Path, path: str, body: str) -> None:
    """Write a .desktop file beneath root."""
    _write(root, path, f"[Desktop Entry]\n{body}".encode())


def test_package_desktop_files_filters_the_file_list(root: Path, root_fd: int) -> None:
    """Only .desktop files under /usr/share/applications/ are kept from the file list."""
    _write_list(
        root,
        "editorapp",
        [
            "/usr/share/applications",
            "/usr/share/applications/editorapp.desktop",
            "/usr/share/applications/mimeinfo.cache",
            "/usr/bin/editorapp",
            "/usr/share/doc/editorapp/changelog.gz",
        ],
    )

    assert pkg_info._package_desktop_files(root_fd, "editorapp") == [
        "/usr/share/applications/editorapp.desktop"
    ]


def test_find_desktop_name_uses_the_one_visible_entry(root: Path, root_fd: int) -> None:
    """A package's single visible .desktop entry supplies the display name."""
    _write_list(root, "code", ["/usr/share/applications/code.desktop"])
    _write_desktop_entry(
        root, "/usr/share/applications/code.desktop", "Name=Visual Studio Code\nType=Application\n"
    )

    assert pkg_info.find_desktop_name(root_fd, "code") == "Visual Studio Code"


def test_find_desktop_name_ignores_nodisplay_entries(root: Path, root_fd: int) -> None:
    """A package owning both a visible entry and a NoDisplay helper entry still resolves."""
    _write_list(
        root,
        "code",
        [
            "/usr/share/applications/code-url-handler.desktop",
            "/usr/share/applications/code.desktop",
        ],
    )
    _write_desktop_entry(
        root,
        "/usr/share/applications/code-url-handler.desktop",
        "Name=Visual Studio Code - URL Handler\nNoDisplay=true\n",
    )
    _write_desktop_entry(root, "/usr/share/applications/code.desktop", "Name=Visual Studio Code\n")

    assert pkg_info.find_desktop_name(root_fd, "code") == "Visual Studio Code"


def test_find_desktop_name_none_when_ambiguous(root: Path, root_fd: int) -> None:
    """Multiple visible .desktop entries return None."""
    _write_list(
        root, "suite", ["/usr/share/applications/a.desktop", "/usr/share/applications/b.desktop"]
    )
    _write_desktop_entry(root, "/usr/share/applications/a.desktop", "Name=A\n")
    _write_desktop_entry(root, "/usr/share/applications/b.desktop", "Name=B\n")

    assert pkg_info.find_desktop_name(root_fd, "suite") is None


def test_find_desktop_name_none_when_package_has_no_desktop_file(root: Path, root_fd: int) -> None:
    """A package that owns no .desktop file (e.g. a CLI tool) returns None."""
    _write_list(root, "curl", ["/usr/bin/curl"])

    assert pkg_info.find_desktop_name(root_fd, "curl") is None


def test_find_desktop_name_follows_a_symlinked_entry_within_the_root(
    root: Path, root_fd: int
) -> None:
    """A .desktop file symlinked to an absolute path is read from the same root."""
    _write_list(root, "app", ["/usr/share/applications/app.desktop"])
    _write_desktop_entry(root, "/opt/app/app.desktop", "Name=Packaged App\n")
    (root / "usr" / "share" / "applications").mkdir(parents=True)
    (root / "usr" / "share" / "applications" / "app.desktop").symlink_to("/opt/app/app.desktop")

    assert pkg_info.find_desktop_name(root_fd, "app") == "Packaged App"


def test_find_desktop_name_skips_unsafe_or_oversized_entries(
    root: Path, root_fd: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A FIFO or an oversized .desktop file is skipped without blocking."""
    monkeypatch.setattr(pkg_info, "_MAX_DESKTOP_FILE_SIZE", 64)
    _write_list(
        root,
        "app",
        [
            "/usr/share/applications/fifo.desktop",
            "/usr/share/applications/large.desktop",
            "/usr/share/applications/app.desktop",
        ],
    )
    (root / "usr" / "share" / "applications").mkdir(parents=True)
    os.mkfifo(root / "usr" / "share" / "applications" / "fifo.desktop")
    _write_desktop_entry(root, "/usr/share/applications/large.desktop", "Name=Large\n" + "#" * 64)
    _write_desktop_entry(root, "/usr/share/applications/app.desktop", "Name=App\n")

    assert pkg_info.find_desktop_name(root_fd, "app") == "App"


def test_find_desktop_name_removes_control_characters(root: Path, root_fd: int) -> None:
    """A display name is reduced to printable text."""
    _write_list(root, "app", ["/usr/share/applications/app.desktop"])
    _write_desktop_entry(root, "/usr/share/applications/app.desktop", "Name=App\x07 Name\n")

    assert pkg_info.find_desktop_name(root_fd, "app") == "App Name"


def test_find_desktop_name_none_for_too_many_desktop_files(
    root: Path, root_fd: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A package with more .desktop files than the limit falls back to its package name."""
    monkeypatch.setattr(pkg_info, "_MAX_DESKTOP_FILES", 2)
    paths = [f"/usr/share/applications/{name}.desktop" for name in ("a", "b", "c")]
    _write_list(root, "suite", paths)
    _write_desktop_entry(root, paths[0], "Name=Suite\n")
    for path in paths[1:]:
        _write_desktop_entry(root, path, "Name=Hidden\nNoDisplay=true\n")

    assert pkg_info.find_desktop_name(root_fd, "suite") is None
    monkeypatch.setattr(pkg_info, "_MAX_DESKTOP_FILES", 3)
    assert pkg_info.find_desktop_name(root_fd, "suite") == "Suite"
