"""Build the Windows release package for TapMap.

Pipeline
--------
1. Clean previous build artifacts.
2. Verify required build tools.
3. Run automated tests.
4. Build the application with PyInstaller.
5. Verify the application build.
6. (Optional) Sign the application and package it as an Inno Setup installer.
7. (Optional) Verify the packaged release.

Implementation
--------------
- Entry point: python tools/build.py [--package]
- Package an existing build: python tools/build.py --package-only
  (steps 5-7 only; dist is neither cleaned nor rebuilt).
- Application is built as a PyInstaller onedir distribution.
- The installer is created with Inno Setup (TapMap.iss).
- tools/signtool.ps1 signs tapmap.exe, the uninstaller and the installer
  with the provider selected by TAPMAP_SIGNING_PROVIDER, and verifies
  each signed file.
- Packaging requires PowerShell 7 (pwsh) and Inno Setup (iscc).
"""

from datetime import date
from pathlib import Path

from build_common import (
    BUILD_DIR,
    DIST_DIR,
    PACKAGE_DIR,
    PROJECT_ROOT,
    build_application,
    project_metadata,
    require_tool,
    rm_tree,
    run,
    run_tests,
)

WINDOWS_DIR = PROJECT_ROOT / "tools" / "windows"
VERSION_TEMPLATE = WINDOWS_DIR / "file_version_info.template"
VERSION_FILE = WINDOWS_DIR / "file_version_info.txt"
SIGN_SCRIPT = PROJECT_ROOT / "tools" / "signtool.ps1"

# The signing script requires PowerShell 7.
POWERSHELL = "pwsh"


def clean() -> None:
    """Remove previous build artifacts."""
    rm_tree(BUILD_DIR)
    rm_tree(DIST_DIR)
    rm_tree(PACKAGE_DIR)
    print("[OK] Clean build directories")


def setup() -> None:
    """Prepare the build environment."""
    clean()
    require_tool("iscc")


def update_version_info() -> None:
    """Generate the PyInstaller VERSIONINFO file from the project metadata template."""
    project = project_metadata()
    version = project["version"]

    parts = version.split(".")
    parts.extend(["0"] * (4 - len(parts)))
    version_tuple = ", ".join(parts[:4])

    current_year = date.today().year
    copyright_years = "2026" if current_year == 2026 else f"2026-{current_year}"

    legal_copyright = f"© {copyright_years} TIP Teknologi i Praksis AS"

    template = VERSION_TEMPLATE.read_text(encoding="utf-8")

    content = template.format(
        FILE_VERSION_TUPLE=version_tuple,
        PRODUCT_VERSION_TUPLE=version_tuple,
        FILE_VERSION=version,
        PRODUCT_VERSION=version,
        LEGAL_COPYRIGHT=legal_copyright,
    )

    VERSION_FILE.write_text(content, encoding="utf-8")

    print(f"[OK] Generated {VERSION_FILE.name}")


def expected_output_file() -> Path:
    """Return the expected PyInstaller output."""
    return DIST_DIR / "tapmap" / "tapmap.exe"


def verify_application() -> None:
    """Verify the application build."""
    app = expected_output_file()

    if not app.exists():
        raise FileNotFoundError(f"Expected output not found: {app}")

    print(f"[OK] Verify build ({app.name})")


def sign_application() -> None:
    """Sign and verify the application executable."""
    require_tool(POWERSHELL)

    exe = expected_output_file()

    run(
        [POWERSHELL, "-ExecutionPolicy", "Bypass", "-File", str(SIGN_SCRIPT), "-File", str(exe)],
        capture_output=True,
    )

    print(f"[OK] Signed application ({exe.name})")


def setup_name(version: str) -> str:
    """Return the Windows installer filename."""
    return f"TapMap-{version}-windows-x64-Setup"


def package_release() -> None:
    """Create the release package."""
    project = project_metadata()
    version = project["version"]
    output = setup_name(version)
    exe = expected_output_file()
    icon = PROJECT_ROOT / "src" / "tapmap" / "assets" / "tapmap.ico"

    require_tool(POWERSHELL)
    require_tool("iscc")

    run(
        [
            "iscc",
            f"/Ssigntool={POWERSHELL} -ExecutionPolicy Bypass -File $q{SIGN_SCRIPT}$q $f",
            f"/DMyAppVersion={version}",
            f"/DMyAppExePath={exe}",
            f"/DMySetupIcon={icon}",
            f"/DMyOutputDir={DIST_DIR}",
            f"/DMyOutputBaseFilename={output}",
            str(PROJECT_ROOT / "tools" / "windows" / "TapMap.iss"),
        ],
        capture_output=True,
    )

    print(f"[OK] Package release ({output}.exe)")


def verify_package() -> None:
    """Verify the release package."""
    project = project_metadata()
    package = DIST_DIR / f"{setup_name(project['version'])}.exe"

    if not package.exists():
        raise FileNotFoundError(f"Expected package not found: {package}")

    print(f"[OK] Verified package ({package.name})")


def package_build() -> None:
    """Sign, package and verify the existing application build in DIST_DIR.

    Raises:
        FileNotFoundError: If the application build or package is missing.
        subprocess.CalledProcessError: If signing, packaging or verification fails.
    """
    verify_application()
    sign_application()
    package_release()
    verify_package()


def pipeline(package: bool = False) -> None:
    """Build the Windows application and installer."""
    setup()
    run_tests()
    update_version_info()
    build_application()
    verify_application()
    if package:
        package_build()
