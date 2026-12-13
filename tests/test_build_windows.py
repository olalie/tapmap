"""Test Windows packaging of an existing build and its failure propagation.

No real signing, Inno Setup, or PyInstaller build is ever invoked; the
`run()` subprocess helper and the build steps are mocked throughout.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import build_windows
import pytest

# tools/build.py; sorted as first-party whenever the PyInstaller build/ directory exists.
import build  # isort: skip


@pytest.fixture(autouse=True)
def _existing_build(tmp_path: Path, monkeypatch) -> Path:
    """Point DIST_DIR at a temporary directory holding a built tapmap.exe."""
    monkeypatch.setattr(build_windows, "DIST_DIR", tmp_path)
    monkeypatch.setattr(build_windows, "require_tool", lambda _name: None)
    app = tmp_path / "tapmap" / "tapmap.exe"
    app.parent.mkdir()
    app.touch()
    return app


def _installer(dist_dir: Path) -> Path:
    """Return the installer path Inno Setup writes for the project version."""
    version = build_windows.project_metadata()["version"]
    return dist_dir / f"{build_windows.setup_name(version)}.exe"


def _step(cmd: list[str]) -> str:
    """Name the packaging step a mocked command belongs to."""
    if cmd[0] == "iscc":
        return "iscc"
    return f"{Path(cmd[4]).name} {Path(cmd[6]).name}"


def _fake_run(calls: list[list[str]], dist_dir: Path, failing_step: str | None = None):
    """Return a run() stand-in that records commands, emulates iscc, and fails on request."""

    def _run(cmd: list[str], **_kwargs) -> None:
        """Record the command; create the installer for iscc; raise for the failing step."""
        calls.append(cmd)
        step = _step(cmd)
        if step == failing_step:
            raise subprocess.CalledProcessError(1, cmd)
        if step == "iscc":
            _installer(dist_dir).touch()

    return _run


def test_package_build_packages_existing_build_without_cleaning_or_rebuilding(
    tmp_path: Path, monkeypatch, _existing_build: Path
) -> None:
    """Sign and package the existing build; never clean, test or rebuild."""
    calls: list[list[str]] = []
    monkeypatch.setattr(build_windows, "run", _fake_run(calls, tmp_path))

    def _fail(*_args, **_kwargs) -> None:
        """Fail the test if a build step runs."""
        raise AssertionError("must not clean, test or rebuild")

    for name in ("rm_tree", "run_tests", "update_version_info", "build_application"):
        monkeypatch.setattr(build_windows, name, _fail)

    build_windows.package_build()

    assert [_step(cmd) for cmd in calls] == ["signtool.ps1 tapmap.exe", "iscc"]
    # Inno Setup signs the uninstaller and installer with the same script.
    sign_tool = f"/Ssigntool=pwsh -ExecutionPolicy Bypass -File $q{build_windows.SIGN_SCRIPT}$q $f"
    assert sign_tool in calls[1]
    assert _existing_build.exists()


def test_package_build_raises_without_existing_build(monkeypatch, _existing_build: Path) -> None:
    """Raise before signing when no application build exists."""
    _existing_build.unlink()

    def _fail(*_args, **_kwargs) -> None:
        """Fail the test if a command runs."""
        raise AssertionError("must not sign or package without a build")

    monkeypatch.setattr(build_windows, "run", _fail)

    with pytest.raises(FileNotFoundError):
        build_windows.package_build()


@pytest.mark.parametrize("failing_step", ["signtool.ps1 tapmap.exe", "iscc"])
def test_package_build_stops_at_the_first_failing_step(
    tmp_path: Path, monkeypatch, failing_step: str
) -> None:
    """Propagate a signing or packaging failure and run nothing after it."""
    calls: list[list[str]] = []
    monkeypatch.setattr(build_windows, "run", _fake_run(calls, tmp_path, failing_step))

    with pytest.raises(subprocess.CalledProcessError):
        build_windows.package_build()

    assert _step(calls[-1]) == failing_step


def test_pipeline_with_package_builds_then_packages(monkeypatch) -> None:
    """Build from a clean state, then package the result."""
    order: list[str] = []
    for name in (
        "setup",
        "run_tests",
        "update_version_info",
        "build_application",
        "verify_application",
        "package_build",
    ):
        monkeypatch.setattr(build_windows, name, lambda name=name: order.append(name))

    build_windows.pipeline(package=True)

    assert order == [
        "setup",
        "run_tests",
        "update_version_info",
        "build_application",
        "verify_application",
        "package_build",
    ]


def test_main_package_only_packages_without_running_the_pipeline(monkeypatch) -> None:
    """Dispatch --package-only to packaging of the existing build on Windows."""
    calls: list[str] = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "argv", ["build.py", "--package-only"])
    monkeypatch.setattr(build_windows, "package_build", lambda: calls.append("package_build"))
    monkeypatch.setattr(build_windows, "pipeline", lambda **_kwargs: calls.append("pipeline"))

    build.main()

    assert calls == ["package_build"]


def test_main_package_only_is_rejected_outside_windows(monkeypatch) -> None:
    """Exit with a usage error for --package-only on other platforms."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "argv", ["build.py", "--package-only"])

    def _fail() -> None:
        """Fail the test if packaging runs."""
        raise AssertionError("must not package outside Windows")

    monkeypatch.setattr(build_windows, "package_build", _fail)

    with pytest.raises(SystemExit):
        build.main()
