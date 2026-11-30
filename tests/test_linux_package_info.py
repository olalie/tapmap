"""Test dpkg package ownership, metadata and recorded checksum lookups."""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from tapmap.model.appinfo import linux_package_info as pkg_info

# --- find_owning_package ---


class _CompletedProcess:
    """Minimal stand-in for subprocess.CompletedProcess."""

    def __init__(self, returncode: int, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _dispatching_run(responses: dict[str, _CompletedProcess]):
    """Return a fake subprocess.run dispatching on 'argv[0] argv[1]' (e.g. 'dpkg -S')."""

    def run(args: list[str], **kwargs: Any) -> _CompletedProcess:
        return responses[" ".join(args[:2])]

    return run


def test_find_owning_package_parses_real_dpkg_s_output(monkeypatch) -> None:
    """A real 'dpkg -S' single-owner line resolves to the package name."""
    monkeypatch.setattr(
        pkg_info.subprocess,
        "run",
        _dispatching_run({"dpkg -S": _CompletedProcess(0, stdout="curl: /usr/bin/curl\n")}),
    )

    assert pkg_info.find_owning_package("/usr/bin/curl") == "curl"


def test_find_owning_package_none_when_unowned(monkeypatch) -> None:
    """A path dpkg doesn't recognize returns None."""
    monkeypatch.setattr(
        pkg_info.subprocess,
        "run",
        _dispatching_run(
            {
                "dpkg -S": _CompletedProcess(
                    1, stderr="dpkg-query: no path found matching pattern\n"
                )
            }
        ),
    )

    assert pkg_info.find_owning_package("/opt/local/bin/tool") is None


def test_find_owning_package_none_when_dpkg_missing(monkeypatch) -> None:
    """A missing dpkg binary returns None, not raising."""

    def raise_oserror(args: list[str], **kwargs: Any) -> _CompletedProcess:
        raise OSError("dpkg not found")

    monkeypatch.setattr(pkg_info.subprocess, "run", raise_oserror)

    assert pkg_info.find_owning_package("/usr/bin/curl") is None


# check_executable_checksum

_posix_only = pytest.mark.skipif(
    sys.platform == "win32", reason="dpkg checksum lookup uses POSIX file flags"
)


def _write_md5sums(info_dir: Path, package: str, lines: list[str]) -> None:
    """Write a dpkg md5sums control file for package into info_dir."""
    (info_dir / f"{package}.md5sums").write_text("".join(f"{line}\n" for line in lines))


def _md5sums_line(path: Path, content: bytes) -> str:
    """Return the md5sums line dpkg records for a file at path with the given content."""
    return f"{hashlib.md5(content).hexdigest()}  {str(path).lstrip('/')}"


@pytest.fixture
def info_dir(tmp_path: Path, monkeypatch) -> Path:
    """Point the dpkg info directory at an empty temporary directory."""
    directory = tmp_path / "info"
    directory.mkdir()
    monkeypatch.setattr(pkg_info, "_DPKG_INFO_DIR", str(directory))
    return directory


@_posix_only
def test_check_executable_checksum_match(info_dir: Path, tmp_path: Path) -> None:
    """An executable whose contents equal the recorded checksum matches."""
    exe = tmp_path / "curl"
    exe.write_bytes(b"curl binary")
    _write_md5sums(info_dir, "curl", [_md5sums_line(exe, b"curl binary")])

    assert pkg_info.check_executable_checksum("curl", str(exe)) is pkg_info.ChecksumResult.MATCH


@_posix_only
def test_check_executable_checksum_mismatch(info_dir: Path, tmp_path: Path) -> None:
    """An executable whose contents differ from the recorded checksum is a mismatch."""
    exe = tmp_path / "curl"
    exe.write_bytes(b"modified binary")
    _write_md5sums(info_dir, "curl", [_md5sums_line(exe, b"curl binary")])

    assert pkg_info.check_executable_checksum("curl", str(exe)) is pkg_info.ChecksumResult.MISMATCH


@_posix_only
def test_check_executable_checksum_ignores_other_files_of_the_package(
    info_dir: Path, tmp_path: Path
) -> None:
    """Only the executable's own entry decides the result."""
    exe = tmp_path / "curl"
    exe.write_bytes(b"curl binary")
    other = tmp_path / "curlrc"
    _write_md5sums(
        info_dir,
        "curl",
        [_md5sums_line(other, b"other content"), _md5sums_line(exe, b"curl binary")],
    )

    assert pkg_info.check_executable_checksum("curl", str(exe)) is pkg_info.ChecksumResult.MATCH


@_posix_only
def test_check_executable_checksum_uses_multiarch_control_file_name(
    info_dir: Path, tmp_path: Path
) -> None:
    """A multi-arch package name from dpkg -S ('pkg:arch') selects 'pkg:arch.md5sums'."""
    exe = tmp_path / "libtool.so"
    exe.write_bytes(b"library")
    _write_md5sums(info_dir, "libtool:amd64", [_md5sums_line(exe, b"library")])

    result = pkg_info.check_executable_checksum("libtool:amd64", str(exe))

    assert result is pkg_info.ChecksumResult.MATCH


@_posix_only
def test_check_executable_checksum_accepts_dot_slash_recorded_paths(
    info_dir: Path, tmp_path: Path
) -> None:
    """A recorded path written as './usr/...' (as some third-party packages do) still matches."""
    exe = tmp_path / "gh"
    exe.write_bytes(b"gh binary")
    checksum = hashlib.md5(b"gh binary").hexdigest()
    _write_md5sums(info_dir, "gh", [f"{checksum}  ./{str(exe).lstrip('/')}"])

    assert pkg_info.check_executable_checksum("gh", str(exe)) is pkg_info.ChecksumResult.MATCH


@_posix_only
def test_check_executable_checksum_handles_paths_with_spaces(
    info_dir: Path, tmp_path: Path
) -> None:
    """A recorded path containing spaces is matched exactly."""
    exe = tmp_path / "My App" / "my app"
    exe.parent.mkdir()
    exe.write_bytes(b"app binary")
    _write_md5sums(info_dir, "my-app", [_md5sums_line(exe, b"app binary")])

    assert pkg_info.check_executable_checksum("my-app", str(exe)) is pkg_info.ChecksumResult.MATCH


@_posix_only
def test_check_executable_checksum_reads_files_larger_than_one_chunk(
    info_dir: Path, tmp_path: Path, monkeypatch
) -> None:
    """A file spanning several read chunks is hashed completely."""
    monkeypatch.setattr(pkg_info, "_READ_CHUNK_SIZE", 4)
    content = b"0123456789abcdef-tail"
    exe = tmp_path / "tool"
    exe.write_bytes(content)
    _write_md5sums(info_dir, "tool", [_md5sums_line(exe, content)])

    assert pkg_info.check_executable_checksum("tool", str(exe)) is pkg_info.ChecksumResult.MATCH


@_posix_only
def test_check_executable_checksum_unavailable_without_md5sums_file(
    info_dir: Path, tmp_path: Path
) -> None:
    """A package without a md5sums control file gives no evidence either way."""
    exe = tmp_path / "tool"
    exe.write_bytes(b"binary")

    result = pkg_info.check_executable_checksum("tool", str(exe))

    assert result is pkg_info.ChecksumResult.UNAVAILABLE


@_posix_only
def test_check_executable_checksum_unavailable_without_entry_for_executable(
    info_dir: Path, tmp_path: Path
) -> None:
    """A md5sums file without an entry for the executable gives no evidence either way."""
    exe = tmp_path / "tool"
    exe.write_bytes(b"binary")
    _write_md5sums(info_dir, "tool", [_md5sums_line(tmp_path / "other", b"other")])

    result = pkg_info.check_executable_checksum("tool", str(exe))

    assert result is pkg_info.ChecksumResult.UNAVAILABLE


@_posix_only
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
    info_dir: Path, tmp_path: Path, recorded_checksum: str
) -> None:
    """A malformed reference checksum is missing evidence, never a mismatch."""
    exe = tmp_path / "tool"
    exe.write_bytes(b"binary")
    _write_md5sums(info_dir, "tool", [f"{recorded_checksum}  {str(exe).lstrip('/')}"])

    result = pkg_info.check_executable_checksum("tool", str(exe))

    assert result is pkg_info.ChecksumResult.UNAVAILABLE


@_posix_only
def test_check_executable_checksum_unavailable_when_executable_is_missing(
    info_dir: Path, tmp_path: Path
) -> None:
    """A recorded executable that no longer exists gives no evidence either way."""
    exe = tmp_path / "tool"
    _write_md5sums(info_dir, "tool", [_md5sums_line(exe, b"binary")])

    result = pkg_info.check_executable_checksum("tool", str(exe))

    assert result is pkg_info.ChecksumResult.UNAVAILABLE


@_posix_only
@pytest.mark.skipif(
    sys.platform != "win32" and os.geteuid() == 0, reason="root bypasses file permissions"
)
def test_check_executable_checksum_unavailable_when_executable_is_unreadable(
    info_dir: Path, tmp_path: Path
) -> None:
    """An executable the current user cannot read gives no evidence either way."""
    exe = tmp_path / "tool"
    exe.write_bytes(b"binary")
    exe.chmod(0o000)
    _write_md5sums(info_dir, "tool", [_md5sums_line(exe, b"binary")])

    try:
        result = pkg_info.check_executable_checksum("tool", str(exe))
    finally:
        exe.chmod(0o600)

    assert result is pkg_info.ChecksumResult.UNAVAILABLE


@_posix_only
def test_check_executable_checksum_unavailable_for_fifo_without_blocking(
    info_dir: Path, tmp_path: Path
) -> None:
    """A FIFO at the executable path is not read and does not block."""
    exe = tmp_path / "tool"
    os.mkfifo(exe)
    _write_md5sums(info_dir, "tool", [_md5sums_line(exe, b"binary")])

    result = pkg_info.check_executable_checksum("tool", str(exe))

    assert result is pkg_info.ChecksumResult.UNAVAILABLE


# --- find_creator ---


def test_find_creator_returns_real_maintainer(monkeypatch) -> None:
    """A package-specific maintainer is returned as-is."""
    monkeypatch.setattr(
        pkg_info.subprocess,
        "run",
        _dispatching_run(
            {"dpkg-query -W": _CompletedProcess(0, stdout="Ola Lie <ola@tip.no>")}
        ),
    )

    assert pkg_info.find_creator("tapmap") == "Ola Lie <ola@tip.no>"


def test_find_creator_none_for_generic_ubuntu_developers(monkeypatch) -> None:
    """'Ubuntu Developers' is a distro packaging team, not the application's creator."""
    monkeypatch.setattr(
        pkg_info.subprocess,
        "run",
        _dispatching_run(
            {
                "dpkg-query -W": _CompletedProcess(
                    0, stdout="Ubuntu Developers <ubuntu-devel-discuss@lists.ubuntu.com>"
                )
            }
        ),
    )

    assert pkg_info.find_creator("curl") is None


def test_find_creator_none_for_generic_ubuntu_core_developers(monkeypatch) -> None:
    """'Ubuntu Core Developers' is also a distro packaging team, not a creator."""
    monkeypatch.setattr(
        pkg_info.subprocess,
        "run",
        _dispatching_run(
            {
                "dpkg-query -W": _CompletedProcess(
                    0, stdout="Ubuntu Core Developers <ubuntu-devel-discuss@lists.ubuntu.com>"
                )
            }
        ),
    )

    assert pkg_info.find_creator("python3.12-minimal") is None


def test_find_creator_none_when_dpkg_query_fails(monkeypatch) -> None:
    """A failed dpkg-query lookup returns None."""
    monkeypatch.setattr(
        pkg_info.subprocess, "run", _dispatching_run({"dpkg-query -W": _CompletedProcess(1)})
    )

    assert pkg_info.find_creator("curl") is None


# --- _package_desktop_files ---


def test_package_desktop_files_filters_dpkg_l_output(monkeypatch) -> None:
    """Only .desktop files under /usr/share/applications/ are kept from dpkg -L's file list."""
    dpkg_l_output = (
        "/usr/share/applications\n"
        "/usr/share/applications/editorapp.desktop\n"
        "/usr/share/applications/mimeinfo.cache\n"
        "/usr/bin/editorapp\n"
        "/usr/share/doc/editorapp/changelog.gz\n"
        "/usr/share/man/man1/editorapp.1.gz\n"
    )
    seen_args: list[list[str]] = []

    def record_and_respond(args: list[str], **kwargs: Any) -> _CompletedProcess:
        seen_args.append(args)
        return _CompletedProcess(0, stdout=dpkg_l_output)

    monkeypatch.setattr(pkg_info.subprocess, "run", record_and_respond)

    assert pkg_info._package_desktop_files("editorapp") == [
        "/usr/share/applications/editorapp.desktop"
    ]
    assert seen_args == [["dpkg", "-L", "editorapp"]]


# --- find_desktop_name ---


def test_find_desktop_name_uses_the_one_visible_entry(monkeypatch, tmp_path: Path) -> None:
    """A package's single visible .desktop entry supplies the display name."""
    desktop = tmp_path / "code.desktop"
    desktop.write_text("[Desktop Entry]\nName=Visual Studio Code\nType=Application\n")

    monkeypatch.setattr(
        pkg_info,
        "_package_desktop_files",
        lambda package: [str(desktop)],
    )

    assert pkg_info.find_desktop_name("code") == "Visual Studio Code"


def test_find_desktop_name_ignores_nodisplay_entries(monkeypatch, tmp_path: Path) -> None:
    """A package owning both a visible entry and a NoDisplay helper entry still resolves."""
    visible = tmp_path / "code.desktop"
    visible.write_text("[Desktop Entry]\nName=Visual Studio Code\nType=Application\n")
    hidden = tmp_path / "code-url-handler.desktop"
    hidden.write_text(
        "[Desktop Entry]\nName=Visual Studio Code - URL Handler\nNoDisplay=true\n"
    )

    monkeypatch.setattr(
        pkg_info,
        "_package_desktop_files",
        lambda package: [str(hidden), str(visible)],
    )

    assert pkg_info.find_desktop_name("code") == "Visual Studio Code"


def test_find_desktop_name_none_when_ambiguous(monkeypatch, tmp_path: Path) -> None:
    """Multiple visible .desktop entries return None."""
    first = tmp_path / "a.desktop"
    first.write_text("[Desktop Entry]\nName=A\n")
    second = tmp_path / "b.desktop"
    second.write_text("[Desktop Entry]\nName=B\n")

    monkeypatch.setattr(
        pkg_info,
        "_package_desktop_files",
        lambda package: [str(first), str(second)],
    )

    assert pkg_info.find_desktop_name("ambiguous-pkg") is None


def test_find_desktop_name_none_when_package_has_no_desktop_file(monkeypatch) -> None:
    """A package that owns no .desktop file (e.g. a CLI tool) returns None."""
    monkeypatch.setattr(pkg_info, "_package_desktop_files", lambda package: [])

    assert pkg_info.find_desktop_name("curl") is None
