<p align="center">
  <img src="docs/images/tapmap-logo.svg" width="100">
</p>

# TapMap

[![Latest version](https://img.shields.io/github/v/release/olalie/tapmap)](https://github.com/olalie/tapmap/releases) [![platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20Linux%20%7C%20macOS-blue)](https://github.com/olalie/tapmap/releases) [![Docker Pulls](https://img.shields.io/docker/pulls/olalie/tapmap)](https://hub.docker.com/r/olalie/tapmap) [![License](https://img.shields.io/github/license/olalie/tapmap?cacheSeconds=0)](https://github.com/olalie/tapmap/blob/main/LICENSE)

[![TapMap demo](docs/images/tapmap_teaser.webp)](https://youtu.be/uNmgKK6XRPY)

[Watch the full demo (2:22)](https://youtu.be/uNmgKK6XRPY)

Featured in: [How-To Geek](https://www.howtogeek.com/this-self-hosted-global-map-revealed-how-my-network-connects-to-the-outside-world/) • [MakeUseOf](https://www.makeuseof.com/i-put-my-computers-internet-traffic-on-map-didnt-expect-what-found/) • [Help Net Security](https://www.helpnetsecurity.com/2026/11/18/tapmap-network-map-open-source/) • [kode24](https://www.kode24.no/artikkel/da-pc-en-min-begynte-a-tegne-linjer-til-kina/263807) • [AI Heartland](https://ai-heartland.com/tool/tapmap-network-visualizer/)

**Watch your computer connect across the internet in real time. Discover the world behind your apps.**

Runs locally. No telemetry. Docker supported on Linux.

TapMap inspects local socket data, enriches IP addresses with geolocation, and visualizes the locations on an interactive map.

It also builds a local activity history to provide insights and identify patterns in network activity over time.

It is an awareness tool, not a firewall or a full security suite.
It makes network activity visible and easy to explore.

---

## Quick start

#### Desktop

Choose an installation method for your platform.

**Windows**

Install with WinGet:

    winget install --id TipTeknologiiPraksisAS.TapMap -e

Alternatively, download and run the Windows installer from the [Releases page](https://github.com/olalie/tapmap/releases).

Before upgrading, quit TapMap using the system tray icon.

**macOS**

Install with Homebrew:

    brew install --cask tapmap

Alternatively, download the appropriate `.dmg` image from the [Releases page](https://github.com/olalie/tapmap/releases), open it, and drag **TapMap** to **Applications**.

**Linux**

Download and install the `.deb` package from the [Releases page](https://github.com/olalie/tapmap/releases).

#### Docker (Linux host only)

    docker run --rm \
    --network host \
    -v ~/tapmap-data:/data \
    -e TAPMAP_IN_DOCKER=1 \
    olalie/tapmap:latest

For Docker configuration, updates, process visibility, and Docker Compose usage, see [Docker](https://olalie.github.io/tapmap/docker/).

---

## Why TapMap

Your computer connects to many systems without you noticing.

TapMap makes this visible so you can:

- See where connections go  
- Notice when something new appears  
- Understand what is normal over time  
- Explore connections with hover and click

---

## What TapMap shows

- Services your computer connects to
- Their approximate locations on a world map
- Application information for each network operator
- Operating system verification status for applications
- Nearby locations highlighted when multiple connections overlap
- Insights panel showing frequent activity and the 30-day history of each entry
- Significant Connections history of new applications, countries, network operators, ports, and failed verification
- Desktop and MQTT notifications for new Significant Connections
- Daily Activity Report with application patterns, provider analysis, and activity timelines
- Unmapped public services with missing geolocation
- Established LAN and LOCAL services
- Local open ports (TCP LISTEN and UDP bound)

All data is collected locally on your machine.

---

## How to use

- Hover map markers to see applications using the selected network operator
- Click map markers for detailed application information
- Enable **Technical details (T)** in the menu to display executable paths, processes, PIDs, signatures, and other technical information
- Open the menu in the upper-left corner to access Insights and network tools
- Open the Daily Activity Report with **D**
- Open Significant Connections with **S**
- Click entries in Insights to see their 30-day history. Countries also zoom the map

---

## Insights and Daily Activity Report

TapMap builds a rolling 30-day history of network activity and helps you understand what is normal, new, recurring, or unusual.

The Insights panel highlights:

- Frequent apps, providers (ASN), countries, and ports (Top 5+, including ties)
- Click an entry to see its 30-day history: last seen, earliest recorded activity, and active days
- Click a country to open its history and zoom to it on the map. Click the selected country again to clear the selection

The Daily Activity Report provides a broader summary of recent activity:

- Application recurrence patterns (seen once, occasional, recurring, and stable)
- Provider concentration analysis
- Country activity visualization
- Generated activity logs with detailed timelines

The map shows connections observed since TapMap started or the cache was last cleared. Cache retention can limit this period. Insights and the Daily Activity Report use activity collected during the last 30 days.

To build a complete activity history, keep TapMap running while your system is in use. Running it at startup is recommended.

---

## Significant Connections and notifications

Significant Connections records new applications, countries, network operators, remote ports, and failed application verification.

Open **Significant Connections** from the **INSIGHTS** menu or press **S** to view up to 500 recent events.

Desktop notifications are enabled by default on Windows, Linux, and macOS. Use **Notifications (N)** in the **INSIGHTS** menu to turn them on or off. In Docker, notifications are written to the container log instead.

TapMap can publish new Significant Connections to an MQTT broker. Run the configuration wizard to set up the connection:

    tapmap --configure-mqtt

See [MQTT](https://olalie.github.io/tapmap/mqtt/) for details.

---

## How it works

TapMap's live map follows a simple local pipeline:

    socket scan → IP extraction → GeoIP lookup → map rendering

It uses:

- `psutil` (Windows and Linux) or `lsof` (macOS) to read active network connections
- Operating system metadata and verification mechanisms to identify and verify applications
- GeoIP databases for IP geolocation
- Dash and Plotly to render an interactive world map

---

## How it runs

TapMap runs locally as a web server and opens your browser:

http://127.0.0.1:8050/

If it does not open automatically, enter the address manually.

TapMap keeps running after you close the browser tab or window. Use the system tray icon (menu bar on macOS) to open or quit TapMap.

**Run TapMap automatically** starts TapMap at login. It is enabled by default after a fresh installation and can be changed from the **TOOLS** menu. When started automatically, TapMap runs in the background without opening the browser.

The system tray and autostart are available for desktop installations, not Docker.

TapMap works with the default configuration.

For custom settings, see [Environment Variables](https://olalie.github.io/tapmap/environment-variables/), including [Persistent environment variables](https://olalie.github.io/tapmap/environment-variables/#persistent-environment-variables).

Users running TapMap from source can also adjust settings in `config.py`.

---

## GeoIP databases

TapMap uses GeoIP databases to display locations on the map.

TapMap automatically installs DB-IP Lite if no valid GeoIP database pair is found at startup.

Installation, updates, provider switching, and manual installation are documented in [GeoIP Database Management](https://olalie.github.io/tapmap/geodb-management/).

---

## Documentation

Additional documentation:

- [Application Information](https://olalie.github.io/tapmap/application-information/)
- [GeoIP Database Management](https://olalie.github.io/tapmap/geodb-management/)
- [Environment Variables](https://olalie.github.io/tapmap/environment-variables/)
- [Desktop Notifications](https://olalie.github.io/tapmap/desktop-notifications/)
- [MQTT](https://olalie.github.io/tapmap/mqtt/)
- [Docker](https://olalie.github.io/tapmap/docker/)
- [Build Guide](https://olalie.github.io/tapmap/build/)
- [Backend Testing](https://olalie.github.io/tapmap/backend-testing/)
- [Privacy Policy](https://olalie.github.io/tapmap/privacy/)

---

## Interface

#### Main view

Interactive world map with live connections, application information, operating system verification status, Insights, and quick access to major features.

![Main view](docs/images/menu_and_insights.png)

#### Application information

Hover over map markers to see the applications using each network operator. Click a marker for additional application details or enable **Technical details (T)** for executable paths, processes, PIDs, signatures, and other technical information. The setting applies to map tooltips, map detail windows, and Unmapped public services.

![Application information](docs/images/application_info.png)

#### Daily Activity Report
Historical analysis of applications, providers, countries, and activity patterns observed during the last 30 days.

![Daily Activity Report](docs/images/daily_activity_report.png)

#### GeoIP Database Management
Install and update GeoIP databases, switch providers, and verify database status.

![GeoIP Database Management](docs/images/geoip_db_mgt.png)

#### Open ports
View local TCP listening ports and UDP bound ports, including processes and services.

![Open ports](docs/images/open-ports.png)

#### Unmapped services
Inspect connections that could not be geolocated and therefore do not appear on the map.

![Unmapped services](docs/images/unmapped-services.png)

---

## Keyboard controls

| Key | Action |
|-----|--------|
| D   | Daily Activity Report |
| I   | Toggle Insights panel |
| S   | Significant Connections |
| N   | Toggle notifications (menu open) |
| U   | Unmapped public services |
| L   | Established LAN/LOCAL services |
| O   | Open ports |
| G   | GeoIP Database Management |
| R   | Run TapMap automatically (menu open) |
| E   | Export cache |
| C   | Clear cache |
| H   | Help |
| A   | About |
| Z   | Fit Connections |
| T   | Toggle Technical details |
| X   | Exit |
| ESC | Close window |

---

## Privacy

TapMap is designed to protect your privacy. It processes network connection data locally, does not send telemetry or analytics, and performs geolocation using local GeoIP databases. If MQTT notifications are configured, Significant Connection data is published to the configured MQTT broker.

For details, see [PRIVACY.md](PRIVACY.md).

---

## Platforms and downloads

Download the latest version from the [Releases page](https://github.com/olalie/tapmap/releases).

Available downloads:

- Windows installer (x64)
- Linux (.deb, amd64)
- macOS (Apple Silicon)
- macOS (Intel)
- Docker image (linux/amd64 and linux/arm64), from [Docker Hub](https://hub.docker.com/r/olalie/tapmap)

Windows and macOS releases are digitally signed by TIP Teknologi i Praksis AS. macOS releases are also notarized by Apple.

Tested on:

- Windows 11
- Ubuntu
- macOS (Apple Silicon)

Community testing has confirmed support on additional platforms and architectures.

Command-line options:

    tapmap --help

    tapmap --version
    tapmap -v

    tapmap --no-browser

    tapmap --configure-mqtt

---

## Windows SmartScreen

The Windows installer is digitally signed. Microsoft Defender SmartScreen may still show a warning in some cases, for example for a newly published release.

If Windows displays a SmartScreen warning when running the installer:

1. Click **More info**.
2. Verify that the publisher is TIP TEKNOLOGI I PRAKSIS AS.
3. Click **Run anyway**.

---

## Run from source

Requirements:

- Python 3.13+

On Ubuntu/Debian, install the system dependencies required by PyGObject and the system tray:

    sudo apt install pkg-config libcairo2-dev libgirepository-2.0-dev gcc python3-dev gir1.2-ayatanaappindicator3-0.1 gir1.2-notify-0.7

Create a virtual environment:

    python -m venv .venv

Activate it on Linux or macOS:

    source .venv/bin/activate

Activate it on Windows (PowerShell):

    .venv\Scripts\Activate.ps1

Install dependencies:

    pip install -r requirements.txt
    pip install -e .

On Linux, also install the system tray dependencies:

    pip install -r requirements-linux-desktop.txt

Run:

    python -m tapmap

For tests, building, packaging, signing, and release workflows, see the [Build Guide](https://olalie.github.io/tapmap/build/).

---

## Project

[TapMap](https://tip.no/tapmap) is developed by Ola Lie at [TIP Teknologi i Praksis AS](https://tip.no).

---

## License

MIT License

---


## Acknowledgements

Many thanks to the community members who reported bugs, tested pre-release builds, and suggested improvements.

- @zero77 for reporting the Debian Forky startup crash and thoroughly testing diagnostic builds, system tray behavior, and the final fix.
- @Phil353556 for reporting the Ubuntu 24.04 startup failure, testing the fix, testing Docker on Raspberry Pi, and suggesting improvements to Docker logging and documentation.
- @dylanpulver for the detailed analysis of Linux build compatibility and library conflicts.

- @sersora0986 for reporting the Dash renderer performance issue and testing diagnostic builds to help identify the cause.

- @faxotherapy for reporting macOS compatibility issues and testing Intel builds.  
- @nafarinha for confirming architecture support and validating macOS behavior.

- @TechStud for reporting Docker image security vulnerabilities and the missing private vulnerability reporting channel.
- @totti4ever for reporting Docker multi-arch issues and confirming the fix on arm64.  
- @khadanja for suggesting a Docker-based workaround.

- @TechnVision for raising the configurable port use case.  
- @desrod for suggesting a solution for configurable port support.  
- @hugalafutro for suggesting optional SYS_PTRACE support for process visibility on Linux.

- @mad-tunes for suggesting optional browser launch control when running TapMap as a service, and configurable cache retention to reduce map clutter on busy systems.

- @forthrin for detailed first-use feedback and suggestions that improved map navigation and overall usability, and for reporting that no browser tab opened when TapMap was already running, which led to logging of browser launch failures.

- @Zigul1 for reporting the broken MaxMind links in GeoIP Database Management.

- @JustinWebDev for reporting the loading spinner issue in windows, and for feedback that led to clearer bind scopes in Open ports and a clearer Technical details option.

