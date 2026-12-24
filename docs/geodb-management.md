# GeoIP Database Management

## Overview

TapMap requires GeoIP databases to display geographic locations on the map.

TapMap supports:

- DB-IP Lite (no account required)
- MaxMind GeoLite2 (requires a free MaxMind account, Account ID, and License Key)

For MaxMind GeoLite2, see [MaxMind credentials](#maxmind-credentials).

TapMap uses one complete pair of databases (City and ASN) from one provider. If valid database pairs from both providers are present, TapMap uses MaxMind GeoLite2.

## First start

On startup, TapMap checks the application data folder for a valid database pair.

If a valid pair is found, TapMap uses it. Nothing is downloaded.

If no valid pair is found, for example because a file is missing or damaged, TapMap installs DB-IP Lite automatically before it starts collecting connections. GeoIP Database Management opens and shows **Installing DB-IP Lite…** while the databases are downloaded. You can close the window without interrupting the installation. When the installation is complete, the window closes and the map shows your connections.

<img src="../images/geodb-install.png" alt="GeoIP Database installation dialog" width="700">

If the installation fails, for example because there is no internet access, GeoIP Database Management shows the error in red. TapMap runs without geolocation until databases are installed. You can:

- Click **Retry installation**.
- Install MaxMind GeoLite2 instead.
- Install the databases manually.

If no valid pair is found at the next start, TapMap tries the automatic installation again.

## Manual installation

If you prefer not to install databases through GeoIP Database Management, you can install them manually.

To prevent the automatic download of DB-IP Lite, copy the databases into the data folder before you start TapMap. The data folder is:

- Windows: `%APPDATA%\TapMap`
- macOS: `~/Library/Application Support/TapMap`
- Linux: `~/.local/share/TapMap`, or `$XDG_DATA_HOME/TapMap` if `XDG_DATA_HOME` is set

In Docker, the data folder is the host directory mounted to `/data`. To use another folder, set `TAPMAP_DATA_DIR` (see [Environment Variables](environment-variables.md)).

#### Download the databases

##### DB-IP Lite

Download:

- DB-IP City Lite
- DB-IP ASN Lite

[https://db-ip.com/db/lite.php](https://db-ip.com/db/lite.php)

DB-IP distributes the databases as compressed `.gz` files.

Examples:

```text
dbip-city-lite-2026-06.mmdb.gz
dbip-asn-lite-2026-06.mmdb.gz
```

Extract the files before copying them to the database folder.

After extraction, rename the files to:

```text
DBIP-City.mmdb
DBIP-ASN.mmdb
```

##### MaxMind GeoLite2

Download:

- GeoLite2 City (GeoIP2 Binary / .mmdb)
- GeoLite2 ASN (GeoIP2 Binary / .mmdb)

[https://dev.maxmind.com/geoip/geolite2-free-geolocation-data](https://dev.maxmind.com/geoip/geolite2-free-geolocation-data)

Do not download the CSV versions.

MaxMind distributes the databases as compressed archives. Extract the archives before copying the `.mmdb` files into the database folder.

Required filenames:

```text
GeoLite2-City.mmdb
GeoLite2-ASN.mmdb
```

#### Install the databases

1. Click **Open data folder**, or open the data folder listed above.
2. Copy both database files of one provider into the data folder.
3. If TapMap is running, click **Recheck databases**.

TapMap detects the databases and updates its database status.

A restart is not normally required.

## Opening GeoIP Database Management

Open GeoIP Database Management from the Tools menu or press **G**. When the database age warning is shown, you can also click the warning icon in the status line.

<img src="../images/geodb-menu.png" alt="GeoIP Database Management menu" width="220">

GeoIP Database Management can be used to:

- Install databases
- Switch provider
- Update databases
- Recheck database status
- Open the database folder

When databases are installed, the active provider is marked **Active** and shows the date of the installed databases.

## Updating databases

#### Database age warning

When the City or ASN database in use is more than 30 days old, a yellow warning icon appears before **IP Geolocation by** in the status line. Its tooltip, and GeoIP Database Management, show **GeoIP databases are more than 30 days old.** Click the icon, or press Enter or Space while it has focus, to open GeoIP Database Management.

TapMap determines the age from the build date stored in the open database files. It does not contact the provider. The warning does not mean that a newer version is available; click **Update databases** to check. The warning disappears when the databases in use are no longer more than 30 days old.

#### Updating from GeoIP Database Management

TapMap does not check for updates automatically.

1. Open GeoIP Database Management.
2. Click **Update databases**.

TapMap checks for newer versions of the active provider's databases and installs them when available. If the databases are current, the status shows **Databases are already up to date**.

With MaxMind GeoLite2, **Update databases** uses the stored credentials. To use new credentials, enter them under **Change credentials** before you click **Update databases**.

#### Manual updates

If you update database files manually, replace the existing files in the database folder with newer versions.

On some systems, database files may be locked while TapMap is running.

If existing database files cannot be replaced:

1. Close TapMap.
2. Replace the database files.
3. Start TapMap again.

If the new databases are not detected immediately, click **Recheck databases**.

## Rechecking databases

Use **Recheck databases** to:

- Detect manually added database files
- Refresh database status information

Recheck is primarily intended for manual database installation and troubleshooting.

## Switching provider

To switch provider:

1. Open **GeoIP Database Management**.
2. Click **Switch to MaxMind GeoLite2** or **Switch to DB-IP Lite**.

TapMap downloads the new provider's databases if a valid pair is not already available. Once the new databases are active, the previous provider's files are removed. If the switch fails, TapMap continues to use the previous provider.

When you switch to DB-IP Lite, stored MaxMind credentials are kept. You can switch back to MaxMind GeoLite2 without entering them again.

Locations already shown on the map are kept until they are removed by cache retention, **Clear cache**, or a restart. Use **Clear cache** to show only locations from the new provider.

## MaxMind credentials

MaxMind GeoLite2 requires an Account ID and a License Key. Use the links in the MaxMind GeoLite2 section of GeoIP Database Management to create a free account and a License Key.

TapMap validates and stores new credentials when you install, switch to, or update MaxMind GeoLite2.

When credentials are stored, the fields are hidden under **Change credentials**, and the stored values are not shown. To use the stored credentials, leave the fields empty.

To replace the stored credentials, open **Change credentials**, enter the new values, and click **Install MaxMind GeoLite2**, **Switch to MaxMind GeoLite2**, or **Update databases**. If MaxMind rejects the new credentials, **Change credentials** opens and the stored credentials are kept.

## Credential storage

On desktop installations, MaxMind credentials are stored securely in the operating system keyring.

In Docker, credentials are stored in the Docker data directory for future updates.

Credentials are not stored in TapMap configuration files.

Desktop installations use:

```text
Service: tapmap_geolite2

Username: account_id
Username: license_key
```

Some Linux desktops have no keyring available. TapMap then cannot store MaxMind credentials. Use DB-IP Lite instead.

## Docker

When running in Docker, the database folder is mapped from the host to `/data` inside the container.

If `/data` contains no valid database pair, TapMap installs DB-IP Lite when the container starts. See [Docker](docker.md).

See Environment Variables for Docker-specific configuration options.

## Troubleshooting

#### Missing geolocation

If services appear under **Unmapped public services (missing geolocation)**, open **GeoIP Database Management** and verify that a GeoIP provider is installed and active.

If no databases are installed, click **Install DB-IP Lite** or **Retry installation**, or install the databases manually.

Services are removed from the Unmapped list when they appear on the map. After database installation, this happens when the services are observed again and geolocation is available. Services that are not observed again stay in the list until cache retention removes them, **Clear cache** is used, or TapMap is restarted.

#### Databases not detected

Click **Recheck databases** to detect manually installed databases.

If database files were copied manually while TapMap was not running, restart TapMap.

#### Databases could not be loaded

If GeoIP Database Management shows **Databases could not be loaded. Recheck databases.**, click **Recheck databases**. **Update databases** is disabled until the databases are loaded.

#### Installation or update failed

Verify that:

- Internet access is available.
- MaxMind credentials are valid (MaxMind only).
- The database folder is writable.

Review the status message shown in **GeoIP Database Management** for additional details.

If the automatic installation at startup failed, click **Retry installation** when internet access is available.

**Invalid MaxMind credentials.** means that MaxMind rejected the Account ID or License Key. Enter the correct values under **Change credentials**.

**Unable to store MaxMind credentials** or **Unable to read stored MaxMind credentials** means that TapMap could not use the operating system keyring. See [Credential storage](#credential-storage).

## Limitations

Locations are based on IP geolocation data and are approximate. TapMap uses the coordinates returned by the installed GeoIP database for the remote IP address and does not independently determine or verify the physical location of the network endpoint.

For some network infrastructure, including anycast services, CDNs, proxies, and VPNs, the displayed location may therefore differ from the physical location of the endpoint handling the connection.
