"""Count the cached sockets and services shown in the status line.

Record only what the service caches do not hold: the sockets per service and the
LAN/LOCAL services. Count mapped and unmapped services from ConnectionState and
UnmappedState.

SOCK: unique sockets (proto, IP, port, PID or process)
SERV: unique services (proto, IP, port), MAP + UNM + LOC
MAP: public services in the map cache
UNM: public services in the Unmapped cache
LOC: LAN and loopback services
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, TypedDict

from .normalization import safe_str
from .service_entries import format_protocols, merge_protocol, service_key


class StatusCounts(TypedDict):
    """CACHE counters for the status line and the cache export."""

    sock: int
    serv: int
    map: int
    unm: int
    loc: int


def format_counts(counts: StatusCounts) -> str:
    """Format the CACHE counters for the status line and the cache export."""
    return (
        f"SOCK {counts['sock']} "
        f"SERV {counts['serv']} "
        f"MAP {counts['map']} "
        f"UNM {counts['unm']} "
        f"LOC {counts['loc']}"
    )


def _protocol_count(entries: Mapping[str, dict[str, Any]]) -> int:
    """Return the number of (protocol, IP, port) services in entries."""
    return sum(len(entry["protocols"]) for entry in entries.values())


class StatusCache:
    """Track cached sockets and local services."""

    def __init__(self, cache_retention_min: int = 0) -> None:
        """Initialize the status cache with the configured retention period."""
        self.cache_retention_min = int(cache_retention_min)
        self._sockets: dict[str, set[tuple[str, str]]] = {}
        # {"protocols": [...], "last_seen": seconds}, the cache-entry shape plus retention time.
        self._local_services: dict[str, dict[str, Any]] = {}

    def clear(self) -> None:
        """Remove all recorded sockets and LAN/LOCAL services."""
        self._sockets.clear()
        self._local_services.clear()

    def update(
        self,
        connections: Sequence[dict[str, Any]],
        *,
        mapped_cache: Mapping[str, Any],
        unmapped_cache: Mapping[str, Any],
    ) -> None:
        """Record observed sockets and local services, then apply retention.

        Call after the snapshot has been merged into mapped_cache and unmapped_cache.
        Skip connections with UNKNOWN scope or a port of 0 or less, as the caches do.
        """
        now = datetime.now().timestamp()
        for item in connections:
            scope = item["service_scope"]
            port = item["port"]
            if scope == "UNKNOWN" or port <= 0:
                continue

            key = service_key(item["ip"], port)
            proto = item["proto"]
            owner = self._owner_label(item.get("pid"), item.get("process_name"))
            self._sockets.setdefault(key, set()).add((proto, owner))

            if scope in {"LAN", "LOCAL"}:
                record = self._local_services.setdefault(key, {"protocols": []})
                merge_protocol(record, proto)
                record["last_seen"] = now

        self._prune(now, mapped_cache, unmapped_cache)

    def counts(
        self, *, mapped_cache: Mapping[str, Any], unmapped_cache: Mapping[str, Any]
    ) -> StatusCounts:
        """Return the CACHE counters for the current cache contents."""
        mapped = _protocol_count(mapped_cache)
        unmapped = _protocol_count(unmapped_cache)
        local = _protocol_count(self._local_services)
        return {
            "sock": sum(len(owners) for owners in self._sockets.values()),
            "serv": mapped + unmapped + local,
            "map": mapped,
            "unm": unmapped,
            "loc": local,
        }

    def _prune(
        self, now: float, mapped_cache: Mapping[str, Any], unmapped_cache: Mapping[str, Any]
    ) -> None:
        """Drop LAN/LOCAL services past retention and sockets whose service is gone."""
        if self.cache_retention_min <= 0:
            return

        cutoff = now - self.cache_retention_min * 60
        local = self._local_services
        for key in [key for key, record in local.items() if record["last_seen"] < cutoff]:
            del local[key]

        # Public sockets follow the service caches, which apply the same retention.
        for key in [
            key
            for key in self._sockets
            if key not in mapped_cache and key not in unmapped_cache and key not in local
        ]:
            del self._sockets[key]

    @staticmethod
    def _owner_label(pid: Any, process_name: Any) -> str:
        """Return the socket owner: "pid:N", else "proc:name", else "proc:Unknown"."""
        try:
            pid_i = int(pid)
            if pid_i >= 0:
                return f"pid:{pid_i}"
        except (TypeError, ValueError):
            pass

        name = str(process_name).strip() if process_name else ""
        return f"proc:{name}" if name else "proc:Unknown"

    @staticmethod
    def _key_ip_port(key: Any) -> tuple[str, int]:
        """Extract (ip, port) sort key from 'ip|port' service key."""
        if not isinstance(key, str):
            return ("", -1)

        ip, _, port_s = key.partition("|")
        try:
            return (ip, int(port_s))
        except ValueError:
            return (ip, -1)

    @staticmethod
    def _format_procs_with_pids(entry: dict[str, Any]) -> str:
        """Format every process/PID observed at this entry, across all applications."""
        applications = entry.get("applications")
        apps: dict[str, Any] = applications if isinstance(applications, dict) else {}

        combined: dict[str, set[int]] = {}
        for app in apps.values():
            if not isinstance(app, dict):
                continue
            processes = app.get("processes")
            procs = processes if isinstance(processes, list) else []
            proc_pids_raw = app.get("proc_pids")
            proc_pids: dict[str, list[int]] = (
                proc_pids_raw if isinstance(proc_pids_raw, dict) else {}
            )
            for name in procs:
                name_s = safe_str(name).strip()
                if not name_s:
                    continue
                pid_set = combined.setdefault(name_s, set())
                pids_raw = proc_pids.get(name_s)
                if isinstance(pids_raw, list):
                    pid_set.update(x for x in pids_raw if isinstance(x, int) and x > 0)

        if not combined:
            return "-"

        parts: list[str] = []
        for name in sorted(combined, key=str.lower):
            pids = sorted(combined[name])
            if pids:
                parts.append(f"{name} (pid {', '.join(str(x) for x in pids)})")
            else:
                parts.append(name)

        return ", ".join(parts) if parts else "-"

    @staticmethod
    def format_ui_cache_text(
        ui_cache: dict[str, Any],
        counts: StatusCounts,
        *,
        title: str = "UI CACHE",
        header: str | None = None,
    ) -> str:
        """Format the map cache with the CACHE counters as a plain-text export."""
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cache = ui_cache if isinstance(ui_cache, dict) else {}

        lines: list[str] = []
        lines.append(header if header is not None else f"\n{title} ({ts})")
        lines.append(f"CACHE: {format_counts(counts)}")
        lines.append(f"Cache entries: {len(cache)}")

        for key in sorted(cache.keys(), key=StatusCache._key_ip_port):
            entry = cache.get(key)
            if not isinstance(entry, dict):
                continue

            ip = safe_str(entry.get("ip")) or safe_str(key).split("|", 1)[0]

            port = entry.get("port")
            port_txt = str(int(port)) if isinstance(port, int) else "-"

            asn_org = safe_str(entry.get("asn_org")) or "-"
            city = safe_str(entry.get("city")) or ""
            country = safe_str(entry.get("country")) or ""
            place = ", ".join([x for x in [city, country] if x]) or "-"

            procs_txt = StatusCache._format_procs_with_pids(entry)

            addr = f"{ip}:{port_txt}"
            protocols = format_protocols(entry)
            lines.append(f"{addr:<22} ({protocols})  procs={procs_txt}  {asn_org}  place={place}")

        return "\n".join(lines)
