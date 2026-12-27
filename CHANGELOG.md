# Unreleased

## 1.16.2 - 2026-12-27

### Features
- TapMap now warns when the City or ASN database in use is more than 30 days old. A yellow warning icon appears in the status line and opens GeoIP Database Management, which shows the same warning. The age is read from the local databases, without contacting the provider.

### Improvements
- Open ports now shows the bind scope **ALL** for sockets bound to all local addresses (`0.0.0.0` or `::`). **PUBLIC** is now used only for specific public IP addresses.
- Adjusted the column widths in Open ports. Hovering over a column heading in a table window now shows its full text.
- **Technical details (T)** has moved from the NETWORK section to the main menu, directly above **Exit (X)**.
- Added **Fit connections (Z)** to the main menu, directly above **Technical details (T)**. It works like the Z shortcut and the map toolbar button: use it again to return to the default map view.

### Fixes
- Fixed the map returning to the fitted view when connections were updated after **Reset**. Fit connections now also works the first time it is used after **Reset**.
- Fixed an issue where clicking inside a window could replace its title with a loading spinner.
- Failures to open the browser are now written to the TapMap log. Previously, they were ignored without any message.

### Maintenance
- Applied Ruff formatting across the codebase.

### Documentation
- Documented the GeoIP database age warning.
- Clarified in Help and the documentation which views **Technical details** affects, and when an open window must be reopened to show the change.
- Explained the bind scopes in Help, and that bind scope does not determine whether a service can be reached from another device or the internet.
- Updated community acknowledgements.

## 1.16.1 - 2026-12-13

### Packaging
- Replace Windows test signing with production code signing using Microsoft Artifact Signing.
- Verify the digital signatures of the application, installer and uninstaller.

### CI
- Separate Windows building, signing and verification into independent jobs.
- Authenticate with Microsoft Artifact Signing through OpenID Connect without permanent credentials.

### Fixes
- Prevent subprocess output decoding errors during builds and packaging.

### Documentation
- Add a cross-platform Build Guide covering development, building, packaging, signing and release workflows.
- Update Windows SmartScreen and installation instructions.
- Update community acknowledgements.

## 1.16.0 - 2026-12-09

### Features
- When no valid GeoIP database pair is found at startup, TapMap now installs DB-IP Lite automatically. GeoIP Database Management shows the progress and offers **Retry installation** if the installation fails.
- GeoIP Database Management can now switch between DB-IP Lite and MaxMind GeoLite2 without restarting TapMap or manually removing database files. Stored MaxMind credentials are kept.
- The status line now shows the GeoIP provider in use, with a link to the provider.

### Improvements
- MaxMind credentials can now be changed without removing previously stored credentials.
- GeoIP database installations, updates and switches now run in the background.
- If new GeoIP databases cannot be opened, TapMap continues to use the previous databases.
- GeoIP database downloads use less memory.
- The CACHE counters in the status line now show the current cache contents and follow cache retention and Clear cache. The status line sends less data to the browser.
- Map details and Export cache now show every protocol observed for a remote IP address and port.

### Fixes
- Services no longer stay in Unmapped after they appear on the map.
- TapMap now uses only a complete City and ASN database pair from one provider.
- Fixed MaxMind GeoLite2 updates that downloaded the databases again although they were already up to date.
- Fixed an error when the public IP lookup service stopped responding or closed the connection during a request.
- Fixed GeoIP Database Management opening again on every page load after databases had been installed.
- Recheck databases no longer reports an error when the data folder contains no databases.

### Documentation
- Documented automatic DB-IP Lite installation, provider switching and MaxMind credentials, and corrected the descriptions of cache retention, the Unmapped window and the CACHE counters.

## 1.15.0 - 2026-12-03

### Features
- In Docker, TapMap now writes log messages to the container log (stderr), in addition to `tapmap.log`.
- In Docker, TapMap now writes notifications for new Significant Connections to the container log (stdout), prefixed with `TAPMAP NOTIFICATION:` and controlled by **Notifications (N)**.
- On Linux, TapMap now identifies Snap applications using information from snapd, natively and in Docker with the process information options. Verification requires a matching Snap Store revision assertion issued to a verified publisher. Applications whose names change as a result, such as App Center, may be reported once as a new application.

### Improvements
- The default Docker configuration no longer uses the host PID namespace (`--pid host`). Process names for host processes remain available as an explicit option.
- Linux application verification now compares the executable with its recorded package checksum, independently of configured APT repositories.
- Linux application information is read directly from the package database instead of running `dpkg` commands, which makes it faster.
- In map Technical Details, hovering over an executable path now shows the full path in Docker and for executables in other filesystems.

### Fixes
- Reduced Docker image size by excluding release installers from the build context.
- Fixed incorrect Linux verification failures caused by package integrity check timeouts.
- Fixed incorrect Linux application identification and verification when observed processes use a different filesystem from TapMap.
- Fixed Significant Connections from a previous session receiving verification results from the current session. Verification that had not completed when TapMap stopped is now shown as Unknown.
- Fixed application information for sandboxed processes of Linux applications such as Visual Studio Code, natively and in Docker with the process information options.
- Fixed Linux application information for processes whose running executable differs from the file at its path, for example after a package upgrade. Such applications are now shown as Unknown until restarted.
- Fixed incorrect display of application information and process names in map details and hover text, and of executable paths in map details, when they contain special characters.

### Packaging
- The Windows installer now explicitly includes its display name for WinGet manifest generation. The name shown in Apps & features is unchanged.

### CI
- Added a manually triggered WinGet submission workflow, with dry-run as the default.

### Documentation
- Added instructions for persistent environment variables on Windows and Linux, covering both manual launch and automatic startup.
- Documented Docker Compose with the published image, logs, notifications, time zone (`TZ`), network visibility, and the security implications of the process information options.
- Corrected the Docker MQTT configuration command.
- Qualified the Docker results in Backend Testing.
- Listed supported architectures, including ARM64 for the Docker image.
- Described what Linux application verification shows and what it does not show.
- Described application information in Docker.
- Added WinGet installation instructions for Windows.
- Documented the security implications of `TAPMAP_HOST=0.0.0.0`.

## 1.14.7 - 2026-11-24

### Fixes
- Update certifi and Pillow to address known vulnerabilities
- Apply available Debian security updates during Docker image builds
- Remove pip from the final Docker image to reduce the attack surface

### Documentation
- Add private vulnerability reporting through GitHub Security Advisories
- Update community acknowledgements

## 1.14.6 - 2026-11-22

### Fixes
- Restore compatibility with Ubuntu 24.04 by building Linux packages on Ubuntu 24.04
- Prevent bundled libraries from interfering with external processes on Linux
- Fix broken MaxMind account registration and license key links in GeoIP Database Management

## 1.14.5 - 2026-11-22

### Fixes
- Start TapMap on Intel Macs where it kept running in the background without a menu bar icon or web interface

## 1.14.4 - 2026-11-09

### Fixes

- Monitor connections and record Insights history while no browser tab is open, including when TapMap starts automatically at login
- Keep notifications enabled once the learning period has completed, also after restarts and periods without activity
  - Existing installations complete the learning period from their recorded history
- Show Windows notifications under TapMap with its name and icon
- Keep a corrupt history file as a timestamped backup instead of replacing it with empty history
- Preserve connection history without location data to prevent repeated new-connection reports after restarts

## 1.14.3 - 2026-11-08

### Features

- Open a 30-day history for apps, providers, countries, and ports in the Insights panel
  - Show when each entry was last seen, its earliest recorded day within the last 30 days, and how many days it was active
  - Show daily activity for the last 30 days, with the start and end dates
  - Open the history and zoom to the country when a country is clicked; a second click clears the selection

### Improvements

- Remove the Today section from the Insights panel. New activity is shown in Significant Connections and notifications
- Remove the Insights panel reference from the Daily Activity Report summary

### Fixes

- Clear the selected country in Insights and on the map when Reset is clicked
- Show country flags in Chrome and Edge on Windows by bundling the Twemoji Country Flags font
  - Use the same Twemoji flags in all browsers and platforms
  - Credit the Twemoji artwork in About

## 1.14.2 - 2026-09-22

### Distribution

- Make TapMap available through the official Homebrew Cask repository with `brew install --cask tapmap`.

### Fixes

- Clear cached GeoIP lookup results when the databases are reloaded.
- Prevent TapMap's single-letter keyboard shortcuts from triggering when Ctrl, Cmd, or Alt is held.

## 1.14.1 - 2026-09-17

### Fixes

- Stop the GeoIP database management spinner after database updates and rechecks complete.

## 1.14.0 - 2026-09-16

### Features

- Add desktop notifications for Significant Connections on Windows, Linux, and macOS
  - Enable desktop notifications by default
  - Add **Notifications (N)** under INSIGHTS
  - Store the notification setting between TapMap sessions
  - Use the operating system's native notification system
  - Request notification permission on macOS
  - Keep desktop notifications independent from MQTT notifications

### Fixes

- Prevent the system tray from crashing on Debian Forky when PyGObject fails during tray initialization
  - Handle `AssertionError` when creating the system tray icon
  - Pin PyGObject to 3.54.5 on Linux

### Documentation

- Document desktop notifications, platform behavior, privacy, and Docker limitations

## 1.13.0 - 2026-09-10

### Features

- Add MQTT notifications for Significant Connections
  - Configure MQTT with `tapmap --configure-mqtt`
  - Support TLS and optional authentication
  - Delay notifications until the configurable Insights learning period is complete

### Fixes

- Handle Significant Connections when the process PID is unavailable

## 1.12.3 (2026-09-07)

### Fixes

- Pin Dash to 4.1.0 to avoid a browser renderer performance regression

## 1.12.2 (2026-09-06)

### Fixes

- Prevent MaxMind license keys from appearing in exception tracebacks and logs

## 1.12.1 (2026-09-05)

### Fixes

- Keep the menu open when toggling Insights, Technical details, or automatic startup
- Show modal windows immediately with a loading indicator

## 1.12.0 (2026-09-04)

### Features

- Add Significant Connections history and detail view
  - Add **Significant connections (S)** under INSIGHTS
  - Show stored event, location, application, connection, process, and verification information

### Improvements

- Update persisted Significant Connections when deferred application verification completes

### Documentation

- Document the Significant Connections history and detail view

## 1.11.0 (2026-09-03)

### Features

- Add system tray support (Windows, macOS, Linux)
  - Keep TapMap running after the browser tab or window is closed
  - Open or quit TapMap from the tray icon (menu bar on macOS)

- Add automatic startup at login (Windows, macOS, Linux)
  - Add **Run TapMap automatically** in TOOLS and the `R` keyboard shortcut
  - Enable automatic startup by default after a fresh installation
  - Start TapMap without opening the browser when launched automatically at login
  - Add `--no-browser` command-line option

### Improvements

- Align Insights with mapped public connections
  - Include only mapped public connections in Insights and the Daily Activity Report
  - Keep unmapped public connections eligible for Significant Connections
  - Clarify connection and Insights state handling

- Open the running TapMap instance in the browser when TapMap is launched again

### Documentation

- Update Help and architecture documentation for connection and Insights state
- Update README, Help, About and architecture documentation for the system tray, autostart and browser lifecycle
- Update Privacy, Application Information and GeoDB Management documentation for local history and location accuracy

## 1.10.1 (2026-08-24)

### Packaging

- Fix Windows installer inclusion in GitHub Release assets

## 1.10.0 (2026-08-24)

### Features

- Add cross-platform application information
  - Show application name and creator/publisher for network connections
  - Show platform-native signature and verification information
  - Support Windows, macOS and Linux
  - Add application information to map hover summaries and marker details
  - Add **Technical details** option with `T` keyboard shortcut
  - Allow executable paths to be opened in the system file manager

### Improvements

- Improve application information performance
  - Move expensive verification to background processing
  - Show application identity information immediately
  - Cache and reuse completed verification results
  - Show **Retrieving...** while verification is pending

- Refactor connection and unmapped state handling to support future features

### Packaging

- Add SignPath test signing to the Windows build and packaging pipeline
  - Sign the application, uninstaller and installer through the same signing process
  - Generate Windows VERSIONINFO from project metadata

### CI

- Simplify and align Windows, Linux and macOS build pipelines
- Separate runtime, test and build dependencies

### Documentation

- Add application information documentation
- Add AppInfo performance documentation
- Publish Architecture, Contributing and Security documentation
- Add GitHub issue and discussion templates
- Update README and Help

## 1.9.0 (2026-07-21)

### Features
- Add graceful application shutdown
  - Add **Exit** (`X`) keyboard shortcut
  - Add shutdown confirmation dialog
  - Allow clean application shutdown from the UI

- Add cache export
  - Replace **Show cache in terminal** with **Export Cache**
  - Export the current cache snapshot as a timestamped text file

### Improvements
- Improve application branding
  - Add application icon for packaged Windows executable
  - Add favicon

- Improve Daily Activity Report wording
  - Simplify activity summary text

- Improve application logging
  - Remove temporary diagnostics

### Packaging
- Add professional application packaging
  - Package Windows with native installer
  - Add signed and notarized macOS DMG distribution
  - Add Linux DEB package

### CI
- Introduce reusable cross-platform build workflows
- Consolidate build orchestration into a single workflow
- Standardize packaging across Windows, macOS and Linux
- Automate GitHub Releases
- Publish multi-architecture Docker images
- Generate SHA256 checksums for release artifacts

### Documentation
- Publish Privacy Policy
- Add Privacy Policy to the documentation site
- Add **Featured in** section
- Update README
- Update Help
- Refresh installation and packaging documentation

## 1.8.1 (2026-06-29)

### Features
- Improve map navigation
  - Add **Fit Connections** (keyboard `Z` and Plotly toolbar button)
  - Fit the map to all mapped connections
  - Improve country zoom by fitting the selected country's bounds
  - Highlight the selected country in the Insights panel

- Add runtime configuration options
  - Add `TAPMAP_LAUNCH_BROWSER`
  - Add `TAPMAP_CACHE_RETENTION_MIN`

### Improvements
- Improve single-instance detection
  - Validate process identity using PID and process creation time
  - Automatically replace stale or invalid lock files

### Refactor
- Rename `country_centers.py` to `country_info.py`
- Refactor map camera calculations

### Documentation
- Simplify the README and move detailed guides to the documentation site
- Update Help for the new map navigation features
- Add acknowledgements for community contributions

## 1.8.0 (2026-06-18)

### Features
- Add GeoDB Management
  - Manage GeoIP databases directly from the application
  - Support MaxMind GeoLite2 installation and updates
  - Support DB-IP Lite installation and updates
  - Detect installed provider and database status
  - Show database version and freshness information
  - Recheck and reload databases without restarting TapMap

### Improvements
- Improve Daily Activity Report
  - Refine narrative wording and report tone
  - Improve alignment between wording, recurrence visuals, and provider concentration curves
  - Simplify provider concentration summaries

- Improve GeoIP database handling
  - Add dedicated GeoDB service layer
  - Add provider-specific MaxMind and DB-IP integrations
  - Automatically reload GeoIP runtime after database operations
  - Persist MaxMind credentials using system keyring on desktop installations and local storage in Docker
  - Improve startup handling when databases are missing

- Improve GeoDB user experience
  - Add provider selection workflow
  - Add installation and update status feedback
  - Disable actions while GeoDB operations are running
  - Add loading indicators for long-running operations
  - Add direct access to the GeoDB data directory

- Improve About view
  - Show active GeoIP provider
  - Show installed database date information

### UI
- Add GeoDB Management modal
- Add GeoDB provider comparison and installation workflow
- Add GeoDB status cards and operation feedback
- Add GeoDB loading indicators and status animations
- Improve modal rendering architecture

### Refactor
- Introduce dedicated GeoDB package
  - Add GeoDB orchestration service
  - Add MaxMind provider implementation
  - Add DB-IP provider implementation

- Replace GeoDB response flow with event-based UI updates
- Separate GeoDB controller, rendering and OS integration responsibilities
- Simplify callback architecture and runtime reload handling
- Split frontend assets into dedicated keyboard, accordion and GeoDB modules
- Remove obsolete GeoDB code paths and diagnostics

### Testing
- Add GeoDB regression coverage
- Expand smoke-test coverage for GeoDB workflows
- Add application data directory tests
- Add GeoInfo provider-related tests

### Documentation
- Update application data directory README handling
- Automatically refresh bundled GeoDB README when format changes
- Update GeoDB-related application and module documentation
- Reorganize MkDocs documentation structure
- Add dedicated Docker, GeoIP Database Management, and Environment Variables guides
- Refresh Help and About documentation

## 1.7.2 (2026-05-26)

### Features
- Add runtime location override using `TAPMAP_LON` and `TAPMAP_LAT`
- Skip external public-IP lookup when runtime coordinates are provided
- Add ENV local-location mode to status line and About view

### Testing
- Add focused regression tests for runtime location override parsing
- Add boundary and validation coverage for runtime coordinate parsing
- Add comprehensive regression coverage for rolling 30-day insights bitmaps
- Add boundary tests for bitmap aging, pruning, and re-observation semantics
- Clarify internal `anchor_day` bitmap semantics without changing persistence format

### Documentation
- Document runtime location override environment variables
- Document privacy behavior for automatic public-IP detection
- Document Daily Activity Report keyboard shortcut in README
- Update Help and About semantics for ENV location mode

### CI
- Clarify macOS build naming in artifact workflow

### Maintenance
- Ignore full Docker runtime directory
- Fix MkDocs README list rendering
- Remove unused Flask dependency

## 1.7.1 (2026-05-20)

### Improvements
- Integrate Insights Log into modal flow
  - Replace external log opening with internal modal drilldown
  - Remove Flask `/open-log` route
  - Remove OS-level log opening
  - Preserve on-demand log generation
  - Add navigation:
    Daily Activity Report -> Insights Log -> back to report

### UI
- Improve Insights Log layout and spacing
- Center terminal-style log block
- Preserve left-aligned fixed-width console formatting

## 1.7.0 (2026-05-20)

### Features
- Add Daily Activity Report
  - Summarize recent network activity
  - Show recurring activity patterns
  - Show provider concentration analysis
  - Show country activity visualization
  - Add generated activity log view
- Add generated insights log
  - Include detailed timelines for applications, providers, countries and ports
  - Add "Open generated log" support
- Add accordion-style grouped menu
  - Group actions and views into expandable sections
  - Add keyboard shortcut for Daily Activity Report
- Add globe logo to application header

### Improvements
- Improve insights persistence robustness
  - Save `insights.json` atomically
  - Recover safely from corrupt or invalid insights data
  - Prevent concurrent writers with single-instance PID lock handling
  - Handle stale lock files safely

### Refactor
- Extract insights persistence orchestration from `app.py`
- Remove dead established-state filtering logic
- Remove dead CSS rules

### Testing
- Add persistence regression tests
- Add tests for insights save/load handling and lock handling
- Expand Daily Activity Report and insights log test coverage

### Documentation
- Update README and Help for Daily Activity Report and historical insights

## 1.6.3 (2026-05-04)

### Improvements
- Add macOS x86_64 build (Intel)
- Improve artifact naming and consistency

### Notes
- No breaking changes
- No changes to application functionality
- Distribution and packaging improvements only

## 1.6.2 (2026-04-29)

### Insights
- Include all tied items in Top 5 lists based on 30-day activity

## 1.6.1 (2026-04-28)

### CI
- Fix Docker latest tag publishing in release workflow

### Docker
- Ensure latest tag always points to current release

### Notes
- No functional changes
- No changes to application behavior

## 1.6.0 (2026-04-28)

### Refactor
- Move codebase to src/tapmap
- Switch to python -m tapmap
- Align imports and test structure

### CI
- Update workflows to use CLI instead of file execution
- Add Docker smoke test to release workflow
- Ensure CI reflects real runtime usage

### Docker
- Install package with pip install .
- Use module entrypoint instead of direct script execution
- Align Docker and compose configuration

### Documentation
- Improve README introduction
- Refine insights section in README
- Fix formatting and spacing

### Maintenance
- Update GitHub Actions
- Skip CI for documentation-only changes


## 1.5.0 (2026-04-24)

### Features
- Add Insights panel with 30-day activity
  - Show new items today not seen in the last 30 days
  - Show most frequently observed items
  - Group by apps, providers, countries and ports
- Persist activity data across restarts

### Improvements
- Simplify status model to WAIT, OK and ERROR
- Standardize socket family values

### Testing
- Add unit tests for netinfo backends, model classification, geoinfo and public IP utilities

### Documentation
- Add repository setup and workflow documentation


## 1.4.3 (2026-03-29)

### Maintenance
- Change release workflow to draft, upload and publish flow


## 1.4.2 (2026-03-28)

### Fixes
- Publish Docker image for linux/amd64 and linux/arm64

### Documentation
- Clarify CLI usage
- Clarify Docker process visibility


## 1.4.1 (2026-03-26)

### Features
- Improve CLI help
- Document CLI usage
- Add Docker smoke test in build workflow

### Maintenance
- Add Docker Hub publish to release workflow
- Push Docker images with latest and version tags


## 1.4.0 (2026-03-25)

### Features
- Add macOS backend using lsof

### Fixes
- Run version check only for release tags

### Documentation
- Update backend testing documentation
- Update README and acknowledgements

### Maintenance
- Add macOS artifacts to release workflow


## 1.3.2 (2026-03-21)

### Fixes
- Show server host and Docker status in About view


## 1.3.1 (2026-03-20)

### Fixes
- Read version from pyproject


## 1.3.0 (2026-03-20)

### Features
- Add Linux Docker support

### Documentation
- Add Docker Hub usage instructions


## 1.2.0 (2026-03-17)

### Features
- Add Linux build and release artifacts

### Fixes
- Improve Linux ss handling before moving to psutil
- Make server port configurable via config and TAPMAP_PORT

### Improvements
- Use psutil backend for Linux and Windows

### Documentation
- Improve MkDocs configuration
- Update README

### Maintenance
- Update GitHub Actions workflows


## 1.1.0 (2026-03-10)

### Features
- Add pytest layout and CI test execution

### Improvements
- Refactor UI and backend structure

### Documentation
- Add MkDocs documentation
- Improve module docstrings


## 1.0.8 (2026-03-07)

### Fixes
- Show PID in terminal cache view

### Improvements
- Refactor UI, state handling and table helpers

### Documentation
- Add demo GIFs to README

### Maintenance
- Apply Ruff formatting
- Clean up project structure


## 1.0.7 (2026-02-28)

### Features
- Add LAN/LOCAL connections view
- Aggregate unmapped endpoints and add connection count
- Add checkbox to include or exclude system processes in open ports table

### Fixes
- Improve release packaging and CI workflows

### Improvements
- Refactor netinfo backend and status handling

### Documentation
- Update Help, About and README

### Maintenance
- Add CI workflows and release pipeline


## Earlier versions

Initial development and setup.
