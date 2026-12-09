"""Shared per-service entry identity and application/process bookkeeping.

Used by both ConnectionState (mapped) and UnmappedState (unmapped). Every
function here operates purely on the {ApplicationKey: {app_*, exe,
processes, proc_pids}} "applications" sub-dict convention, with no
dependency on which kind of service entry it is attached to.
"""

from __future__ import annotations

from typing import Any

UNKNOWN_APP_KEY = "__unknown_application__"

# (filesystem key, exe path); (None, UNKNOWN_APP_KEY) when no exe path is known.
ApplicationKey = tuple[str | None, str]


def service_key(ip: str, port: int) -> str:
    """Return the identity key for a service entry."""
    return f"{ip}|{port}"


def merge_protocol(entry: dict[str, Any], proto: str) -> None:
    """Add a protocol if not already present, keeping the protocols sorted."""
    protocols = entry["protocols"]
    if proto not in protocols:
        protocols.append(proto)
        protocols.sort()


def format_protocols(entry: dict[str, Any]) -> str:
    """Format the observed protocols."""
    return ", ".join(entry["protocols"])


def new_application(exe: str | None, filesystem_key: str | None) -> dict[str, Any]:
    """Return a new, empty application record for one executable path in one filesystem."""
    return {
        "app_filesystem_key": filesystem_key,
        "app_name": None,
        "app_creator": None,
        "app_verification_status": None,
        "app_signature_state": None,
        "app_signature_state_details": None,
        "exe": exe,
        "processes": [],
        "proc_pids": {},
    }


def application_sort_key(app: dict[str, Any]) -> tuple[str, str, str]:
    """Return a display sort key ordered by application name, executable path and filesystem."""
    name = app.get("app_name")
    exe = app.get("exe")
    filesystem_key = app.get("app_filesystem_key")
    return (
        name.lower() if isinstance(name, str) else "",
        exe if isinstance(exe, str) and exe else UNKNOWN_APP_KEY,
        filesystem_key if isinstance(filesystem_key, str) else "",
    )


def merge_missing_attrs(
    entry: dict[str, Any],
    candidate: dict[str, Any],
    *,
    attrs: tuple[str, ...],
) -> None:
    """Fill attrs on entry from candidate, but only where entry's value is still None."""
    for attr in attrs:
        if entry.get(attr) is None and candidate.get(attr) is not None:
            entry[attr] = candidate.get(attr)


def merge_application(
    entry: dict[str, Any],
    *,
    exe: str | None,
    candidate: dict[str, Any],
    process_name: str,
    pid: int | None,
) -> None:
    """Merge one candidate's application metadata into its bucket.

    Buckets are keyed by (app_filesystem_key, exe), so the same exe path in
    different filesystems stays separate. Candidates with no resolvable exe
    path share (None, UNKNOWN_APP_KEY), since no reliable identity exists to
    key them individually.
    """
    applications = entry.get("applications")
    apps: dict[ApplicationKey, Any] = applications if isinstance(applications, dict) else {}
    entry["applications"] = apps

    filesystem_key = candidate.get("app_filesystem_key") if exe else None
    app_key: ApplicationKey = (filesystem_key, exe) if exe else (None, UNKNOWN_APP_KEY)
    app = apps.get(app_key)
    if not isinstance(app, dict):
        app = new_application(exe, filesystem_key)
        apps[app_key] = app

    merge_missing_attrs(
        app,
        candidate,
        attrs=(
            "app_name",
            "app_creator",
            "app_verification_status",
            "app_signature_state",
            "app_signature_state_details",
        ),
    )

    if process_name:
        merge_process(app, process_name=process_name, pid=pid)


def merge_process(record: dict[str, Any], *, process_name: str, pid: int | None) -> None:
    """Accumulate one process name and its PID into an application record."""
    processes = record.get("processes")
    proc_list = processes if isinstance(processes, list) else []
    proc_set = {p.strip() for p in proc_list if isinstance(p, str) and p.strip()}
    proc_set.add(process_name)
    record["processes"] = sorted(proc_set, key=str.lower)

    proc_pids = record.get("proc_pids")
    proc_pids_map: dict[str, list[int]] = proc_pids if isinstance(proc_pids, dict) else {}
    record["proc_pids"] = proc_pids_map

    if pid is None:
        return

    existing = proc_pids_map.get(process_name)
    existing_list = existing if isinstance(existing, list) else []
    pid_set = {int(x) for x in existing_list if isinstance(x, int) and x > 0}
    pid_set.add(pid)
    proc_pids_map[process_name] = sorted(pid_set)


def pending_application_keys(cache: dict[str, Any]) -> set[ApplicationKey]:
    """Return the application keys of cached applications awaiting verification.

    Scans the accumulated cache, not the current snapshot, so retained
    applications whose connection has vanished are still included.
    Excludes the synthetic unknown-application bucket and applications
    already resolved.
    """
    pending: set[ApplicationKey] = set()
    for entry in cache.values():
        if not isinstance(entry, dict):
            continue
        applications = entry.get("applications")
        if not isinstance(applications, dict):
            continue
        for app in applications.values():
            if not isinstance(app, dict):
                continue
            exe = app.get("exe")
            if not isinstance(exe, str) or not exe:
                continue
            if app.get("app_verification_status") is None:
                pending.add((app.get("app_filesystem_key"), exe))
    return pending


def refresh_resolved_applications(
    cache: dict[str, Any], resolved: dict[ApplicationKey, dict[str, Any]]
) -> None:
    """Backfill newly-completed AppInfo fields into matching pending application records.

    resolved maps application keys to plain dicts of app_creator,
    app_verification_status, app_signature_state, and
    app_signature_state_details values. Only updates records whose
    app_verification_status is still None, and only fills fields still
    None, so calling this every poll tick is safe even when nothing
    changed. Mutates cache in place.
    """
    if not resolved:
        return
    for entry in cache.values():
        if not isinstance(entry, dict):
            continue
        applications = entry.get("applications")
        if not isinstance(applications, dict):
            continue
        for app in applications.values():
            if not isinstance(app, dict):
                continue
            exe = app.get("exe")
            if not isinstance(exe, str) or app.get("app_verification_status") is not None:
                continue
            update = resolved.get((app.get("app_filesystem_key"), exe))
            if update is None:
                continue
            merge_missing_attrs(
                app,
                update,
                attrs=(
                    "app_creator",
                    "app_verification_status",
                    "app_signature_state",
                    "app_signature_state_details",
                ),
            )
