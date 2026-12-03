# AppInfo startup performance

This document describes the investigation and resolution of a startup performance regression observed after AppInfo was introduced.

It records the observed problem, performance measurements, identified causes, alternative solutions considered, the chosen approach, and its implementation. [Current Linux performance](#current-linux-performance) describes how the current Linux implementation performs.

The measurements under [Investigation](#investigation) were taken before progressive background verification was introduced. They remain valid as the reason for that change, but the Linux measurements no longer describe the current Linux implementation.

_Last reviewed: 2026-12-01_

---

## Problem and goal

After AppInfo was introduced, TapMap showed a significant startup regression. Network connections and map lines that previously became visible almost immediately could take close to 10 seconds, or two to three network snapshot intervals, to appear.

The goal was to identify the cause of this regression and restore fast startup without removing AppInfo functionality or compromising the quality of the application information it provides.

---

## Investigation

Startup and AppInfo processing were measured to identify where the additional processing time was spent.

AppInfo was measured separately on Windows, macOS, and Linux. The measurements below identify the dominant operations and show the effect of the existing in-memory cache.

No verification behavior was changed during these measurements. The hardware and measurement method were not recorded.

### Windows

The dominant operation was:

`Microsoft.Security.Extensions.FileSignatureInfo.GetFromFileStream()`

Measured:

- 102 active connection records
- 16 unique executables
- Cold AppInfo enrichment: ~5.43 s
- `GetFromFileStream()`: ~5.28 s, about 99% of measured AppInfo time
- Warm cached enrichment: effectively instantaneous

The cost increased significantly with executable size. VERSIONINFO lookup, publisher extraction, and the `WinVerifyTrust` fallback were comparatively inexpensive.

Conclusion:

- Windows startup cost was dominated by `FileSignatureInfo.GetFromFileStream()`
- large executables were particularly expensive to verify
- the existing AppInfo cache was effective after the initial lookup

### macOS

The dominant operation was:

`spctl -a -vvv --type execute <path>`

Measured:

- `spctl` took roughly 2.3 s per applicable application
- `codesign` inspection and verification were comparatively inexpensive
- cached repeat lookups were effectively instantaneous

The `spctl` check is used to obtain notarization information. Notarization is additional signature information and does not determine TapMap's verification status.

Conclusion:

- macOS startup cost was dominated by `spctl`
- the expensive operation provided notarization information rather than the primary verification result
- the existing AppInfo cache was effective after the initial lookup

### Linux

The dominant operation was:

`dpkg -V <package>`

Measured on Ubuntu:

- 44 connection records
- 3 unique executables
- Cold AppInfo enrichment: ~4.4–6.7 s
- `dpkg -V`: ~3.4–5.0 s, about 75–77% of cold AppInfo time
- Warm cached enrichment: effectively instantaneous

Secondary costs were:

- `dpkg -S <path>` for package ownership lookup
- `apt-cache policy <package>` for repository/origin lookup

`dpkg -V` verifies package integrity by checking files belonging to the package. Its cost can therefore increase with package size and file count.

Conclusion:

- Linux startup cost was dominated by `dpkg -V`
- package ownership and repository lookups added smaller secondary costs
- the existing AppInfo cache was effective after the initial lookup

Note: These Linux measurements were taken before progressive background verification was introduced, with the Linux implementation of that time. TapMap no longer runs `dpkg -V`, `dpkg -S`, or `apt-cache policy`. It reads the package database directly and compares only the executable with the checksum recorded by its installed package. See [Current Linux performance](#current-linux-performance) and [Application Information](application-information.md#package-checksum).

### Summary of measurement findings

The measurements confirmed that AppInfo processing accounted for the observed startup delay, with most of the time spent in a small number of operating-system-specific operations.

On all three platforms, cold AppInfo processing was dominated by specific operating-system verification operations:

- Windows: `FileSignatureInfo.GetFromFileStream()`
- macOS: `spctl`
- Linux: `dpkg -V` (no longer used)

The existing in-memory cache was highly effective, making repeated AppInfo lookups effectively free.

The performance problem was therefore primarily a cold-start problem caused by expensive operating-system-specific verification work.

---

## Approaches considered

Several approaches were considered for reducing the cold-start impact while preserving the existing AppInfo functionality and verification semantics.

### Keep the current behavior

Rejected. The startup delay significantly degrades the user experience. Existing users are accustomed to seeing network connections and map lines almost immediately, while new users may experience a long delay before TapMap shows its main functionality.

Leaving the behavior unchanged could make TapMap feel slow or unresponsive and reduce the value of the immediate visual feedback that is an important part of the application.

### Loading message or splash screen

Rejected as the primary solution. A loading message would explain the delay, and a splash screen could hide it, but neither would restore fast access to network data and the map.

### Pure lazy loading

Not preferred as the primary solution. Deferring AppInfo until the user requests it would improve startup time, but could move the full verification delay to the first AppInfo interaction.

### Progressive background verification

Application identity information that can be obtained quickly is collected immediately, while information that depends on the expensive platform verification operations is collected in the background and becomes available progressively.

This preserves useful AppInfo at startup while moving the operations responsible for most of the measured delay out of the startup path.

### Parallel verification

Potentially useful as a secondary optimization. Processing multiple applications concurrently could reduce total collection time, but would not by itself remove AppInfo verification from the startup-critical path and could increase CPU, disk, or subprocess load. The chosen approach uses limited parallelism with two background worker threads.

### Persistent AppInfo cache

Potentially useful later. Persisting AppInfo between TapMap runs could substantially reduce repeated cold-start work, but requires reliable invalidation when an executable, signature, or installed package changes.

### Remove or selectively skip expensive verification

Rejected. Skipping verification based on executable size, package size, or similar heuristics would make verification behavior inconsistent and could weaken the existing verification semantics.

---

## Chosen approach

TapMap uses progressive background verification.

Application names and other identity information that can be obtained without the expensive verification operation are collected synchronously. Verification and signature information is collected in the background.

`app_creator` can be resolved in either phase. When creator information is available from inexpensive platform metadata, it is returned immediately. When determining the creator depends on deferred signature inspection, it becomes available with the background verification result.

The fields populated by background verification are:

- `app_verification_status`
- `app_signature_state`
- `app_signature_state_details`
- `app_creator` when it was not resolved during the initial identity lookup

Background verification uses two worker threads. AppInfo tracks verification already in progress for each executable in each filesystem so that repeated lookups do not submit duplicate work.

Completed verification results are stored in the existing AppInfo cache. The normal polling flow reads resolved information from this cache and updates the retained UI cache and Significant Connections. This also allows AppInfo to be completed for an application whose connection is no longer present in the latest network snapshot but is still retained in the UI cache.

While verification information is pending, the UI represents it with a white status bullet and `Retrieving...`. If creator information is also still pending, it is shown as `Retrieving...` rather than `Unknown creator`. Once background verification completes, the resolved values replace the pending presentation on a subsequent poll.

Progressive background verification did not change the verification operations or their interpretation. It changed when the expensive work is performed and when its results become visible. Linux verification has since been changed separately; see [Application Information](application-information.md#linux).

### Platform guidance

The chosen approach is consistent with platform guidance for keeping applications responsive while performing time-consuming work.

Microsoft recommends keeping startup focused on the work required to make the application interactive, performing long-running work independently, and populating the user interface as data becomes available.

Apple similarly recommends keeping non-UI work off the main thread, performing it in the background, and updating the user interface when the required data is ready.

References:

- [Microsoft: Best practices for your WinUI app's startup performance](https://learn.microsoft.com/en-us/windows/apps/develop/performance/app-startup-performance)
- [Apple: Improving app responsiveness](https://developer.apple.com/documentation/xcode/improving-app-responsiveness)

---

## Current Linux performance

These measurements describe the current Linux implementation on one system. They show the order of magnitude and the effect of the AppInfo cache. Results on other systems depend on hardware, the size of the package database, and the applications in use.

### What runs when

On Linux, identity resolution runs synchronously during a poll, once for each combination of executable and filesystem not yet in the AppInfo cache:

- **Debian/Ubuntu packages**: TapMap searches the package database of the process's filesystem for the package that owns the executable, then reads the package's metadata and desktop entries. An executable that no package owns requires a search of the whole database.
- **Snap applications**: TapMap checks that the process runs the executable from a mounted Snap revision and requests the Snap's metadata from snapd.

Verification runs in two background worker threads, outside the synchronous polling path. It can still compete with polling for CPU and disk:

- **Debian/Ubuntu packages**: TapMap computes the executable's checksum. The time depends mainly on the size of the executable.
- **Snap applications**: TapMap requests the revision assertion from snapd.

Socket communication for each snapd request is limited to 1 second. If snapd cannot be reached or does not respond in time, TapMap does not contact it again for 60 seconds. In a test with a simulated snapd that accepted connections but never responded, the AppInfo lookups of the first simulated poll were delayed by about 1 second in total, and the remaining Snap lookups in that test did not contact snapd.

### Test system

| | |
|---|---|
| CPU | Intel Pentium 4415U, 2 cores, 4 threads |
| Memory | 7.6 GB |
| Storage | SATA SSD |
| Operating system | Ubuntu 24.04.4 LTS, kernel 7.0 |
| Package database | 1,875 packages with file lists (13.6 MB) |
| Software | TapMap development version (commit 5b47a44), Python 3.13, Docker 29.7 |

The system ran a normal desktop session, and the operating system's file cache was warm. Measured on 2026-12-01.

### Identity and verification per executable

TapMap 1.14.7 and a development version of TapMap 1.15.0 were measured with the same list of 112 executables. Each version ran three times in fresh processes, alternating between versions after one discarded warm-up run each.

For each executable, identity and then verification were measured one after the other in a single thread. The totals are sums of these sequential steps. They are not the elapsed time of background verification in TapMap, which uses two worker threads.

| Executables | Step | TapMap 1.14.7 | TapMap 1.15.0 development version |
|---|---|---|---|
| 105 owned by a Debian/Ubuntu package | Identity (median / 95th percentile) | 279 / 342 ms | 29 / 110 ms |
| | Verification (median / 95th percentile / maximum) | 311 / 612 / 4,982 ms | 31 / 128 / 610 ms |
| 4 not owned by any package | Identity (median) | 207 ms | 77 ms |
| 3 Snap executables | Identity (median) | 206 ms | 5 ms |
| | Verification (median) | not applicable | 8 ms |
| All 112 | Total identity time per run | 30.8–31.9 s | 4.6–5.8 s |
| | Total verification time per run | 47.9–48.6 s | 5.6–6.9 s |

TapMap 1.14.7 did not identify Snap applications and treated them as executables not owned by any package.

### AppInfo during polling

TapMap's polling loop was run from an empty AppInfo cache at the normal 5-second interval, three times for each configuration, with the connections present at the time.

- **AppInfo enrichment** is the time spent in AppInfo during a poll, mostly identity resolution.
- **Complete poll** includes collecting connections, AppInfo enrichment, and updating TapMap's state. GeoIP databases were not installed.
- **Verification complete** is when the last background verification finished, measured from the start of the first poll.

Completed verification results are added to TapMap's state during the next poll. They can therefore appear up to one poll interval after verification completes. When results became visible in the UI was not measured.

| | Native | Docker with the process information options |
|---|---|---|
| Identity lookups in the first poll | 4 | 10–11 |
| AppInfo enrichment, first poll | 248–297 ms | 1.59–1.81 s |
| Complete poll, first poll | 318–374 ms | 1.71–1.94 s |
| AppInfo enrichment, later polls | 0.2–0.4 ms | 0.4–1.2 ms |
| Complete poll, later polls | 66–150 ms | 159–190 ms |
| Background verifications | 3 | 7–8 |
| Verification complete | 0.8–0.9 s | 1.9–2.2 s |

The native workload included Visual Studio Code (Debian package), a command-line tool not owned by any package, and Firefox (Snap).

With a populated AppInfo cache, AppInfo added about 1 ms or less to a poll. The remaining poll time was mainly spent collecting connections.

The first poll took longer in Docker with the process information options. In the measured configuration, more executables were identified, including system services, and identity resolution took longer per executable. Which host processes and filesystems TapMap can access depends on the host and container configuration. These measurements were made before TapMap identified Snap applications in Docker, when Snap executables were looked up in the package database like other executables. TapMap now reads their information from the host's snapd. In Docker, each snapd request starts a short-lived helper process, which took about 50 ms on the test system. In three later runs on the same system, the first poll in this configuration took 1.41–1.43 seconds with 10 identity lookups, and later polls were unchanged.

After these measurements, TapMap began checking on every poll that each observed process runs the file at its executable path. In three further runs per configuration on the same system, this added about 1–3 ms of AppInfo time per poll with a populated cache, natively and in Docker with the process information options. The first poll and verification completion times were within the variation between runs.

In the default Docker configuration, TapMap cannot see host processes. Their connections reach AppInfo without an executable and are not looked up, so AppInfo only processes executables inside the TapMap container. This configuration was not measured separately.

### Windows and macOS

Windows and macOS were not measured again. Their verification operations are unchanged since the investigation above and now run in the background.
