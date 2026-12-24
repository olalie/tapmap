# Application Information

## Overview

TapMap observes established network connections on your computer and identifies the IP addresses and ports involved. When process information is available, TapMap also identifies the processes, process IDs (PIDs), and executables.

A summary of the applications using a service is shown when you hover over a service point on the map. Click the service point to see the location, network operators, connections, and applications involved.

<img src="../images/application_info.png" alt="Application information" width="700">

By default, **Technical details** are hidden. TapMap instead presents application information for general use, focusing on three questions:

- **What is the application name?**
- **Who created it?**
- **Can it be verified?**

## Application verification

TapMap does not determine whether an application is safe or malicious.

Instead, it uses information available from the operating system to verify the application or package and shows the result as a colored indicator:

<table>
  <tr>
    <td>🟢</td>
    <td><strong>Verified</strong>: Verification succeeded.</td>
  </tr>
  <tr>
    <td>🔴</td>
    <td><strong>Failed</strong>: Verification failed.</td>
  </tr>
  <tr>
    <td>🟡</td>
    <td><strong>Unknown or unavailable</strong>: Verification could not be completed.</td>
  </tr>
  <tr>
    <td>⚪</td>
    <td><strong>Retrieving...</strong>: Verification is in progress.</td>
  </tr>
</table>

A failed verification does not necessarily mean that an application is malicious, and an unknown status does not mean that it is unsafe.

In Significant Connections, verification that has not completed when TapMap stops is shown as Unknown after restart.

How applications are identified and verified differs between operating systems. The following sections describe how the application name, creator, and verification status are determined on Windows, macOS, and Linux, including the fallback mechanisms used when the preferred information is unavailable.

## Technical details

**Technical details (T)** switches between simplified and technical views in map tooltips, map detail windows, and Unmapped public services. Turn it on or off from the main menu, directly above **Exit (X)**, or press **T**.

If a detail window or Unmapped public services is already open, close and reopen it to see the change. LAN/LOCAL services and Open ports are unaffected by this setting.

The technical view displays additional network and process information, including:

- IP addresses, ports, and protocols
- Process names and process IDs (PIDs)
- Executable paths

Process names, PIDs, and executable paths are shown when process information is available.

Long executable paths are shortened. Hovering over an executable path shows the full path.

In desktop installations, executable paths in TapMap's own filesystem are clickable and open the file location with the executable selected. Paths in other or unavailable filesystems, and all executable paths in Docker, are not clickable.

## Windows

On Windows, TapMap uses `psutil` to identify the process and executable behind a network connection.

It then uses Windows VERSIONINFO, Microsoft Security Extensions, and WinVerifyTrust to determine the application name, creator, and verification status.

### Application name

TapMap starts with the executable path reported by `psutil` and reads the executable's Windows VERSIONINFO resource.

```text
             psutil
                │
        executable path
                │
                ▼
       Windows version.dll
                │
           VERSIONINFO
                │
           ProductName
                │
        useful product name?
           │          │
          yes         no
           │          │
           ▼          ▼
      ProductName   FileDescription
          NAME          available?
                    │          │
                   yes         no
                    │          │
                    ▼          ▼
             FileDescription  executable name
                   NAME           NAME
```

The preferred application name is `ProductName` from the executable's VERSIONINFO resource.

Generic Windows operating system product names, such as `Microsoft Windows Operating System`, are not used as the application name. In that case, or if `ProductName` is unavailable, TapMap uses `FileDescription`. If neither is available, the executable filename is used.

### Creator

TapMap first uses `CompanyName` from the executable's Windows VERSIONINFO resource to identify the creator.

If `CompanyName` is unavailable, TapMap uses the publisher from the application's signing certificate.

```text
        executable path
               │
               ▼
      Windows version.dll
               │
          VERSIONINFO
               │
          CompanyName
               │
          available?
          │          │
         yes         no
          │          │
          ▼          ▼
    CompanyName    Microsoft Security
      CREATOR        Extensions
                         │
                  signing certificate
                         │
                     Publisher
                         │
                     available?
                    │          │
                   yes         no
                    │          │
                    ▼          ▼
                Publisher    Unknown
                 CREATOR     CREATOR
```

`CompanyName` is preferred because it normally identifies the software vendor. If it is unavailable, the publisher from the signing certificate is used as a fallback.

Signature information is normally obtained through Microsoft Security Extensions. If it reports the executable as unsigned, TapMap also checks the file with Windows `WinVerifyTrust`. If Windows verifies the file, the publisher obtained through `WinVerifyTrust` is used as the creator fallback.

The publisher does not always identify the application creator directly. For example, some Windows components or drivers may be signed by Microsoft even when the software was created by another company.

### Verification status

On Windows, TapMap uses Windows code-signing information to determine the color shown for an application.

TapMap first checks the executable using `Microsoft.Security.Extensions.FileSignatureInfo`. This supports both embedded Authenticode signatures and catalog signatures used by many Windows system files.

```text
        executable path
               │
               ▼
 Microsoft.Security.Extensions
      FileSignatureInfo
               │
    GetFromFileStream()
               │
        result obtained?
          │          │
         no         yes
          │          │
          ▼          ▼
         🟡     SignatureState
                     │
       ┌─────────────┼─────────────┬─────────────┐
       │             │             │             │
SignedAndTrusted  Unsigned  SignedAndNotTrusted Invalid
       │             │             │             │
       ▼             ▼             ▼             ▼
      🟢       WinVerifyTrust      🔴            🔴
                (wintrust.dll)
                     │
                  trusted?
                  │      │
                 yes     no
                  │      │
                  ▼      ▼
                 🟢      🔴
```

<table>
  <tr>
    <td>🟢</td>
    <td>Windows verifies the executable as signed and trusted, either through Microsoft Security Extensions or through the WinVerifyTrust fallback.</td>
  </tr>
  <tr>
    <td>🔴</td>
    <td>A signature result was obtained, but verification failed.</td>
  </tr>
  <tr>
    <td>🟡</td>
    <td>TapMap could not obtain a signature result.</td>
  </tr>
</table>

`WinVerifyTrust` is used only as a fallback when Microsoft Security Extensions reports the executable as unsigned. This handles some files that Windows trusts but that Microsoft Security Extensions does not recognize as signed and trusted.

The color indicates the result of Windows code-signing verification. It does not indicate whether an application is safe or malicious.

## macOS

On macOS, TapMap uses `lsof` and `ps` to identify the process and executable behind a network connection.

It then uses application bundle information and macOS code-signing tools to determine the application name, creator, and verification status.

### Application name

TapMap locates the enclosing `.app` bundle for the executable and reads its `Info.plist`.

```text
        executable path
               │
               ▼
        enclosing .app
               │
               ▼
           Info.plist
               │
      CFBundleDisplayName
               │
          available?
          │          │
         yes         no
          │          │
          ▼          ▼
 CFBundleDisplayName  CFBundleName
        NAME           available?
                       │       │
                      yes      no
                       │       │
                       ▼       ▼
                CFBundleName  executable name
                     NAME          NAME
```

The preferred application name is `CFBundleDisplayName` from the application's `Info.plist`.

If `CFBundleDisplayName` is unavailable, TapMap uses `CFBundleName`. If neither is available, or the executable is not contained in an application bundle, the executable filename is used.

### Creator

For a signed Mach-O executable, TapMap uses the signing authority reported by `codesign` to identify the creator.

```text
        executable path
               │
               ▼
          codesign -dvv
               │
        signing authority
               │
           Publisher
               │
          available?
          │          │
         yes         no
          │          │
          ▼          ▼
      Publisher    Unknown
       CREATOR     CREATOR
```

For Developer-signed applications, TapMap extracts the publisher name from the signing authority. Apple system software is identified as created by Apple.

If a publisher cannot be determined from the signature, the creator is shown as unknown.

The publisher does not necessarily identify the application creator directly. It identifies the entity represented by the code-signing information.

### Verification status

TapMap first checks whether the executable is a Mach-O executable. Mach-O executables are inspected using `codesign`.

```text
        executable path
               │
               ▼
            Mach-O?
          │          │
         no         yes
          │          │
          ▼          ▼
         🟡     codesign -dvv
                     │
               signature found?
                  │       │
                 no      yes
                  │       │
                  ▼       ▼
                 🔴   codesign --verify
                           │
                      valid?
                     │      │
                    no     yes
                     │      │
                     ▼      ▼
                    🔴   signing authority
                              │
                ┌─────────────┼─────────────┐
                │             │             │
          Apple system   App Store     Developer signed
                │             │             │
                ▼             ▼             ▼
               🟢            🟢            🟢
```

<table>
  <tr>
    <td>🟢</td>
    <td>The executable has a valid Apple system, App Store, or Developer code signature.</td>
  </tr>
  <tr>
    <td>🔴</td>
    <td>The executable is unsigned, ad hoc signed, or its signature verification failed.</td>
  </tr>
  <tr>
    <td>🟡</td>
    <td>Verification could not be completed or does not apply to the executable.</td>
  </tr>
</table>

For Developer-signed executables, TapMap also uses `spctl` to check whether macOS reports the software as notarized. A confirmed notarization is recorded as additional signature information and does not change the verification status.

The color indicates the result of code-signature verification. It does not indicate whether an application is safe or malicious.

## Linux

On Linux, TapMap uses `psutil` to identify the process and executable behind a network connection. It then uses information from the Debian/Ubuntu package system to determine the application name, creator, and verification status. For Snap applications, TapMap uses information from snapd instead, as described in [Snap applications](#snap-applications).

TapMap uses the package database (`/var/lib/dpkg`) of the filesystem the process runs in, when accessible. Application identification and verification depend on the available process information, package metadata, and executable files.

For Docker, see [Docker](docker.md#application-information).

Linux does not provide the same application verification model as Windows or macOS. The Debian/Ubuntu package system does not provide per-executable code-signing information comparable to Windows or macOS. The verification status is therefore based on the checksum recorded by the installed package, as described below.

### Application name

TapMap starts with the executable path reported by `psutil` and tries to identify the installed package that owns it.

```text
             psutil
                │
        executable path
                │
            real path
                │
                ▼
       package file lists
                │
          package found?
           │          │
          no         yes
           │          │
           ▼          ▼
   executable name   package file list
         NAME                │
                             ▼
                      .desktop file(s)
                             │
                      [Desktop Entry]
                          Name=
                             │
                  exactly one visible
                    desktop name?
                      │          │
                     yes         no
                      │          │
                      ▼          ▼
                desktop Name   package name
                    NAME          NAME
```

The preferred application name is the `Name=` from one unambiguous, visible `.desktop` entry. If that cannot be determined, TapMap uses the package name. If the executable does not belong to an installed package, the executable filename is used.

### Creator

TapMap uses package metadata to identify the creator when the executable belongs to an installed package.

```text
        executable path
               │
           real path
               │
               ▼
      package file lists
               │
         package found?
          │          │
         no         yes
          │          │
          ▼          ▼
       Unknown    package status
       CREATOR         │
                       ▼
                   Maintainer
                       │
              Ubuntu distribution
                 maintainer?
                 │          │
                yes         no
                 │          │
                 ▼          ▼
              Unknown    Maintainer
              CREATOR     CREATOR
```

TapMap does not use generic Ubuntu package maintainers as the application creator, because they identify the distribution package maintainer rather than necessarily the creator of the application.

If no package owns the executable, the `Maintainer` field cannot be obtained, or the maintainer is a generic Ubuntu distribution maintainer, the creator is shown as **Unknown**.

### Package checksum

Installed Debian/Ubuntu packages can provide recorded MD5 checksums for their files. TapMap compares the executable with the checksum recorded for it by the installed package.

```text
        executable path
               │
           real path
               │
               ▼
      package file lists
               │
    package owns executable?
          │          │
     no or not      yes
     determined      │
          │          │
          ▼          ▼
         🟡     package installed and
                checksum recorded
                for the executable?
                  │          │
                 no         yes
                  │          │
                  ▼          ▼
                 🟡     executable readable?
                          │          │
                         no         yes
                          │          │
                          ▼          ▼
                         🟡     executable matches
                               the recorded checksum?
                                  │          │
                                 no         yes
                                  │          │
                                  ▼          ▼
                                 🔴          🟢
```
<table>
  <tr>
    <td>🟢</td>
    <td>The executable matches the checksum recorded by the installed package.</td>
  </tr>
  <tr>
    <td>🔴</td>
    <td>The executable does not match the checksum recorded by the installed package.</td>
  </tr>
  <tr>
    <td>🟡</td>
    <td>TapMap cannot compare the executable with a recorded checksum. The executable does not belong to an installed package, its package cannot be determined reliably, the package is not completely installed or records no valid checksum for it, or the executable cannot be read.</td>
  </tr>
</table>

A mismatch can also occur briefly while a package is being upgraded.

A matching checksum indicates that the executable matches the checksum recorded by the installed package. It does not authenticate the publisher and does not show where the package was obtained. MD5 detects changes to the file, but does not protect against deliberate manipulation by someone with administrative access.

The colors do not indicate whether an application is safe or malicious. For example, software installed outside the Debian/Ubuntu package system may be legitimate but will normally be shown in yellow.

### Snap applications

TapMap identifies executables that belong to a Snap revision. The executable must be located in `/snap/<name>/<revision>/`, that directory must be a read-only Snap image mounted by the system, and the process must run the executable from that image. TapMap uses the revision the process is running, which may differ from the currently installed revision.

TapMap reads the Snap's information from snapd through its local socket. It does not contact the Snap Store.

- **Application name**: the Snap's title, name, or instance name, in that order of preference.
- **Creator**: the Snap's publisher when the running revision has a matching Snap Store assertion issued to that publisher. Otherwise, Unknown.

```text
        executable path
               │
               ▼
     mounted Snap revision?
          │          │
         no         yes
          │          │
          ▼          ▼
     Debian/Ubuntu   snapd information
     package system    available?
                      │          │
                     no         yes
                      │          │
                      ▼          ▼
                     🟡     installed from
                           the Snap Store?
                           │          │
                          no         yes
                           │          │
                           ▼          ▼
                          🟡     snapd holds the Snap Store
                                revision assertion for the
                                running revision, issued
                                to the publisher?
                                  │          │
                                 no         yes
                                  │          │
                                  ▼          ▼
                                 🟡     publisher verified
                                        by the Snap Store?
                                          │          │
                                         no         yes
                                          │          │
                                          ▼          ▼
                                         🟡          🟢
```

<table>
  <tr>
    <td>🟢</td>
    <td>snapd holds the Snap Store revision assertion for the running revision, the assertion was issued to the Snap's publisher, and the Snap Store has verified the publisher's identity.</td>
  </tr>
  <tr>
    <td>🟡</td>
    <td>snapd information is unavailable, the revision was installed locally rather than from the Snap Store, no matching revision assertion is available, or the publisher is not verified by the Snap Store. Publishers that are not verified, including those marked with a star in the Snap Store, are shown as the creator when the revision assertion matches the publisher.</td>
  </tr>
</table>

TapMap does not check the contents of the Snap itself. It relies on the checks snapd performs when it installs a revision, and only reads the results that snapd provides. TapMap never shows a Snap application as Failed.

A verified publisher means that the Snap Store has verified the publisher's identity. It does not mean that the Snap Store has reviewed the application or that the application is safe.

If snapd information is unavailable when TapMap first identifies a Snap application, the application is shown under its Snap instance name with Unknown verification status. This result may remain cached for the rest of the TapMap session.

In Docker, TapMap identifies Snap applications on the host when the process information options are used. See [Docker](docker.md#application-information).

## Unknown applications

TapMap cannot always identify the application behind a network connection.

This can occur when:

- Process information is unavailable.
- The application is not installed through the operating system's package system.
- Publisher, package, bundle, or signature information is unavailable.
- The process has already exited before TapMap observes it.
- On Linux, the process runs an executable that has since been replaced or removed, for example by a package upgrade. This lasts until the application is restarted.

An unknown application or yellow verification status should therefore not by itself be interpreted as suspicious.

## Limitations

Application information depends on information made available by the operating system.

When process information is available, a network connection is attributed to the operating system process holding it. If an application uses a separate helper, runtime, or interpreter for the connection, such as Python, Node.js, or Bun, TapMap may identify that process rather than the application that launched it.

TapMap does not maintain its own database of verified applications and does not decide whether software is safe or malicious.

The displayed verification status is based on information from the operating system and package systems and should be considered together with the other application information shown by TapMap.
