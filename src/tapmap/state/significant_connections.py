"""Own the bounded, chronological history of Significant Connections."""

from __future__ import annotations

from typing import Any

from .service_entries import ApplicationKey, merge_missing_attrs

MAX_ENTRIES = 500

_DEFERRED_VERIFICATION_ATTRS = (
    "app_creator",
    "app_verification_status",
    "app_signature_state",
    "app_signature_state_details",
)


class SignificantConnections:
    """Own the Significant Connections event history, oldest first, bounded to MAX_ENTRIES."""

    def __init__(self, items: list[dict[str, Any]]) -> None:
        self._items: list[dict[str, Any]] = list(items[-MAX_ENTRIES:])

    @classmethod
    def from_previous_session(cls, items: list[dict[str, Any]]) -> SignificantConnections:
        """Create history from a previous session without pending verification.

        Mark unfinished verification as Unknown and supply Unknown for
        missing creators in those events. Modify the supplied events in place.
        """
        for event in items:
            if _is_verification_pending(event):
                event["app_verification_status"] = "unknown"
                if event.get("app_creator") is None:
                    event["app_creator"] = "Unknown"
        return cls(items)

    @property
    def items(self) -> list[dict[str, Any]]:
        """Current history, oldest first."""
        return self._items

    def add(self, event: dict[str, Any]) -> None:
        """Append event as the newest entry, then enforce the retention limit."""
        self._items.append(event)
        if len(self._items) > MAX_ENTRIES:
            del self._items[: len(self._items) - MAX_ENTRIES]

    def find_by_identity(
        self, *, timestamp: Any, pid: Any, ip: Any, port: Any, proto: Any
    ) -> dict[str, Any] | None:
        """Return the persisted event matching these five identity fields, or None if not found."""
        for event in self._items:
            if (
                event.get("timestamp") == timestamp
                and event.get("pid") == pid
                and event.get("ip") == ip
                and event.get("port") == port
                and event.get("proto") == proto
            ):
                return event
        return None

    def pending_application_keys(self) -> set[ApplicationKey]:
        """Return the application keys of events awaiting verification."""
        return {_application_key(event) for event in self._items if _is_verification_pending(event)}

    def refresh_resolved_applications(self, resolved: dict[ApplicationKey, dict[str, Any]]) -> None:
        """Backfill missing AppInfo fields into pending events.

        Leave events whose verification is no longer pending, and the
        reasons of every event, unchanged.
        """
        if not resolved:
            return
        for event in self._items:
            if not _is_verification_pending(event):
                continue
            update = resolved.get(_application_key(event))
            if update is None:
                continue
            merge_missing_attrs(event, update, attrs=_DEFERRED_VERIFICATION_ATTRS)


def _is_verification_pending(event: dict[str, Any]) -> bool:
    """Return True if event has an exe path and its verification has not completed."""
    exe = event.get("exe")
    return isinstance(exe, str) and bool(exe) and event.get("app_verification_status") is None


def _application_key(event: dict[str, Any]) -> ApplicationKey:
    """Return the (filesystem key, exe path) of an event with an exe path."""
    return (event.get("app_filesystem_key"), event["exe"])
