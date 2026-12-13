# Build Guide

This guide describes how to run TapMap from source, set up a development environment, run tests, build the application, and create installation packages for Windows, Linux, and macOS. It also covers Docker builds and automated builds and releases through GitHub Actions.

You can run and modify TapMap directly from source without building or signing the application. Building creates a standalone application, while packaging creates an installer or distribution package.

Some packaging, signing, and release operations require access to TapMap's signing and distribution infrastructure.

## Development setup

Requirements:

- Python 3.13+

On Ubuntu/Debian, install the system dependencies required by PyGObject and the system tray:

```bash
sudo apt install pkg-config libcairo2-dev libgirepository-2.0-dev gcc python3-dev gir1.2-ayatanaappindicator3-0.1 gir1.2-notify-0.7
```

Windows and macOS need no additional system packages to run TapMap from source.

Create a virtual environment:

```bash
python -m venv .venv
```

Activate it on Linux or macOS:

```bash
source .venv/bin/activate
```

Activate it on Windows (PowerShell):

```powershell
.venv\Scripts\Activate.ps1
```

Install TapMap and its dependencies:

```bash
pip install -r requirements-tests.txt
pip install -e .
```

On Linux, also install the system tray dependencies:

```bash
pip install -r requirements-linux-desktop.txt
```

The requirements files build on each other:

| File | Contents |
|------|----------|
| `requirements.txt` | Runtime dependencies |
| `requirements-tests.txt` | Runtime dependencies and pytest |
| `requirements-build.txt` | Test dependencies and PyInstaller |
| `requirements-linux-desktop.txt` | PyGObject and pycairo for the Linux system tray |
| `requirements-docs.txt` | MkDocs and plugins for the documentation site |

To build TapMap, install `requirements-build.txt` instead of `requirements-tests.txt`.

## Run from source

Running from source requires no build:

```bash
python -m tapmap
```

TapMap starts a local web server on `http://127.0.0.1:8050/` and opens the browser. Changes in `src/` take effect when TapMap is restarted.

Command-line options:

```bash
python -m tapmap --help
python -m tapmap --no-browser
python -m tapmap --configure-mqtt
```

Default settings are defined in `src/tapmap/config.py`. To change settings without editing the source, see [Environment Variables](environment-variables.md).

## Tests and code quality

Run the test suite:

```bash
pytest
```

`pyproject.toml` adds `src` and `tools` to the import path. The suite includes tests for the Windows and macOS build scripts.

Ruff is configured in `pyproject.toml` but is not included in the requirements files. Install it in the virtual environment with `pip install ruff`, then run:

```bash
ruff check .
ruff format --check .
```

The GitHub workflows run the tests as part of every build but do not run Ruff.

### Documentation

The documentation site is built with MkDocs:

```bash
pip install -r requirements-docs.txt
mkdocs serve
```

`mkdocs build` writes the site to `site/`. `tools/build_docs.py` generates the home page and the Contributing, Architecture, Security Policy, and Privacy Policy pages from the corresponding files in the repository root, and the API reference from the docstrings in `src/`.

## Local builds

Run build commands from the repository root, in the virtual environment with `requirements-build.txt` installed. On Linux, also install `requirements-linux-desktop.txt`.

`tools/build.py` builds for the current operating system. There is no cross-platform build.

| Command | Behavior |
|---------|----------|
| `python tools/build.py` | Builds from scratch: deletes `build/`, `dist/`, and `package/`, runs the test suite, builds the application with PyInstaller (`tapmap.spec`), and verifies the output. Failing tests stop the build. |
| `python tools/build.py --package` | Runs the same build from scratch, then creates and verifies the platform package. |
| `python tools/build.py --package-only` | Windows only. Signs and packages the existing build in `dist/tapmap` without cleaning, running tests, or rebuilding. |

`--package` and `--package-only` cannot be combined.

| | Windows | Linux | macOS |
|---|---------|-------|-------|
| Build output | `dist/tapmap/tapmap.exe` | `dist/tapmap/tapmap` | `dist/TapMap.app` |
| Package output | `dist/TapMap-<version>-windows-x64-Setup.exe` | `dist/TapMap-<version>-linux-amd64.deb` | `dist/TapMap-<version>-macos-<arch>.dmg` |
| Tools required for every build, also without `--package` | Inno Setup (`iscc`) on `PATH` | System packages from [Development setup](#development-setup) | Xcode Command Line Tools, `create-dmg` |
| Additional tools for packages | PowerShell 7 (`pwsh`) on `PATH` | `dpkg-dev` | None |
| Application signing | When packaging | No | Every build |
| Package signing | Yes | No | Yes |
| Notarization | Not applicable | N/A | When packaging |

`<version>` is the `version` in `pyproject.toml`. `<arch>` is `arm64` or `x86_64`.

Windows and Linux builds are PyInstaller onedir distributions: the executable and its dependencies are in `dist/tapmap`.

### Windows

Build the application:

```powershell
python tools/build.py
```

The build generates `tools/windows/file_version_info.txt` from `pyproject.toml` for the executable's version information.

Build, sign, and package the installer:

```powershell
python tools/build.py --package
```

Sign and package an existing build:

```powershell
python tools/build.py
python tools/build.py --package-only
```

`--package-only` requires the complete `dist/tapmap` directory from a previous `python tools/build.py`, built from the same source revision and with the same `version` in `pyproject.toml`. It checks only that `dist/tapmap/tapmap.exe` exists. It does not regenerate the version information, and it names the installer from the current `pyproject.toml`. It signs `tapmap.exe` in place, creates the installer, and signs the uninstaller and the installer. It needs Python, PowerShell 7, and Inno Setup, but no project dependencies.

Without signing access, use `python tools/build.py`. See [Windows signing](#windows-signing).

### Linux

Packaging also requires `dpkg-dev`:

```bash
sudo apt install dpkg-dev
python tools/build.py --package
```

The Debian package:

- installs the application in `/usr/lib/tapmap` and links `/usr/bin/tapmap` to it
- includes a desktop entry, AppStream metadata, icons, a manual page, a changelog, and the license
- declares the shared libraries found by `dpkg-shlibdeps`, plus the AppIndicator and libnotify GObject introspection packages, as dependencies

`.deb` is the only Linux package format, and `amd64` is the only supported target. The package is always marked `amd64`, so build it on an amd64 system.

Release packages are built on Ubuntu 24.04 to keep compatibility with GLIBC 2.39 and older x86-64 CPUs. A package built on a newer distribution can require a newer GLIBC.

### macOS

Install the Xcode Command Line Tools and `create-dmg`:

```bash
xcode-select --install
brew install create-dmg
```

Build the application:

```bash
python tools/build.py
```

The build targets the architecture of the Python interpreter. To build for Intel on Apple Silicon, install the dependencies and run the build with an x86_64 interpreter under Rosetta 2, as the macOS Pipeline does:

```bash
arch -x86_64 python -m pip install -r requirements-build.txt
arch -x86_64 python tools/build.py
```

This requires a Python installation that includes x86_64, such as a universal2 build.

Build, sign, notarize, and package the DMG:

```bash
python tools/build.py --package
```

### macOS signing and notarization

| Step | When | Requires |
|------|------|----------|
| Sign `TapMap.app` with Developer ID | Every build, if a Developer ID Application identity is in the keychain | TapMap's Developer ID Application certificate |
| Sign `TapMap.app` ad hoc | Every build without a Developer ID Application identity | Nothing |
| Sign, notarize, and staple the DMG | `--package` only | Developer ID Application certificate and the `tapmap-notary` notary profile |
| Validate the stapled notarization ticket | `--package` only | Nothing |

PyInstaller signs `TapMap.app` during the build. The build verifies the signature with `codesign --verify --deep --strict`. Ad hoc signed builds are for local use only.

`--package` stops before cleaning or building if no Developer ID Application identity is found. Ordinary local builds do not need one.

Notarization uses a `notarytool` keychain profile named `tapmap-notary`. Create it with the Apple ID, team ID, and an app-specific password of TapMap's Apple developer account:

```bash
xcrun notarytool store-credentials tapmap-notary --apple-id <apple-id> --team-id <team-id> --password <app-specific-password>
```

## Windows signing

Windows packaging signs three files: `tapmap.exe` before the installer is created, and the uninstaller and the installer while Inno Setup compiles the installer. `tools/signtool.ps1` signs each file and verifies it immediately afterwards with `tools/verify_signature.ps1`. A signing or verification failure stops packaging. There is no fallback to the other provider. Missing PowerShell modules are installed from the PowerShell Gallery for the current user.

The signing provider is selected with `TAPMAP_SIGNING_PROVIDER`:

| | Microsoft Artifact Signing | SignPath |
|---|----------------------------|----------|
| `TAPMAP_SIGNING_PROVIDER` | `microsoft` (default) | `signpath` |
| Status | Default provider; see [Signature verification](#signature-verification) for the verification status | Alternative provider for production signing; production policy not yet configured |
| Prerequisites | Azure CLI (`az`), .NET SDK | None |
| Authentication | Azure CLI session (`az login`). Other Azure credential sources are ignored. | `SIGNPATH_API_TOKEN` |
| Other environment variables | `AZURE_SIGNING_ACCOUNT`, `AZURE_CERTIFICATE_PROFILE` | `SIGNPATH_SIGNING_POLICY` |
| Access | An Azure identity permitted to sign with the certificate profile in TapMap's Artifact Signing account | An API token permitted to submit signing requests to TapMap's SignPath project with the selected policy |
| PowerShell module | `ArtifactSigning` | `SignPath` |

Local signing with Microsoft Artifact Signing fails without the .NET SDK. .NET SDK 10 is the version verified locally; earlier versions have not been tested. Install it and list the installed SDKs:

```powershell
winget install Microsoft.DotNet.SDK.10
dotnet --list-sdks
```

Sign with Microsoft Artifact Signing:

```powershell
az login
$env:TAPMAP_SIGNING_PROVIDER = "microsoft"
$env:AZURE_SIGNING_ACCOUNT = "<signing-account>"
$env:AZURE_CERTIFICATE_PROFILE = "<certificate-profile>"
python tools/build.py --package
```

Sign with SignPath:

```powershell
$env:TAPMAP_SIGNING_PROVIDER = "signpath"
$env:SIGNPATH_API_TOKEN = "<api-token>"
$env:SIGNPATH_SIGNING_POLICY = "<signing-policy>"
python tools/build.py --package
```

Replace the placeholders with the values for TapMap's signing configuration:

| Placeholder | Value |
|-------------|-------|
| `<signing-account>` | Name of the Artifact Signing account |
| `<certificate-profile>` | Name of the certificate profile in that account |
| `<api-token>` | SignPath API token |
| `<signing-policy>` | Slug of the SignPath signing policy |

SignPath's `test-signing` policy is retired and is rejected before any signing request, locally and in GitHub Actions.

### Signature verification

`tools/verify_signature.ps1` applies the same policy to every signed file, regardless of provider. It uses the result of Windows' `Get-AuthenticodeSignature` and fails unless all of the following hold:

| Requirement | Evidence |
|-------------|----------|
| Valid signature | Status `Valid`: Windows accepts the integrity and trust of the Authenticode signature under its own policy |
| Embedded signature | Authenticode signature in the file, not a catalog signature |
| Signer | TIP TEKNOLOGI I PRAKSIS AS |
| Timestamp | Windows reports a timestamp certificate for the verified signature |

Signing configuration and verification are separate. For Microsoft Artifact Signing, `tools/signtool.ps1` configures a SHA-256 file digest and an RFC 3161 timestamp with a SHA-256 digest. Verification deliberately does not enforce digest algorithms or timestamp format. A SignPath production policy, including its digest and timestamp settings, manual approval, and origin verification, must be reviewed separately.

A complete local package run with Microsoft Artifact Signing has been verified. `tapmap.exe`, the installer, and the uninstaller (`unins000.exe`) had valid Authenticode signatures with the expected publisher and timestamps. The installer installed TapMap, TapMap started, and TapMap's own signature verification worked. Signing in GitHub Actions has not been tested.

### Signing in GitHub Actions

GitHub packages follow additional rules:

- Windows pull request builds are unsigned and run without Windows signing credentials.
- Only the Windows Pipeline with `package` enabled signs, either started manually or called by the Release workflow. Without `package`, the Windows Pipeline only builds and does not use the `windows-signing` environment.
- The build job builds and tests without signing access and passes the unsigned application to the package job.
- The package job runs on a separate runner in the `windows-signing` environment. It installs no project dependencies and runs `python tools/build.py --package-only`.
- The `WINDOWS_SIGNING_PROVIDER` variable selects the provider (default `microsoft`). Microsoft Artifact Signing signs in through OpenID Connect with the `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, and `AZURE_SUBSCRIPTION_ID` variables, and uses the `AZURE_SIGNING_ACCOUNT` and `AZURE_CERTIFICATE_PROFILE` variables. SignPath uses the `SIGNPATH_SIGNING_POLICY` variable and the `SIGNPATH_API_TOKEN` secret.
- A separate job without signing access verifies the installer, installs it, and verifies the installed `tapmap.exe` and uninstaller.
- The package job runs on `windows-latest` and does not install the .NET SDK. The `windows-latest` software inventory in [actions/runner-images](https://github.com/actions/runner-images) lists .NET SDK 10.

## GitHub workflows

| Workflow | Trigger | Result | Access |
|----------|---------|--------|--------|
| Build | Pull requests to `main`, manual | Docker tests and Linux, Windows, and macOS builds with tests. No packages. | Runs on pull requests |
| Linux Pipeline | Manual, called by Build and Release | Build. With `package`: `.deb` artifact. | Write access to start manually |
| macOS Pipeline | Manual, called by Build and Release | Build for the selected architecture. With `package`: notarized DMG artifact. | Write access to start manually; Apple secrets |
| Windows Pipeline | Manual, called by Release | Build. With `package`: signed and verified installer artifact. | Write access to start manually; with `package`, also the `windows-signing` environment |
| Validate Docker | Manual, called by Build and Release | Builds linux/amd64 and linux/arm64 images and runs a version check in each. | Write access to start manually |
| Release | Push of a `v*` tag, manual | All packages, then publishes the GitHub release and the Docker image. | TapMap release access |
| Docs | Manual | Builds and publishes the documentation site. | TapMap release access |
| WinGet | Manual; dry run by default | Prints the WinGet manifests for a release, or submits them when `dry-run` is disabled. | TapMap release access |

The Build workflow does not run for changes limited to documentation files, `mkdocs.yml`, and `.github/workflows/docs.yml`.

macOS CI runs use TapMap's Apple credentials: the macOS Pipeline imports the Developer ID certificate and creates the `tapmap-notary` profile from repository secrets in every run, including pull request builds. Only runs with `package` notarize.

Package artifacts are kept for 7 days.

### Windows package tests and releases

Both paths use the same Windows Pipeline signing and verification.

| | Windows Pipeline with `package` | Release |
|---|---------------------------------|---------|
| Platforms | Windows | Windows, Linux, macOS (Apple Silicon and Intel), Docker |
| Output | Installer as a workflow artifact | GitHub release with all packages, `SHA256SUMS.txt`, and generated release notes; Docker image on Docker Hub |
| Publishes | Nothing | GitHub release and Docker image (`latest` and the version tag) |
| Use | Testing the signed installer, for example before merging packaging changes | Publishing a version |

The documented route for a release is pushing a `v*` tag. The Release workflow also has a manual trigger. A manual run executes the same jobs and, if all platform jobs succeed, publishes outside GitHub Actions: it pushes the Docker image, including `latest`, to Docker Hub and creates a public GitHub release. To test a Windows package without publishing, run the Windows Pipeline with `package` enabled.

The Release workflow publishes only after all platform jobs, including the Windows verification job, have succeeded. It requires the `windows-signing` environment, the Apple secrets, and the `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` secrets.

### After a release

Maintainers complete these steps manually:

1. Finalize the release notes on the GitHub release page.
2. Run the Docs workflow to publish the documentation.
3. Run the WinGet workflow for the release tag. It runs as a dry run by default and prints the manifests for review.
4. Run the WinGet workflow again with `dry-run` disabled to submit the new version to WinGet.

The WinGet manifests include the release notes, so run the WinGet workflow only after the release notes are final.

## Docker

The Docker image installs TapMap from source with pip on `python:3.13-slim`. It does not use PyInstaller and does not run the tests.

Build the image and run the version check used by the Validate Docker workflow:

```bash
docker build -t tapmap .
docker run --rm tapmap -v
```

To run the locally built image, use `tapmap` instead of `olalie/tapmap:latest` in the `docker run` examples in [Docker](docker.md).

Build and start TapMap with the Compose configuration in the repository:

```bash
docker compose -f compose-linux.yml up --build
```

The Compose configuration stores data in `docker-data` in the repository directory.

Running TapMap in Docker requires a Linux host. For running, configuration, process visibility, and updates, see [Docker](docker.md).
