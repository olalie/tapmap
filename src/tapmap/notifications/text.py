"""Build notification text for Significant Connection events."""

from __future__ import annotations

from typing import Any

_REASON_LABELS = {
    "new_app": "New application",
    "new_country": "New country",
    "new_provider": "New network operator",
    "new_port": "New port",
    "verification_failed": "Verification failed",
}


def _format_reasons(reasons: list[str]) -> str:
    """Format significance reasons for display in a notification."""
    return ", ".join(_REASON_LABELS.get(r, str(r)) for r in reasons)


def notification_text(event: dict[str, Any]) -> tuple[str, str]:
    """Build a (title, body) pair describing one Significant Connection event."""
    app_name = event.get("app_name") or "Unknown application"
    reasons = _format_reasons(event.get("reasons"))
    country = event.get("country") or "an unknown location"
    return reasons, f"{app_name} — {country}"
