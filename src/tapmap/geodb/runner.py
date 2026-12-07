"""Run one GeoDB operation at a time and publish its state for the UI."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any, Literal, TypedDict

from .service import GeoDbResponse

logger = logging.getLogger(__name__)

GeoDbAction = Literal["install_maxmind", "install_dbip", "update", "recheck"]


class GeoDbEvent(TypedDict):
    """GeoDB action and response payload for UI rendering."""

    action: GeoDbAction
    response: GeoDbResponse


class GeoDbRunner:
    """Run GeoDB operations one at a time, in the background or in the caller's thread.

    State is a JSON-serializable dict: `version` (incremented on every start and
    finish), `running_action` (or None), and `event` (the last finished operation,
    or None).
    """

    def __init__(self) -> None:
        """Initialize an idle runner without a finished operation."""
        self._lock = threading.Lock()
        self._version = 0
        self._running_action: GeoDbAction | None = None
        self._event: GeoDbEvent | None = None

    def state(self) -> dict[str, Any]:
        """Return the current state."""
        with self._lock:
            return {
                "version": self._version,
                "running_action": self._running_action,
                "event": self._event,
            }

    def start(self, action: GeoDbAction, operation: Callable[[], GeoDbResponse]) -> bool:
        """Run operation in a daemon thread; return False when another operation is running.

        operation must not raise; its response becomes the state's event.
        """
        if not self._begin(action):
            return False
        threading.Thread(
            target=self._run_and_finish,
            args=(action, operation),
            name=f"geodb-{action}",
            daemon=True,
        ).start()
        return True

    def run(self, action: GeoDbAction, operation: Callable[[], GeoDbResponse]) -> bool:
        """Run operation in the caller's thread; return False when another operation is running.

        operation must not raise; its response becomes the state's event.
        """
        if not self._begin(action):
            return False
        self._run_and_finish(action, operation)
        return True

    def _begin(self, action: GeoDbAction) -> bool:
        """Mark action as running; return False when another operation is running."""
        with self._lock:
            if self._running_action is not None:
                logger.info(
                    "GeoDB operation %s refused: %s is running", action, self._running_action
                )
                return False
            self._running_action = action
            self._version += 1
        logger.info("GeoDB operation %s started", action)
        return True

    def _run_and_finish(self, action: GeoDbAction, operation: Callable[[], GeoDbResponse]) -> None:
        """Run operation, then publish its response and mark the runner idle."""
        event: GeoDbEvent | None = None
        try:
            event = {"action": action, "response": operation()}
        finally:
            with self._lock:
                if event is not None:
                    self._event = event
                self._running_action = None
                self._version += 1
        response = event["response"]
        logger.info(
            "GeoDB operation %s finished: %s", action, response["error"] or response["message"]
        )
