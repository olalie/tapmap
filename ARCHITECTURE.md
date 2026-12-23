# Architecture

## Overview

TapMap is a local-first network awareness application centered around an interactive world map.

The application periodically collects active network connections, enriches them with GeoIP information, and visualizes them as connection lines and map markers.

TapMap maintains two separate views of network activity:

- Session state used for real-time visualization and network inspection.
- Historical state used for insights and long-term analysis.

The map is the primary user experience. Additional functionality is exposed through panels and modal views rather than separate application pages.

---

## Design Principles

### Local-first

TapMap runs entirely on the local machine.

Network activity data is processed locally unless the user explicitly configures an external integration such as MQTT.

GeoIP lookups use local databases.

### Awareness, not control

TapMap is an awareness tool.

It visualizes and analyzes network activity but does not block, filter, or modify traffic.

### MVC-inspired architecture

TapMap follows an MVC-inspired architecture adapted for Dash and Plotly.

The architecture separates:

- Model: data collection and backend integration
- State: deterministic application logic
- UI: rendering and presentation
- Controller: callback orchestration and application flow

---

## High-Level Architecture

```text
                     app.py
                  (Controller)

                         │

         ┌───────────────┼───────────────┐
         │               │               │

         ▼               ▼               ▼

      model           state            ui
     (facade)       (logic)       (rendering)
```

---

## Model Layer

The model layer acts as a backend facade.

Platform-specific network collection, GeoIP enrichment, and snapshot construction are hidden behind a unified interface.

The rest of the application interacts with the model through:

```text
Model.snapshot()
```

rather than platform-specific implementations.

Examples:

```text
                 Model
                   │
                   ▼

                NetInfo
                   │

      ┌────────────┴────────────┐
      │                         │

      ▼                         ▼

PsutilNetInfo             LsofNetInfo
(Linux/Windows)            (macOS)
```

Responsibilities include:

- Socket inspection
- Process discovery
- Public IP discovery
- GeoIP enrichment
- Application information and platform verification
- Snapshot creation

---

## State Layer

The state layer contains deterministic application logic.

Examples include:

- Connection and Unmapped state (session caches)
- Insights processing
- Significant Connections evaluation and history
- Menu state
- Modal state
- Keyboard handling
- Status calculations

The state layer contains no Dash rendering code.

---

## UI Layer

The UI layer builds Dash and Plotly output.

Responsibilities include:

- Map rendering
- Layout construction
- Modal content
- Daily Activity Report rendering
- Formatting helpers

The UI layer contains no business logic.

---

## GeoDB Subsystem

The GeoDB subsystem manages GeoIP database lifecycle and provider integrations.

The subsystem consists of:

- A UI integrated into the shared modal framework
- A service layer responsible for orchestration
- Provider-specific implementations for MaxMind and DB-IP

Responsibilities include:

- Database installation
- Database updates
- Provider switching
- Validation
- Provider abstraction
- Status reporting

`GeoDbService` and `GeoInfo` share the work as follows:

- Selection: `GeoDbService.selected_pair()` chooses the pair to use from the files on disk: one complete City and ASN pair of one provider, with MaxMind GeoLite2 first when both are valid. At startup and on Recheck, `app.py` opens the selected pair in `GeoInfo`, or closes the readers when there is none.
- Activation: `GeoInfo.reload()` replaces the readers only after both files of the new pair have opened. If they cannot be opened, the previous readers stay open. The UI and the status line show the provider that `GeoInfo` has open.
- Installation and switching: `GeoDbService.install()` reuses a valid pair of the target provider on disk, or downloads, validates and places a new one. It then calls an activation callback from `app.py`, so GeoDB does not import the model layer. The other provider's files are removed only after the activation has succeeded. Afterwards, `app.py` opens the selected pair again if it differs from the open readers, for example when the old files could not be removed.
- Update: `GeoDbService.update()` compares the remote version with the local version of the selected pair. When a newer version exists, it downloads, validates and places the new files of the same provider and activates them through the same callback. Files of the other provider are not touched.
- Age: `GeoInfo` records the older MMDB `build_epoch` of the open pair when the readers open. `state/geodb_age.py` decides whether it is more than 30 days old. On each poll, the status line callback shows or hides a warning button that stays in the layout, based on that decision and without reading the database files. GeoIP Database Management contains the same warning, which the stylesheet shows only while the button is visible.

`GeoDbRunner` runs one GeoDB operation at a time. Installations, switches and updates started from the web UI run on a short-lived background thread. Recheck and the initial installation run in the calling thread. The runner state reaches the browser through a small store.

GeoDB is intentionally separated from the model layer.

The model layer consumes geolocation data, while GeoDB manages the databases and providers that make geolocation possible.

This separation isolates provider-specific concerns such as downloads, credentials, version checks, validation, and activation from network collection and snapshot generation.

---

## Lifecycle, Tray, and Autostart

TapMap runs as a single desktop process with three long-running application threads: the main thread owns the tray icon and application lifecycle, the local web server runs on one background thread, and a poller thread observes network connections. GeoDB operations started from the web UI run on short-lived background threads, and AppInfo runs platform verification on a worker pool. The tray/lifecycle code communicates with the rest of the application only through a narrow interface and never reaches into `Model` or state stores directly; the poller thread runs a polling function supplied by the application.

When no valid GeoIP database pair exists at startup, the poller first attempts to install DB-IP Lite. Collection begins after the attempt, whether the installation succeeded or failed. The poller then takes a snapshot every 5 seconds until shutdown, independently of any browser session, including when TapMap starts with `--no-browser`. The web UI only renders the latest completed poll. Shared state is guarded by locks in `TapMap`: one for `Model` observation and GeoIP readers, one for analysis state, history, and the published poll result, and one that serializes history saves. On shutdown, TapMap stops the poller before the final history save, then releases the instance lock file and closes `Model` resources. If the poller does not stop in time, TapMap saves with bounded lock waits and keeps the lock file and `Model` resources until the process exits.

All shutdown paths (tray Quit, the web UI Exit, process signals, and Docker container termination) go through the same coordinated shutdown sequence. Closing the browser tab does not stop TapMap; the browser and the TapMap process have independent lifetimes.

If a tray backend is unavailable, TapMap continues running without one; the web UI remains the way to interact with and exit the application.

Responsibilities:

- `lifecycle.py` — shutdown request handling, the tray run loop, signal handlers, and the server and poller threads, including a startup step that runs before the first poll.
- `tray.py` — tray icon and menu construction (Open TapMap / Quit TapMap).
- `autostart/` — per-platform login autostart integration.

### Autostart

TapMap can register itself to launch automatically at login. Each platform's native mechanism is the sole source of truth for current autostart state; it is never duplicated into `settings.json`.

- Windows: a per-user Scheduled Task, managed through Task Scheduler COM.
- macOS: `SMAppService.mainApp`.
- Linux: an XDG autostart desktop entry.

A one-time marker records that initial autostart setup has been handled. It never represents current ON/OFF state.

Docker/headless runs share the same lifecycle and shutdown model but have no tray and no autostart integration; container restart behavior is left to the container orchestration.

---

## Data Flow

Network activity enters the system through periodic snapshots taken by the poller thread, whether or not a browser is open.

```text
Network Connections
         │
         ▼

   Model.snapshot()
         │
         ▼

   model_snapshot
```

The snapshot drives two independent data flows.

### Session Flow

Used for real-time visualization.

```text
model_snapshot
       │
       ├──────────────────────┬───────────────────────┐
       │                      │                        │
       ▼                      ▼                        ▼

ConnectionAnalyzer         Open Ports        LAN/LOCAL Services
       │
  ┌────┴────┐
  │         │
  ▼         ▼

mapped   unmapped
  │         │
  ▼         ▼

ConnectionState   UnmappedState
  │                    │
  ▼                    ▼

ui_view            Unmapped Services
  │
  ▼

  Map
```

ConnectionAnalyzer classifies each PUBLIC connection as mapped (usable GeoIP) or unmapped, and routes it into ConnectionState or UnmappedState accordingly. ConnectionState and UnmappedState accumulate observations during the application session. When `TAPMAP_CACHE_RETENTION_MIN` is greater than zero, entries not seen within the retention period are removed. ConnectionState takes precedence: a service in ConnectionState is removed from UnmappedState.

Open Ports and LAN/LOCAL Services are not accumulated. They are read directly from the current snapshot on each render and never pass through ConnectionAnalyzer or either session state store.

### AppInfo Flow

Application identity information is collected as part of normal snapshot processing. Expensive platform verification runs independently in the background.

```text
Model.snapshot()
       │
       ├── Application identity
       │
       ▼
   model_snapshot
       │
       ▼
ConnectionState / UnmappedState

Background verification
       │
       ▼
  AppInfo cache
       │
       ▼
 normal poll
       │
       ▼
ConnectionState / UnmappedState / SignificantConnections
```

Pending verification does not block snapshot creation or map updates. Completed verification information is merged into ConnectionState, UnmappedState, and SignificantConnections independently during subsequent polling.

### Historical Flow

Used for long-term analysis.

```text
model_snapshot
       │
       ▼

ConnectionAnalyzer
       │
       ├── per PUBLIC connection (mapped and unmapped):
       │      evaluate significance against SignificanceHistory
       │      │
       │      ▼
       │   significant? ──▶ SignificantConnections ──▶ significant_connections.json
       │                         │
       │                         ▼
       │                  notification policy
       │                         │
       │                         ▼
       │                dispatch_notification()
       │                         │
       │                         ▼
       │                notification channels
       │
       ▼  (after the loop; mapped PUBLIC connections only)

process_insights()
       │
       ▼

   insights
       │
       ├── Insights Panel
       ├── Daily Activity Report
       └── Insights Log

       │
       ▼

  insights.json
```

Significant Connections evaluation runs per connection, inside the same loop that classifies mapped/unmapped connections, for every PUBLIC connection regardless of mapped/unmapped status. Novelty is judged against SignificanceHistory, which is persisted with Insights and updated as each connection is evaluated. Connections judged significant are appended to SignificantConnections, a bounded, persisted event log.

Insights is a separate, batch-updated structure: after the per-connection loop completes, process_insights() updates the rolling 30-day Insights history using only the mapped PUBLIC connections observed in that poll. Unmapped PUBLIC connections are evaluated for significance but do not contribute to Insights.

Historical state survives application restarts.

Notification handling is separate from Significant Connections history. A newly accepted Significant Connection is stored first, then evaluated against the notification policy. The policy holds notifications back until the learning period has completed; completion is recorded in insights.json and is never revoked. ConnectionAnalyzer returns the eligible events, and after the poll has released its locks they are passed to `dispatch_notification()`, which sends them independently to the configured notification channels. Significant Connections history is not a notification queue, and notification failures do not affect event storage or other channels.

`MqttChannel` owns the MQTT client and its network lifecycle, including connection and reconnection. `DesktopNotificationChannel` delegates notification delivery to the operating system on desktop installations. In Docker, `DockerLogNotificationChannel` writes notifications to the container log instead. The channels operate independently and do not modify ConnectionAnalyzer, SignificantConnections, Insights, or UI state.

---

## State Stores

### model_snapshot

Represents the latest completed network snapshot.

This state is transient and replaced during each polling cycle. The web UI receives it on each UI tick; a tick during a running poll receives the previous completed snapshot.

### ConnectionState

Session-scoped state.

Accumulates mapped PUBLIC connections (usable GeoIP) observed during the current application session, routed here by ConnectionAnalyzer. Entries are keyed by remote IP and port and record every protocol observed. Entries not seen within the cache retention period, if one is set, are removed.

Retained entries may be enriched with completed AppInfo verification results during subsequent polling, even when the corresponding connection is no longer present in the latest snapshot.

Used by the Interactive Map.

Cleared when the application exits or the user clears the cache.

### UnmappedState

Session-scoped state.

Accumulates PUBLIC connections without usable GeoIP observed during the current application session, routed here by ConnectionAnalyzer. Entries are keyed by remote IP and port and record every protocol observed, the same as ConnectionState. Services present in ConnectionState are removed. Entries not seen within the cache retention period, if one is set, are removed.

Retained entries may be enriched with completed AppInfo verification results during subsequent polling, the same as ConnectionState.

Used by Unmapped Services.

Cleared when the application exits or the user clears the cache.

### StatusCache

Session-scoped state for the CACHE counters in the status line.

Records only what ConnectionState and UnmappedState do not hold: the sockets observed per service and the LAN/LOCAL services. MAP and UNM are counted from ConnectionState and UnmappedState, LOC from the LAN/LOCAL records, SERV as MAP + UNM + LOC, and SOCK from the socket records. The records follow cache retention and are cleared with the other caches.

Services are counted by protocol, IP address, and port. Sockets are counted by protocol, IP address, port, and PID or process name.

The browser receives only the five counter values.

### SignificanceHistory

Novelty tracking, persisted in insights.json.

Records the last-seen day for each observed application, country, provider, and port, including values seen only on unmapped connections, plus verification-failure history. At startup, the persisted last-seen days are merged with the days derived from the Insights bitmasks; both dictionaries are shared with InsightsState and updated in memory as each PUBLIC connection is evaluated. Last-seen entries 30 or more days old are pruned before each periodic save.

Used by ConnectionAnalyzer to decide whether a connection is significant.

### SignificantConnections

Persistent historical state.

A bounded, chronological event log (most recent 500) of PUBLIC connections judged significant against SignificanceHistory, covering both mapped and unmapped connections.

Completed AppInfo verification results may update events recorded in the current session during subsequent polling. Events from previous sessions whose verification did not complete are shown as Unknown.

Loaded at startup and periodically written to disk as significant_connections.json.

### insights

Persistent historical state.

Maintains rolling 30-day activity history for:

- Applications
- Countries
- Providers (ASN)
- Ports

Populated only from mapped PUBLIC connections; unmapped PUBLIC connections do not contribute.

Loaded at startup and periodically written to disk as insights.json.

Used by:

- Insights Panel
- Daily Activity Report
- Insights Log

---

## Architectural Boundaries

The following boundaries should be preserved:

- model does not contain UI rendering
- state does not contain Dash or Plotly rendering
- ui does not contain business logic
- GeoIP database management remains isolated in geodb
- historical state remains separate from session state
- tray/lifecycle code does not directly access or manipulate model/state-owned application state
- notification channels do not modify analyzer, historical, or UI state

---

## Repository Structure

```text
src/tapmap/
├── app.py          Controller and callback orchestration
├── config.py       Application configuration
├── runtime.py      Runtime initialization
├── lifecycle.py    Shutdown coordination and the tray run loop
├── tray.py         System tray icon and menu
├── mqtt_cli.py     MQTT configuration CLI
├── mqtt_config.py  MQTT configuration and persistence
│
├── model/          Network collection and GeoIP enrichment
├── state/          Application state and decision logic
├── ui/             Dash and Plotly rendering
├── geodb/          GeoIP database management
├── notifications/  Notification channels and dispatch
├── autostart/      Per-platform login autostart integration
│
└── assets/         Static Dash assets
```

---

## Startup Flow

Application startup begins in:

```text
tapmap.__main__
    ↓
main()
    ↓
build_runtime()
    ↓
TapMap()
    ↓
run()
```

During startup:

1. Runtime configuration is created.
2. GeoIP services are initialized, and the valid database pair on disk, if any, is opened.
3. Historical insights are loaded from disk.
4. Dash callbacks are registered.
5. The tray and browser launch are initialized, the web server and the poller start on background threads, and the main thread runs the application lifecycle. Without a valid GeoIP database pair, the poller attempts to install DB-IP Lite before its first poll and starts polling whether the installation succeeds or fails.

---

## Related Documentation

- [README](README.md)
- [CONTRIBUTING](CONTRIBUTING.md)
- [SECURITY](SECURITY.md)
- [Privacy Policy](PRIVACY.md)
- [Docker](docs/docker.md)
- [GeoIP Database Management](docs/geodb-management.md)
- [Environment Variables](docs/environment-variables.md)
- [Desktop Notifications](docs/desktop-notifications.md)
- [MQTT](docs/mqtt.md)
- [Backend Testing](docs/backend-testing.md)
- [Application Information](docs/application-information.md)
- [AppInfo Performance](docs/appinfo-performance.md)
