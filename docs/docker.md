# Docker

TapMap supports running in Docker on Linux hosts.

Docker support is intended for users who want to monitor network activity on a Linux system without installing TapMap directly on the host.

Docker Desktop on Windows and macOS is not supported.

## Run from Docker Hub


The published Docker image supports:

- AMD64 (x86_64)
- ARM64

Create a local data directory:

```bash
mkdir -p ~/tapmap-data
```

Start TapMap:

```bash
docker run --rm --name tapmap \
  --network host \
  -v ~/tapmap-data:/data \
  -e TAPMAP_IN_DOCKER=1 \
  olalie/tapmap:latest
```

The mounted host directory is used as the container data directory (`/data`).

If `/data` contains no valid GeoIP database pair, TapMap installs DB-IP Lite when the container starts. See [GeoIP databases](#geoip-databases).

Open:

```text
http://127.0.0.1:8050
```

## Docker Compose

Example `compose.yml` using the published image:

```yaml
services:
  tapmap:
    image: olalie/tapmap:latest
    container_name: tapmap
    network_mode: host
    environment:
      TAPMAP_IN_DOCKER: "1"
      TZ: Europe/Oslo
    volumes:
      - ~/tapmap-data:/data
    restart: unless-stopped
```

Start TapMap in the background:

```bash
docker compose up -d
```

`TZ` is optional. See [Time zone](#time-zone).

## Access from another machine

By default, TapMap listens on:

```text
0.0.0.0
```

when running in Docker.

If the host machine has IP address:

```text
192.168.1.50
```

TapMap can be accessed from another machine using:

```text
http://192.168.1.50:8050
```

The web interface has no authentication. Anyone who can reach the port can see your network connections and use TapMap. Use firewall rules to limit access to trusted devices.

To allow access only from the host itself, add:

```bash
-e TAPMAP_HOST=127.0.0.1
```

See [TAPMAP_HOST](environment-variables.md#tapmap_host) for details.

## Environment variables

TapMap supports runtime configuration through environment variables.

A common example is changing the default port:

```bash
-e TAPMAP_PORT=8060
```

See [Environment Variables](environment-variables.md) for details.

## Time zone

Docker containers use UTC by default. Set `TZ` to use local time:

```bash
-e TZ=Europe/Oslo
```

The time zone applies to timestamps in `tapmap.log`, Significant Connections and MQTT messages, and to the day boundaries used by Insights and the Daily Activity Report.

Timestamps shown by `docker logs -t` are always in UTC.

## Logs

TapMap writes log messages to the container log without timestamps:

```bash
docker logs tapmap
```

Use `docker logs -t tapmap` to include the timestamps recorded by Docker.

Log messages are written to stderr. Notifications are written to stdout (see [Notifications](#notifications)).

TapMap also writes `tapmap.log` to the data directory, with timestamps in the container's time zone.

## Notifications

Desktop notifications are not available in Docker. Instead, TapMap writes notifications for new Significant Connections to the container log, one line per notification:

```text
TAPMAP NOTIFICATION: New country: Unknown application — Germany
```

If the application name is unavailable, the notification shows "Unknown application".

To show only notifications:

```bash
docker logs -f tapmap 2>/dev/null | grep "TAPMAP NOTIFICATION:"
```

Notifications are enabled by default. Use **Notifications (N)** in the **INSIGHTS** menu to turn them on or off. The setting is stored in the data directory and kept across restarts.

By default, notifications start after 7 active Insights days. Set `TAPMAP_NOTIFICATION_LEARNING_DAYS` to change the learning period. See [TAPMAP_NOTIFICATION_LEARNING_DAYS](environment-variables.md#tapmap_notification_learning_days).

Open **Significant Connections** in TapMap to view the details of each event.

**Notifications (N)** does not affect MQTT notifications.

## MQTT

MQTT can be used to receive notifications for new Significant Connections on another system.

To configure MQTT, run the configuration wizard with the same data directory mounted to `/data`:

```bash
docker run --rm -it \
  --network host \
  -v ~/tapmap-data:/data \
  -e TAPMAP_IN_DOCKER=1 \
  olalie/tapmap:latest \
  --configure-mqtt
```

With Docker Compose:

```bash
docker compose run --rm tapmap --configure-mqtt
```

Restart the TapMap container to apply the new configuration.

The MQTT configuration is stored in `/data/mqtt.json` and persists in the mounted host directory.

Unlike desktop installations, Docker stores MQTT credentials in `mqtt.json`. The file is created with permissions `0600`.

The broker must be specified by IPv4 or IPv6 address. Hostnames, including `localhost`, are not supported.

See [MQTT](mqtt.md) for MQTT configuration and notification behavior.

## Network visibility

TapMap monitors connections visible in the host network namespace. Connections in isolated container networks are not included.

## Process information

Network visualization does not require process identification.

In the default configuration, the container has its own process namespace. TapMap cannot see host processes, so their connections are shown without process names. Process information is available only for processes inside the TapMap container.

Process names for host processes require access to the host PID namespace and additional permissions.

On Ubuntu with the default Docker AppArmor profile (`docker-default`), `SYS_PTRACE` alone was not sufficient.

In this setup, process names became available with:

```bash
--pid host
--cap-add=SYS_PTRACE
--security-opt apparmor=unconfined
```

For example:

```bash
docker run --rm --name tapmap \
  --network host \
  --pid host \
  --cap-add=SYS_PTRACE \
  --security-opt apparmor=unconfined \
  -v ~/tapmap-data:/data \
  -e TAPMAP_IN_DOCKER=1 \
  olalie/tapmap:latest
```

TapMap must run as root in the container, which is the default for the published image.

Behavior may vary across systems.

### Security

These options significantly reduce isolation between the container and the host. Treat this configuration as granting root-level access to the host. Use it only on systems you control.

For Snap applications, TapMap establishes a connection to the host's snapd using a short-lived helper process running as the unprivileged user `nobody`. TapMap sends read-only requests over this connection, which snapd treats as coming from an unprivileged user. On a standard Ubuntu host, snapd requires administrator authentication for administrative operations such as installing or removing snaps. The host's snapd and polkit configuration can differ.

### Application information

Application information requires process information. In the default configuration, it is available only for processes inside the TapMap container.

With the process information options above, TapMap can identify and verify host applications using the host's package database and executable files, as when TapMap runs directly on the host. For Snap applications, TapMap reads the information from the host's snapd. See [Application Information](application-information.md#linux).

## Updating the Docker image

Docker does not automatically download newer versions of an existing image.

To update:

```bash
docker pull olalie/tapmap:latest
```

or start the container with:

```bash
docker run --pull always ...
```

With Docker Compose:

```bash
docker compose pull
docker compose up -d
```

## Building a Docker image from source

For advanced users, a Docker image can be built directly from the repository.

Build and start TapMap using the provided Docker Compose configuration:

```bash
docker compose -f compose-linux.yml up --build
```

The Compose configuration stores data in `docker-data` in the repository directory.

Alternatively, build the image:

```bash
docker build -t tapmap .
```

and use `tapmap` instead of `olalie/tapmap:latest` in the `docker run` examples.

## GeoIP databases

TapMap requires GeoIP databases to display locations on the map.

GeoIP databases are stored in the directory mounted to `/data`.

For example:

```bash
-v ~/tapmap-data:/data
```

stores the databases in:

```text
~/tapmap-data
```

on the host system.

If `/data` contains no valid database pair, TapMap installs DB-IP Lite when the container starts, before it starts collecting connections. `/data` must be writable. The container log shows the result:

```text
GeoDB operation install_dbip started
GeoDB operation install_dbip finished: Database installation completed
```

If the installation fails, TapMap runs without geolocation. Open the web interface and click **Retry installation** in GeoIP Database Management, or install the databases manually. If `/data` already contains a valid database pair, nothing is downloaded.

For installation, updates, manual installation, and provider switching, see [GeoIP Database Management](geodb-management.md).

## Troubleshooting

### No map locations

Verify that supported GeoIP databases are installed and detected. Check the container log for the result of the automatic installation.

See [GeoIP Database Management](geodb-management.md).

### Cannot access TapMap from another machine

Verify:

- The host machine is reachable on the network.
- Port 8050 is not blocked by a firewall.
- The correct host IP address is being used.
- `TAPMAP_HOST` is not set to `127.0.0.1`.
