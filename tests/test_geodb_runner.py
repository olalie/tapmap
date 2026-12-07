"""Test GeoDB operation runner state and refusal of concurrent operations."""

import threading

from tapmap.geodb.runner import GeoDbRunner


def _response(message: str) -> dict[str, object]:
    """Return a minimal GeoDB response."""
    return {"message": message, "error": None}


def test_runner_publishes_state_and_refuses_concurrent_operations() -> None:
    """Publish running and finished states, and refuse operations while one runs."""
    runner = GeoDbRunner()
    release = threading.Event()

    def install() -> dict[str, object]:
        """Block until released."""
        release.wait(timeout=5)
        return _response("Database installation completed")

    assert runner.state() == {"version": 0, "running_action": None, "event": None}

    assert runner.start("install_dbip", install) is True
    assert runner.state() == {"version": 1, "running_action": "install_dbip", "event": None}
    assert runner.start("update", lambda: _response("unused")) is False
    assert runner.run("recheck", lambda: _response("unused")) is False

    install_thread = next(t for t in threading.enumerate() if t.name == "geodb-install_dbip")
    release.set()
    install_thread.join(timeout=5)
    assert runner.state() == {
        "version": 2,
        "running_action": None,
        "event": {
            "action": "install_dbip",
            "response": _response("Database installation completed"),
        },
    }

    assert runner.run("recheck", lambda: _response("No change")) is True
    assert runner.state()["version"] == 4
    assert runner.state()["event"] == {"action": "recheck", "response": _response("No change")}
