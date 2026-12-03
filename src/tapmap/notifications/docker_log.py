"""Write Significant Connection notifications to the Docker container log."""

from __future__ import annotations

from typing import Any

from .text import notification_text

NOTIFICATION_PREFIX = "TAPMAP NOTIFICATION:"


class DockerLogNotificationChannel:
    """Write each Significant Connection event as one line to stdout, when enabled."""

    def __init__(self, *, enabled: bool) -> None:
        self.enabled = enabled

    def send(self, event: dict[str, Any]) -> None:
        """Write one Significant Connection event to stdout, if enabled."""
        if not self.enabled:
            return
        title, body = notification_text(event)
        # No timestamp: Docker timestamps each captured line.
        print(f"{NOTIFICATION_PREFIX} {title}: {body}", flush=True)
