"""Test TapMap's coordination of ConnectionState and UnmappedState."""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from collections.abc import Iterator
from contextvars import copy_context
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import dash
import keyring
import keyring.errors
import pytest
from dash import html
from dash._callback_context import context_value
from dash._utils import AttributeDict
from dash.exceptions import PreventUpdate

from tapmap import app as app_module
from tapmap.app import APP_META, TapMap
from tapmap.geodb.maxmind import InvalidCredentialsError
from tapmap.geodb.service import ActivatePair, GeoDbPair, GeoDbResponse
from tapmap.lifecycle import start_poller_thread
from tapmap.model.appinfo import ApplicationMetadata, VerificationStatus
from tapmap.mqtt_config import MqttConfig, mqtt_config_path, save_mqtt_config
from tapmap.runtime import RuntimeContext
from tapmap.significant_connections_persistence import (
    load_significant_connections,
    save_significant_connections,
)
from tapmap.state.connection_state import ConnectionState
from tapmap.state.insights_state import CURRENT_SCHEMA_VERSION, InsightsState
from tapmap.state.poll import ACTION_ZOOM_CONNECTIONS
from tapmap.state.significant_connections import SignificantConnections
from tapmap.state.status_cache import StatusCache
from tapmap.state.unmapped_state import UnmappedState
from tapmap.ui.service_point_view import ServicePointViewBuilder


def _runtime_ctx(tmp_path: Path) -> RuntimeContext:
    """Build a minimal runtime context for app construction tests."""
    return RuntimeContext(
        meta=APP_META,
        app_data_dir=tmp_path,
        run_dir=tmp_path,
        is_frozen=False,
        net_backend="psutil",
        net_backend_version="test",
        server_host="127.0.0.1",
        server_port=8050,
        launch_browser=True,
        cache_retention_min=0,
        is_docker=False,
        location_override=None,
        security_extensions_dir=tmp_path,
        tray_icon_path=tmp_path / "tapmap.ico",
        notification_learning_days=7,
    )


def _bare_app() -> TapMap:
    """Return a TapMap instance with only the attributes needed for method-level tests."""
    app = object.__new__(TapMap)
    app.logger = logging.getLogger(app_module.__name__)
    app.connection_state = ConnectionState()
    app.unmapped_state = UnmappedState()
    app.significant_connections = SignificantConnections([])
    app.view_builder = ServicePointViewBuilder(coord_precision=3, is_docker=False)
    app.model = SimpleNamespace(appinfo=MagicMock())
    app.MIN_FLASH_S = TapMap.MIN_FLASH_S
    return app


def _mapped_candidate(**overrides: object) -> dict[str, object]:
    """Return a minimal mapped PUBLIC candidate for ConnectionState.merge()."""
    candidate = {
        "ip": "8.8.8.8",
        "port": 443,
        "proto": "tcp",
        "process_name": None,
        "pid": None,
        "exe": "/opt/app.exe",
        "lon": 37.4,
        "lat": -122.1,
        "city": "Mountain View",
        "country": "United States",
        "country_code": "US",
        "asn": 15169,
        "asn_org": "Google LLC",
        "app_name": None,
        "app_creator": None,
        "app_verification_status": None,
        "app_signature_state": None,
        "app_signature_state_details": None,
    }
    candidate.update(overrides)
    return candidate


def _unmapped_candidate(**overrides: object) -> dict[str, object]:
    """Return a minimal unmapped PUBLIC candidate for UnmappedState.merge()."""
    candidate = {
        "ip": "203.0.113.7",
        "port": 8443,
        "proto": "tcp",
        "service": "https",
        "process_name": None,
        "pid": None,
        "exe": "/opt/app.exe",
        "app_name": None,
        "app_creator": None,
        "app_verification_status": None,
        "app_signature_state": None,
        "app_signature_state_details": None,
    }
    candidate.update(overrides)
    return candidate


# --- Clear cache ---


def test_handle_clear_cache_clears_both_connection_and_unmapped_state() -> None:
    """Clear cache empties both caches and publishes zero CACHE counters."""
    app = _bare_app()
    app.connection_state.merge([_mapped_candidate()])
    app.unmapped_state.merge([_unmapped_candidate()])
    status_cache = StatusCache()
    status_cache.update(
        [{"ip": "127.0.0.1", "port": 8000, "proto": "tcp", "service_scope": "LOCAL"}],
        mapped_cache=app.connection_state.cache,
        unmapped_cache=app.unmapped_state.cache,
    )

    _snapshot, counts, *_ = app._handle_clear_cache(status_cache, False)

    assert app.connection_state.cache == {}
    assert app.unmapped_state.cache == {}
    assert counts == {"sock": 0, "serv": 0, "map": 0, "unm": 0, "loc": 0}


# Browser launch

_BROWSER_URL = "http://127.0.0.1:8050/"


def _browser_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return the messages of captured browser launch warnings."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING
        and record.getMessage().startswith("Unable to open the browser")
    ]


def test_open_browser_immediately_success_logs_no_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Open the URL in a new tab without logging a warning when the launch succeeds."""
    app = _bare_app()
    calls: list[tuple[str, int]] = []

    def _fake_open(url: str, new: int = 0) -> bool:
        """Record the call and report a successful launch."""
        calls.append((url, new))
        return True

    monkeypatch.setattr(app_module.webbrowser, "open", _fake_open)

    with caplog.at_level(logging.WARNING, logger=app_module.__name__):
        app._open_browser_immediately(_BROWSER_URL)

    assert calls == [(_BROWSER_URL, 2)]
    assert _browser_warnings(caplog) == []


def test_open_browser_immediately_logs_one_warning_when_no_browser_launches(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Log one warning with the URL when webbrowser.open() returns False."""
    app = _bare_app()
    monkeypatch.setattr(app_module.webbrowser, "open", lambda url, new=0: False)

    with caplog.at_level(logging.WARNING, logger=app_module.__name__):
        app._open_browser_immediately(_BROWSER_URL)

    assert _browser_warnings(caplog) == [
        f"Unable to open the browser at {_BROWSER_URL}: no browser could be launched."
    ]


def test_open_browser_immediately_logs_one_warning_and_does_not_raise_on_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Log one warning with the URL and reason when webbrowser.open() raises."""
    app = _bare_app()

    def _raise(url: str, new: int = 0) -> bool:
        """Simulate a failing browser launcher."""
        raise OSError("launcher failed")

    monkeypatch.setattr(app_module.webbrowser, "open", _raise)

    with caplog.at_level(logging.WARNING, logger=app_module.__name__):
        app._open_browser_immediately(_BROWSER_URL)

    assert _browser_warnings(caplog) == [
        f"Unable to open the browser at {_BROWSER_URL}. Reason: launcher failed"
    ]
    assert all(record.exc_info is None for record in caplog.records)


def test_open_browser_schedules_shared_launch_on_daemon_timer(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Schedule the launch on a started daemon timer that reports failures."""
    app = _bare_app()
    started_timers: list[threading.Timer] = []
    monkeypatch.setattr(threading.Timer, "start", lambda timer: started_timers.append(timer))
    monkeypatch.setattr(app_module.webbrowser, "open", lambda url, new=0: False)

    app._open_browser(_BROWSER_URL)

    [timer] = started_timers
    assert timer.interval == 0.8
    assert timer.daemon

    # Timer.run() waits for the interval; call the scheduled function directly.
    with caplog.at_level(logging.WARNING, logger=app_module.__name__):
        timer.function(*timer.args)

    assert _browser_warnings(caplog) == [
        f"Unable to open the browser at {_BROWSER_URL}: no browser could be launched."
    ]


# --- Deferred AppInfo verification ---


def _pending_significant_event(**overrides: object) -> dict[str, object]:
    """Return a minimal persisted Significant Connection event awaiting verification."""
    event = {
        "timestamp": "2026-08-23T18:42:16.013313",
        "reasons": ["new_app"],
        "pid": 4821,
        "proto": "tcp",
        "ip": "8.8.8.8",
        "port": 443,
        "service": "https",
        "lat": 37.4,
        "lon": -122.1,
        "process_name": "firefox.exe",
        "exe": "/opt/app.exe",
        "city": "Mountain View",
        "country": "United States",
        "country_code": "US",
        "asn": 15169,
        "asn_org": "Google LLC",
        "app_name": "Firefox",
        "app_creator": None,
        "app_verification_status": None,
        "app_signature_state": None,
        "app_signature_state_details": None,
    }
    event.update(overrides)
    return event


def test_refresh_pending_app_verifications_updates_all_three_states() -> None:
    """Verify that a resolved executable backfills all three states."""
    app = _bare_app()
    app.connection_state.merge([_mapped_candidate(exe="/opt/app.exe", app_name="Firefox")])
    app.unmapped_state.merge([_unmapped_candidate(exe="/opt/app.exe", app_name="Firefox")])
    app.significant_connections.add(_pending_significant_event())

    app.model.appinfo.resolved_for.return_value = {
        (None, "/opt/app.exe"): ApplicationMetadata(
            name="Firefox",
            creator="Mozilla Corporation",
            verification_status=VerificationStatus.VERIFIED,
            signature_state="SignedAndTrusted",
            signature_state_details=None,
        )
    }

    app._refresh_pending_app_verifications()

    mapped_app = app.connection_state.cache["8.8.8.8|443"]["applications"][(None, "/opt/app.exe")]
    unmapped_app = app.unmapped_state.cache["203.0.113.7|8443"]["applications"][
        (None, "/opt/app.exe")
    ]
    significant_event = app.significant_connections.items[0]

    assert mapped_app["app_verification_status"] == "verified"
    assert mapped_app["app_creator"] == "Mozilla Corporation"
    assert unmapped_app["app_verification_status"] == "verified"
    assert unmapped_app["app_creator"] == "Mozilla Corporation"
    assert significant_event["app_verification_status"] == "verified"
    assert significant_event["app_creator"] == "Mozilla Corporation"
    assert significant_event["reasons"] == ["new_app"]


def test_refresh_pending_app_verifications_queries_significant_connections_only_pending_exe() -> (
    None
):
    """Verify backfill after an executable has left the live connection states."""
    app = _bare_app()
    app.significant_connections.add(_pending_significant_event(exe="/opt/gone.exe"))

    app.model.appinfo.resolved_for.return_value = {
        (None, "/opt/gone.exe"): ApplicationMetadata(
            name="Firefox",
            creator="Mozilla Corporation",
            verification_status=VerificationStatus.FAILED,
            signature_state="Unsigned",
            signature_state_details=None,
        )
    }

    app._refresh_pending_app_verifications()

    app.model.appinfo.resolved_for.assert_called_once_with({(None, "/opt/gone.exe")})
    assert app.significant_connections.items[0]["app_verification_status"] == "failed"


def test_refresh_pending_app_verifications_persists_the_corrected_significant_event(
    tmp_path: Path,
) -> None:
    """A Significant Connection backfilled in memory is saved to disk, not only in memory."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.significant_connections.add(_pending_significant_event())

        resolved_metadata = ApplicationMetadata(
            name="Firefox",
            creator="Mozilla Corporation",
            verification_status=VerificationStatus.VERIFIED,
            signature_state="SignedAndTrusted",
            signature_state_details=None,
        )
        app.model.appinfo.resolved_for = lambda _keys: {(None, "/opt/app.exe"): resolved_metadata}

        app._refresh_pending_app_verifications()
        app._save_history()

        persisted = load_significant_connections(app.significant_connections_path)
        assert len(persisted) == 1
        assert persisted[0]["app_verification_status"] == "verified"
        assert persisted[0]["app_creator"] == "Mozilla Corporation"
        assert persisted[0]["reasons"] == ["new_app"]
    finally:
        app.close()


def test_refresh_pending_app_verifications_keeps_filesystems_separate() -> None:
    """The same exe path in two filesystems receives only its own filesystem's result."""
    app = _bare_app()
    app.connection_state.merge(
        [
            _mapped_candidate(exe="/usr/bin/curl", app_filesystem_key="fs-a", app_name="curl"),
            _mapped_candidate(exe="/usr/bin/curl", app_filesystem_key="fs-b", app_name="curl"),
        ]
    )
    app.significant_connections.add(
        _pending_significant_event(exe="/usr/bin/curl", app_filesystem_key="fs-a")
    )
    app.significant_connections.add(
        _pending_significant_event(exe="/usr/bin/curl", app_filesystem_key="fs-b")
    )

    def _metadata(status: VerificationStatus) -> ApplicationMetadata:
        """Return application metadata with the supplied verification status."""
        return ApplicationMetadata(
            name="curl",
            creator="Debian",
            verification_status=status,
            signature_state=None,
            signature_state_details=None,
        )

    app.model.appinfo.resolved_for.return_value = {
        ("fs-a", "/usr/bin/curl"): _metadata(VerificationStatus.VERIFIED)
    }
    app._refresh_pending_app_verifications()

    app.model.appinfo.resolved_for.assert_called_once_with(
        {("fs-a", "/usr/bin/curl"), ("fs-b", "/usr/bin/curl")}
    )
    applications = app.connection_state.cache["8.8.8.8|443"]["applications"]
    events = app.significant_connections.items
    assert applications[("fs-a", "/usr/bin/curl")]["app_verification_status"] == "verified"
    assert applications[("fs-b", "/usr/bin/curl")]["app_verification_status"] is None
    assert [event["app_verification_status"] for event in events] == ["verified", None]

    app.model.appinfo.resolved_for.return_value = {
        ("fs-b", "/usr/bin/curl"): _metadata(VerificationStatus.FAILED)
    }
    app._refresh_pending_app_verifications()

    assert applications[("fs-a", "/usr/bin/curl")]["app_verification_status"] == "verified"
    assert applications[("fs-b", "/usr/bin/curl")]["app_verification_status"] == "failed"
    assert [event["app_verification_status"] for event in events] == ["verified", "failed"]


def test_previous_session_pending_verification_is_unknown_and_never_backfilled(
    tmp_path: Path,
) -> None:
    """Verification left pending by a previous session loads as Unknown and stays unchanged."""
    save_significant_connections(
        tmp_path / "significant_connections.json", [_pending_significant_event()]
    )

    app = TapMap(_runtime_ctx(tmp_path))
    try:
        event = app.significant_connections.items[0]
        assert event["app_verification_status"] == "unknown"
        assert event["app_creator"] == "Unknown"
        assert event["app_signature_state"] is None

        resolved_for = MagicMock(
            return_value={
                (None, "/opt/app.exe"): ApplicationMetadata(
                    name="Firefox",
                    creator="Mozilla Corporation",
                    verification_status=VerificationStatus.VERIFIED,
                    signature_state="SignedAndTrusted",
                    signature_state_details="Current session",
                )
            }
        )
        app.model.appinfo.resolved_for = resolved_for
        app._refresh_pending_app_verifications()

        resolved_for.assert_not_called()
        assert event["app_verification_status"] == "unknown"
        assert event["app_creator"] == "Unknown"
        assert event["app_signature_state"] is None
        assert event["app_signature_state_details"] is None
    finally:
        app.close()


class _RecordingChannel:
    """Record events sent to the channel."""

    def __init__(self) -> None:
        """Start with no received events."""
        self.received: list[dict[str, Any]] = []

    def send(self, event: dict[str, Any]) -> None:
        """Record event."""
        self.received.append(event)


def test_normal_poll_dispatches_notifiable_events_to_channels(tmp_path: Path) -> None:
    """Send each notifiable Significant Connection from a poll to every channel."""
    app = TapMap(replace(_runtime_ctx(tmp_path), notification_learning_days=0))
    try:
        channel = _RecordingChannel()
        app.notification_channels = [channel]
        app.model.snapshot = lambda: {
            "connections": [_mapped_candidate(service_scope="PUBLIC", app_name="Firefox")]
        }

        app.poll_once()

        assert channel.received == app.significant_connections.items
        assert len(channel.received) == 1
    finally:
        app.close()


@pytest.mark.parametrize("failed_snapshot", [None, {"error": True}])
def test_failed_snapshot_does_not_save_history(tmp_path: Path, failed_snapshot: Any) -> None:
    """Skip saving history after a poll whose snapshot failed."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.model.snapshot = lambda: failed_snapshot

        app.poll_once()

        assert not app.insights_path.exists()
        assert not app.significant_connections_path.exists()
    finally:
        app.close()


def test_close_waits_for_running_snapshot_before_closing_geoinfo(tmp_path: Path) -> None:
    """Close the GeoInfo readers only after a running snapshot has finished."""
    app = TapMap(_runtime_ctx(tmp_path))
    snapshot_started = threading.Event()
    release_snapshot = threading.Event()
    order: list[str] = []

    def _blocking_snapshot() -> dict[str, Any]:
        """Signal that the snapshot started, then return once released."""
        snapshot_started.set()
        release_snapshot.wait(timeout=5)
        order.append("snapshot")
        return {"connections": []}

    def _record_close() -> None:
        """Record the close."""
        order.append("close")

    app.model.snapshot = _blocking_snapshot
    app.model.geoinfo.close = _record_close
    poll = threading.Thread(target=app.poll_once)
    close = threading.Thread(target=app.close)
    try:
        poll.start()
        assert snapshot_started.wait(timeout=5)
        close.start()
        close.join(timeout=0.2)
        assert close.is_alive()

        release_snapshot.set()
        poll.join(timeout=5)
        close.join(timeout=5)
        assert order == ["snapshot", "close"]
    finally:
        release_snapshot.set()
        close.join(timeout=5)


_POLL_OUTPUTS = {
    ("model_snapshot", "data"),
    ("status_cache", "data"),
    ("ui_view", "data"),
    ("status_flash", "data"),
    ("insights_cache", "data"),
}


def test_clear_cache_waits_for_poll_applying_its_snapshot(tmp_path: Path) -> None:
    """Run Clear cache only after a poll that is updating shared state has finished."""
    app = TapMap(_runtime_ctx(tmp_path))
    analysis_started = threading.Event()
    release_analysis = threading.Event()
    try:
        app.model.snapshot = lambda: {"connections": [_mapped_candidate(service_scope="PUBLIC")]}
        real_analyze = app.connection_analyzer.analyze

        def _blocking_analyze(items: list[dict[str, Any]]) -> Any:
            """Signal that analysis started, then analyze items once released."""
            analysis_started.set()
            release_analysis.wait(timeout=5)
            return real_analyze(items)

        app.connection_analyzer.analyze = _blocking_analyze
        spec = _callback_by_outputs_and_input(app, _POLL_OUTPUTS, ("menu_clear_cache", "n_clicks"))
        triggered = {"prop_id": "menu_clear_cache.n_clicks", "value": 1}
        poll = threading.Thread(target=app.poll_once)
        clear = threading.Thread(
            target=_run_callback, args=(spec, triggered, 0, None, 1, False, None, None)
        )

        poll.start()
        assert analysis_started.wait(timeout=5)
        clear.start()
        clear.join(timeout=0.2)
        assert clear.is_alive()

        release_analysis.set()
        poll.join(timeout=5)
        clear.join(timeout=5)
        assert not clear.is_alive()
        assert app.connection_state.cache == {}
    finally:
        release_analysis.set()
        app.close()


def test_geodb_reload_waits_for_running_snapshot(tmp_path: Path) -> None:
    """Reload GeoInfo readers only after a running snapshot has finished."""
    app = TapMap(_runtime_ctx(tmp_path))
    snapshot_started = threading.Event()
    release_snapshot = threading.Event()
    order: list[str] = []
    try:

        def _blocking_snapshot() -> dict[str, Any]:
            """Signal that the snapshot started, then return once released."""
            snapshot_started.set()
            release_snapshot.wait(timeout=5)
            order.append("snapshot")
            return {"connections": []}

        def _record_reload(**_kwargs: object) -> None:
            """Record the reload."""
            order.append("reload")

        app.model.snapshot = _blocking_snapshot
        app.geodb.selected_pair = MagicMock(
            return_value=GeoDbPair(
                provider="dbip",
                city_db=tmp_path / "DBIP-City.mmdb",
                asn_db=tmp_path / "DBIP-ASN.mmdb",
            )
        )
        app.model.geoinfo.reload = _record_reload
        poll = threading.Thread(target=app.poll_once)
        reload = threading.Thread(target=app._open_selected_geodb_pair)

        poll.start()
        assert snapshot_started.wait(timeout=5)
        reload.start()
        reload.join(timeout=0.2)
        assert reload.is_alive()

        release_snapshot.set()
        poll.join(timeout=5)
        reload.join(timeout=5)
        assert order == ["snapshot", "reload"]
    finally:
        release_snapshot.set()
        app.close()


def test_startup_opens_the_disk_selected_geodb_pair(monkeypatch, tmp_path: Path) -> None:
    """Open the pair selected by GeoDbService when the app starts."""
    pair = GeoDbPair(
        provider="dbip", city_db=tmp_path / "DBIP-City.mmdb", asn_db=tmp_path / "DBIP-ASN.mmdb"
    )
    reload_calls: list[dict[str, object]] = []
    monkeypatch.setattr(app_module.GeoDbService, "selected_pair", lambda _self: pair)
    monkeypatch.setattr(
        app_module.GeoInfo, "reload", lambda _self, **kwargs: reload_calls.append(kwargs)
    )

    app = TapMap(_runtime_ctx(tmp_path))
    try:
        assert reload_calls == [
            {"provider": "dbip", "city_db": pair.city_db, "asn_db": pair.asn_db}
        ]
    finally:
        app.close()


def test_geodb_reload_failure_keeps_the_open_readers(tmp_path: Path) -> None:
    """Report failure without closing the readers when the selected pair cannot be opened."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.geodb.selected_pair = MagicMock(
            return_value=GeoDbPair(
                provider="maxmind",
                city_db=tmp_path / "GeoLite2-City.mmdb",
                asn_db=tmp_path / "GeoLite2-ASN.mmdb",
            )
        )
        app.model.geoinfo = MagicMock()
        app.model.geoinfo.reload.side_effect = OSError("cannot open")

        assert app._open_selected_geodb_pair() is False
        app.model.geoinfo.close.assert_not_called()
    finally:
        app.close()


def test_geodb_reload_without_a_valid_pair_closes_the_readers(tmp_path: Path) -> None:
    """Close the readers when no valid pair is selected."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.geodb.selected_pair = MagicMock(return_value=None)
        app.model.geoinfo = MagicMock(enabled=False)

        assert app._open_selected_geodb_pair() is True
        app.model.geoinfo.close.assert_called_once_with()
        app.model.geoinfo.reload.assert_not_called()
    finally:
        app.close()


def _pair(tmp_path: Path, provider: str) -> GeoDbPair:
    """Return a provider's pair in tmp_path."""
    if provider == "maxmind":
        return GeoDbPair("maxmind", tmp_path / "GeoLite2-City.mmdb", tmp_path / "GeoLite2-ASN.mmdb")
    return GeoDbPair("dbip", tmp_path / "DBIP-City.mmdb", tmp_path / "DBIP-ASN.mmdb")


def test_activation_opens_the_disk_selection_when_it_differs(tmp_path: Path) -> None:
    """Open the disk-selected pair after activation when the previous pair was not removed."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        geoinfo = MagicMock(provider="maxmind")
        geoinfo.reload.side_effect = lambda **kwargs: setattr(
            geoinfo, "provider", kwargs["provider"]
        )
        app.model.geoinfo = geoinfo
        app.geodb.selected_pair = MagicMock(return_value=_pair(tmp_path, "maxmind"))
        app._resolve_my_location = MagicMock(return_value=[])

        def fake_install(_provider: str, activate: ActivatePair) -> GeoDbResponse:
            """Activate DB-IP and report that the MaxMind files remain."""
            activate(_pair(tmp_path, "dbip"))
            return {"error": "remove_failed"}

        app.geodb.install = fake_install

        response = app._handle_geo_install_dbip()

        assert response["error"] == "remove_failed"
        assert [c.kwargs["provider"] for c in geoinfo.reload.call_args_list] == ["dbip", "maxmind"]
        assert geoinfo.provider == "maxmind"
        app._resolve_my_location.assert_called_once_with()
    finally:
        app.close()


def test_failed_activation_keeps_the_readers_without_reopening(tmp_path: Path) -> None:
    """Keep the open readers and skip reopening and location lookup when activation fails."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.model.geoinfo = MagicMock(provider="maxmind")
        app.model.geoinfo.reload.side_effect = OSError("cannot open")
        app.geodb.selected_pair = MagicMock(return_value=_pair(tmp_path, "dbip"))
        app._resolve_my_location = MagicMock(return_value=[])

        def fake_install(_provider: str, activate: ActivatePair) -> GeoDbResponse:
            """Report the failed activation like the service."""
            try:
                activate(_pair(tmp_path, "dbip"))
            except OSError:
                return {"error": "activation_failed"}
            return {"error": None}

        app.geodb.install = fake_install

        response = app._handle_geo_install_dbip()

        assert response["error"] == "activation_failed"
        app.model.geoinfo.reload.assert_called_once()
        app.model.geoinfo.close.assert_not_called()
        app.geodb.selected_pair.assert_not_called()
        app._resolve_my_location.assert_not_called()
    finally:
        app.close()


def test_recheck_without_a_valid_pair_reports_no_error(tmp_path: Path) -> None:
    """Close the readers and report the missing pair without an error."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.model.geoinfo = MagicMock(provider="maxmind", enabled=False)

        response = app._handle_geo_recheck()

        assert response["error"] is None
        assert response["message"] == "No valid GeoIP database pair found"
        app.model.geoinfo.close.assert_called_once_with()
    finally:
        app.close()


@pytest.mark.parametrize(
    ("validation_error", "expected_error"),
    [
        pytest.param(None, None, id="accepted"),
        pytest.param(InvalidCredentialsError("rejected"), "credentials_invalid", id="rejected"),
    ],
)
def test_maxmind_update_validates_and_stores_entered_credentials_first(
    tmp_path: Path, validation_error: Exception | None, expected_error: str | None
) -> None:
    """Store accepted credentials, then update; stop at rejected credentials without storing."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.model.geoinfo = MagicMock(provider="maxmind")
        app.geodb.maxmind = MagicMock()
        app.geodb.maxmind.validate_credentials.side_effect = validation_error
        app.geodb.local_status = MagicMock(return_value={})
        app.geodb.update = MagicMock(return_value={"error": None})

        response = app._handle_geo_update("account", "license")

        is_accepted = validation_error is None
        assert response["error"] == expected_error
        assert app.geodb.maxmind.register_credentials.called is is_accepted
        assert app._has_maxmind_credentials is is_accepted
        assert app.geodb.update.called is is_accepted
    finally:
        app.close()


@pytest.mark.parametrize(
    ("provider", "fields"),
    [
        pytest.param("maxmind", ("", ""), id="maxmind-without-entered-credentials"),
        pytest.param("dbip", ("account", "license"), id="dbip"),
    ],
)
def test_update_without_maxmind_credentials_to_apply_skips_validation(
    tmp_path: Path, provider: str, fields: tuple[str, str]
) -> None:
    """Update without validating or storing credentials when none apply."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.model.geoinfo = MagicMock(provider=provider)
        app.geodb.maxmind = MagicMock()
        app.geodb.update = MagicMock(return_value={"error": None})

        response = app._handle_geo_update(*fields)

        assert response["error"] is None
        app.geodb.maxmind.validate_credentials.assert_not_called()
        app.geodb.maxmind.register_credentials.assert_not_called()
        app.geodb.update.assert_called_once()
    finally:
        app.close()


@pytest.mark.parametrize(
    ("fields", "expected_error"),
    [
        pytest.param(("account", "license"), None, id="entered"),
        pytest.param(("", ""), "credential_read_failed", id="empty-fields"),
    ],
)
def test_install_maxmind_reads_stored_credentials_only_for_empty_fields(
    tmp_path: Path, fields: tuple[str, str], expected_error: str | None
) -> None:
    """Use entered credentials without the keyring; report an unreadable keyring clearly."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        maxmind = MagicMock()
        maxmind.stored_credentials.side_effect = keyring.errors.NoKeyringError("no backend")
        app.geodb.maxmind = maxmind
        app.geodb.install = MagicMock(return_value={"error": None})

        response = app._handle_geo_install_maxmind(*fields)

        assert response["error"] == expected_error
    finally:
        app.close()


def test_geodb_modal_renders_without_reading_an_unavailable_keyring(
    monkeypatch, tmp_path: Path
) -> None:
    """Start without a keyring backend; render the fields directly, without keyring reads."""
    keyring_reads: list[str] = []

    def unavailable_keyring(_service: str, key: str) -> str | None:
        """Record the read and fail like a system without a keyring backend."""
        keyring_reads.append(key)
        raise keyring.errors.NoKeyringError("no backend")

    monkeypatch.setattr(keyring, "get_password", unavailable_keyring)
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        keyring_reads.clear()
        modal_state = {"screen": app.SCR_GEODB_MANAGEMENT, "t": "2026-01-01T00:00:00"}

        children = app._render_geodb_status(_geodb_state(None), modal_state)

        assert keyring_reads == []
        assert not any(isinstance(c, html.Details) for c in _walk_components(children))
        assert _find_by_id(children, "input_maxmind_account_id") is not None
    finally:
        app.close()


def test_auto_install_skips_a_valid_pair(tmp_path: Path) -> None:
    """Skip automatic installation when a valid pair exists."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.geodb.selected_pair = MagicMock(return_value=_pair(tmp_path, "maxmind"))
        app.geodb.install = MagicMock()

        app._auto_install_dbip()

        app.geodb.install.assert_not_called()
        assert app.geodb_runner.state()["event"] is None
    finally:
        app.close()


@pytest.mark.parametrize("error", [None, "download_failed"])
def test_auto_install_runs_dbip_install_through_the_runner(
    tmp_path: Path, error: str | None
) -> None:
    """Install DB-IP Lite without a valid pair, publish the result and return when finished."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.geodb.selected_pair = MagicMock(return_value=None)
        app.geodb.install = MagicMock(return_value={"message": "result", "error": error})

        app._auto_install_dbip()

        assert app.geodb.install.call_args.args[0] == "dbip"
        state = app.geodb_runner.state()
        assert state["running_action"] is None
        assert state["event"]["action"] == "install_dbip"
        assert state["event"]["response"]["error"] == error
    finally:
        app.close()


def test_layout_reflects_a_running_auto_install(tmp_path: Path) -> None:
    """Load the page with the runner state, progress and spinner while no pair is open."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        running = {"version": 1, "running_action": "install_dbip", "event": None}
        app.geodb_runner.state = MagicMock(return_value=running)

        layout = app.app.layout()

        assert _find_by_id(layout, "geodb_state").data == running
        status = _find_by_id(layout, "geodb-status-text")
        assert status.children == "Installing DB-IP Lite…"
        assert "geodb-running" in status.className
        assert _find_by_id(layout, "btn_install_dbip") is None
    finally:
        app.close()


_TICK = {"prop_id": "tick_model.n_intervals", "value": 1}


def test_tick_renders_published_poll_without_observing(tmp_path: Path) -> None:
    """Render nothing before the first poll, then the published poll, without snapshots."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        snapshot_calls: list[None] = []

        def _counting_snapshot() -> dict[str, Any]:
            """Count the snapshot and return one mapped connection."""
            snapshot_calls.append(None)
            return {"connections": [_mapped_candidate(service_scope="PUBLIC")]}

        app.model.snapshot = _counting_snapshot
        spec = _callback_by_outputs_and_input(app, _POLL_OUTPUTS, ("tick_model", "n_intervals"))

        before_poll = _run_callback(spec, _TICK, 1, None, None, False, None, None)
        app.poll_once()
        first_tick = _run_callback(spec, _TICK, 2, None, None, False, None, None)
        second_tick = _run_callback(spec, _TICK, 3, None, None, False, None, first_tick[0])

        assert before_poll == (dash.no_update,) * 5
        assert first_tick[0]["connections"] == second_tick[0]["connections"]
        assert "runtime_info" in first_tick[0]
        assert len(snapshot_calls) == 1
    finally:
        app.close()


def test_tick_during_running_poll_renders_previous_completed_poll(tmp_path: Path) -> None:
    """Render the last completed poll immediately while the next snapshot is still running."""
    app = TapMap(_runtime_ctx(tmp_path))
    snapshot_started = threading.Event()
    release_snapshot = threading.Event()
    try:
        app.model.snapshot = lambda: {"connections": [], "stats": {"poll": "first"}}
        app.poll_once()

        def _blocking_snapshot() -> dict[str, Any]:
            """Signal that the snapshot started, then return once released."""
            snapshot_started.set()
            release_snapshot.wait(timeout=5)
            return {"connections": [], "stats": {"poll": "second"}}

        app.model.snapshot = _blocking_snapshot
        poll = threading.Thread(target=app.poll_once)
        poll.start()
        assert snapshot_started.wait(timeout=5)
        spec = _callback_by_outputs_and_input(app, _POLL_OUTPUTS, ("tick_model", "n_intervals"))

        rendered = _run_callback(spec, _TICK, 2, None, None, False, None, {"stats": {}})

        assert rendered[0]["stats"] == {"poll": "first"}
        release_snapshot.set()
        poll.join(timeout=5)
    finally:
        release_snapshot.set()
        app.close()


def test_close_stops_poller_before_final_save_and_resource_shutdown(tmp_path: Path) -> None:
    """Stop the poller before the final history save and before closing GeoInfo."""
    app = TapMap(_runtime_ctx(tmp_path))
    app.model.snapshot = lambda: {"connections": []}
    first_poll_done = threading.Event()

    def _poll() -> None:
        """Poll once and signal it."""
        app.poll_once()
        first_poll_done.set()

    app._poller_thread = start_poller_thread(_poll, 0.01, app.lifecycle)
    assert first_poll_done.wait(timeout=5)
    is_poller_alive_at: dict[str, bool] = {}
    real_save_history = app._save_history

    def _record_save_history() -> None:
        """Record whether the poller is alive at the final save, then save."""
        is_poller_alive_at["save"] = app._poller_thread.is_alive()
        real_save_history()

    def _record_geoinfo_close() -> None:
        """Record whether the poller is alive when GeoInfo closes."""
        is_poller_alive_at["geoinfo_close"] = app._poller_thread.is_alive()

    app._save_history = _record_save_history
    app.model.geoinfo.close = _record_geoinfo_close

    app.close()

    assert is_poller_alive_at == {"save": False, "geoinfo_close": False}


def test_close_with_stuck_poller_saves_and_keeps_lock_file_and_resources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Save, keep the lock file, and leave GeoInfo open when the poller does not stop."""
    monkeypatch.setattr(app_module, "POLLER_JOIN_TIMEOUT_S", 0.05)
    app = TapMap(_runtime_ctx(tmp_path))
    release_poller = threading.Event()
    app._poller_thread = threading.Thread(target=release_poller.wait, args=(5,), daemon=True)
    app._poller_thread.start()
    geoinfo_close_calls: list[None] = []
    app.model.geoinfo.close = lambda: geoinfo_close_calls.append(None)
    try:
        with caplog.at_level(logging.ERROR, logger="tapmap.app"):
            app.close()

        assert "Background poller did not stop" in caplog.text
        assert app.insights_path.exists()
        assert app._lock_path.exists()
        assert geoinfo_close_calls == []
    finally:
        release_poller.set()


def test_close_with_poller_stuck_holding_state_lock_skips_save_without_hanging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Return from close() and skip the final save when a stuck poller holds _state_lock."""
    monkeypatch.setattr(app_module, "POLLER_JOIN_TIMEOUT_S", 0.05)
    monkeypatch.setattr(app_module, "SHUTDOWN_LOCK_TIMEOUT_S", 0.05)
    app = TapMap(_runtime_ctx(tmp_path))
    release_poller = threading.Event()

    def _hold_state_lock() -> None:
        """Hold _state_lock until released."""
        with app._state_lock:
            release_poller.wait(timeout=5)

    app._poller_thread = threading.Thread(target=_hold_state_lock, daemon=True)
    app._poller_thread.start()
    try:
        closer = threading.Thread(target=app.close)
        with caplog.at_level(logging.ERROR, logger="tapmap.app"):
            closer.start()
            closer.join(timeout=2)

        assert not closer.is_alive()
        assert "History save skipped" in caplog.text
        assert not app.insights_path.exists()
        assert app._lock_path.exists()
    finally:
        release_poller.set()


def test_render_modal_shows_unavailable_message_when_significant_connection_is_gone() -> None:
    """The detail screen shows a clear message, not an empty modal, when the event is gone."""
    app = _bare_app()

    children, body_class = app._render_modal(
        {
            "screen": "menu_significant_connection_detail",
            "t": "2026-01-01T00:00:00",
            "payload": {
                "timestamp": "2026-08-23T18:42:16.013313",
                "pid": 7920,
                "ip": "8.8.8.8",
                "port": 443,
                "proto": "tcp",
            },
        },
        None,
        None,
        "",
        None,
        False,
        False,
    )

    assert body_class == "modal-body"
    assert any(isinstance(c, html.Pre) and "no longer available" in c.children for c in children)


def _render_insights_entry(app: TapMap, category: str, value: str) -> list:
    """Render the Insights entry detail screen for category/value."""
    children, _body_class = app._render_modal(
        {
            "screen": "menu_insights_entry",
            "t": "2026-01-01T00:00:00",
            "payload": {"category": category, "value": value},
        },
        None,
        None,
        "",
        None,
        False,
        False,
    )
    return children


class _FixedDatetime(datetime):
    """Provide a fixed current time for Insights entry rendering."""

    @classmethod
    def now(cls, tz: Any = None) -> _FixedDatetime:
        """Return 2026-10-23 12:00."""
        return cls(2026, 10, 23, 12, 0)


def _insights_detail_value(children: list, label: str) -> Any:
    """Return the value cell content for label in the Insights entry detail table."""
    for component in children:
        if not isinstance(component, html.Table):
            continue
        tbody = next(c for c in component.children if isinstance(c, html.Tbody))
        for tr in tbody.children:
            key_cell, value_cell = tr.children
            if key_cell.children == label:
                return value_cell.children
    return None


def test_render_modal_shows_insights_entry_history(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Insights entry screen renders history from the current Insights state."""
    monkeypatch.setattr("tapmap.app.datetime", _FixedDatetime)
    today_day = _FixedDatetime.now().date().toordinal()
    app = _bare_app()
    app.insights_state = InsightsState(
        version=CURRENT_SCHEMA_VERSION,
        insights={"applications": {"Firefox": {"l": today_day, "m": 1 | 1 << 3 | 1 << 10}}},
        verification_failed={},
    )

    children = _render_insights_entry(app, "applications", "Firefox")

    assert children[0].children == "Firefox"
    assert _insights_detail_value(children, "Active days") == "3 of the last 30 days"


def test_render_modal_shows_unavailable_message_when_insights_entry_is_gone() -> None:
    """Show an unavailable message when the entry is missing."""
    app = _bare_app()
    app.insights_state = InsightsState(
        version=CURRENT_SCHEMA_VERSION,
        insights={"applications": {}},
        verification_failed={},
    )

    children = _render_insights_entry(app, "applications", "Firefox")

    assert any(isinstance(c, html.Pre) and "no longer available" in c.children for c in children)


def _kv_value(children: list, label: str) -> str | None:
    """Find the value for a given key across every kv_table row in children."""
    for component in children:
        if not isinstance(component, html.Table):
            continue
        tbody = next((c for c in component.children if isinstance(c, html.Tbody)), None)
        if tbody is None:
            continue
        for tr in tbody.children:
            key_cell, value_cell = tr.children
            if key_cell.children == label:
                return value_cell.children.children
    return None


def test_render_modal_menu_about_reflects_the_live_notifications_toggle(tmp_path: Path) -> None:
    """About's Desktop notifications row follows the passed-in toggle state, not runtime_info."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        modal_state = {"screen": "menu_about", "t": "2026-01-01T00:00:00", "payload": {}}
        snapshot = {"runtime_info": {"desktop_notifications_available": True}}

        enabled_children, _ = app._render_modal(modal_state, snapshot, None, "", None, False, True)
        disabled_children, _ = app._render_modal(
            modal_state, snapshot, None, "", None, False, False
        )

        assert _kv_value(enabled_children, "Desktop notifications") == "On"
        assert _kv_value(disabled_children, "Desktop notifications") == "Off"
    finally:
        app.close()


_ACTIVE_MAXMIND_STATUS: dict[str, object] = {
    "provider": "maxmind",
    "city_installed": True,
    "asn_installed": True,
    "city_valid": True,
    "asn_valid": True,
    "local_version": "2026-09-15",
    "local_city_date": "2026-09-15",
    "local_asn_date": "2026-09-15",
    "local_display_date": "2026-09-15",
    "remote_version": None,
    "update_available": "unknown",
    "message": "MaxMind GeoLite2 databases detected",
    "error": None,
    "checked_at": "2026-01-01T00:00:00",
}

_DAY_S = 24 * 60 * 60


def _walk_components(node: object) -> Iterator[Any]:
    """Yield components from a Dash children tree."""
    if node is None or isinstance(node, (str, int, float)):
        return
    if isinstance(node, (list, tuple)):
        for item in node:
            yield from _walk_components(item)
        return
    yield node
    yield from _walk_components(getattr(node, "children", None))


def _has_class(children: object, class_name: str) -> bool:
    """Return whether a component tree contains the CSS class."""
    return any(
        class_name in (getattr(c, "className", "") or "") for c in _walk_components(children)
    )


def _find_by_id(children: object, component_id: str) -> Any | None:
    """Return the component with the requested ID, if present."""
    return next(
        (c for c in _walk_components(children) if getattr(c, "id", None) == component_id),
        None,
    )


def _geodb_state(event: dict[str, Any] | None, running_action: str | None = None) -> dict[str, Any]:
    """Return GeoDB runner state as the browser receives it."""
    return {"version": 2, "running_action": running_action, "event": event}


@pytest.mark.parametrize(
    "modal_state_data",
    [
        pytest.param(None, id="modal_closed"),
        pytest.param(
            {"screen": "menu_about", "t": "2026-01-01T00:00:00", "payload": {}},
            id="different_screen",
        ),
    ],
)
def test_render_geodb_status_returns_none_when_geodb_screen_not_open(
    tmp_path: Path, modal_state_data: dict[str, object] | None
) -> None:
    """Ignore GeoDB events when its management screen is not open."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        children = app._render_geodb_status(
            _geodb_state({"action": "update", "response": _ACTIVE_MAXMIND_STATUS}),
            modal_state_data,
        )
        assert children is None
    finally:
        app.close()


def test_render_geodb_status_renders_result_without_a_loading_placeholder(
    tmp_path: Path,
) -> None:
    """Render completed GeoDB events without the modal loading placeholder."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.geodb.local_status = MagicMock(return_value=_ACTIVE_MAXMIND_STATUS)
        app.model.geoinfo = MagicMock(provider="maxmind")
        modal_state = {
            "screen": app.SCR_GEODB_MANAGEMENT,
            "t": "2026-01-01T00:00:00",
            "payload": {},
        }
        geodb_event = {
            "action": "update",
            "response": {
                **_ACTIVE_MAXMIND_STATUS,
                "message": "Databases are already up to date",
                "error": None,
                "update_available": "no",
                "checked_at": "2026-01-01T00:00:05",
            },
        }

        children = app._render_geodb_status(_geodb_state(geodb_event), modal_state)

        assert children is not None
        assert not _has_class(children, "mx-spinner")
        assert not _has_class(children, "mx-modal-loading")
        status_node = _find_by_id(children, "geodb-status-text")
        assert status_node is not None
        assert status_node.children == "Databases are already up to date"
    finally:
        app.close()


def test_render_geodb_status_hides_stale_event_before_modal_opened(tmp_path: Path) -> None:
    """Ignore GeoDB events created before the current modal session."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.geodb.local_status = MagicMock(return_value=_ACTIVE_MAXMIND_STATUS)
        app.model.geoinfo = MagicMock(provider="maxmind")
        modal_state = {
            "screen": app.SCR_GEODB_MANAGEMENT,
            "t": "2026-01-01T00:00:10",
            "payload": {},
        }
        stale_event = {
            "action": "update",
            "response": {
                **_ACTIVE_MAXMIND_STATUS,
                "message": "Databases are already up to date",
                "error": None,
                "checked_at": "2026-01-01T00:00:00",
            },
        }

        children = app._render_geodb_status(_geodb_state(stale_event), modal_state)

        status_node = _find_by_id(children, "geodb-status-text")
        assert status_node is not None
        assert status_node.children == ""
    finally:
        app.close()


def test_render_geodb_status_shows_progress_and_disables_operations_while_running(
    tmp_path: Path,
) -> None:
    """Show the running operation's progress and disable the operation buttons."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        modal_state = {"screen": app.SCR_GEODB_MANAGEMENT, "t": "2026-01-01T00:00:00"}

        children = app._render_geodb_status(_geodb_state(None, "install_maxmind"), modal_state)

        status_text = _find_by_id(children, "geodb-status-text").children
        assert status_text == "Installing MaxMind GeoLite2…"
        for button_id in ("btn_install_dbip", "btn_install_maxmind", "btn_check_databases"):
            assert _find_by_id(children, button_id).disabled is True
        install_button = _find_by_id(children, "btn_install_dbip")
        assert getattr(install_button, "data-progress") == "Installing DB-IP Lite…"
    finally:
        app.close()


def test_render_geodb_status_shows_only_progress_while_installing_dbip(
    tmp_path: Path,
) -> None:
    """Show only the title and progress line while DB-IP installs without a provider."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        modal_state = {"screen": app.SCR_GEODB_MANAGEMENT, "t": "2026-01-01T00:00:00"}

        children = app._render_geodb_status(_geodb_state(None, "install_dbip"), modal_state)

        status = _find_by_id(children, "geodb-status-text")
        assert status.children == "Installing DB-IP Lite…"
        assert status.className == "mx-status__value geodb-running"
        for element_id in (
            "btn_install_dbip",
            "btn_install_maxmind",
            "btn_check_databases",
            "input_maxmind_account_id",
        ):
            assert _find_by_id(children, element_id) is None
    finally:
        app.close()


def test_render_geodb_status_skips_the_closing_startup_modal(tmp_path: Path) -> None:
    """Render nothing for a closing startup modal; render a menu-opened modal."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.geodb.local_status = MagicMock(return_value=_ACTIVE_MAXMIND_STATUS)
        app.model.geoinfo = MagicMock(provider="maxmind")
        menu_modal = {"screen": app.SCR_GEODB_MANAGEMENT, "t": "2026-01-01T00:00:00"}
        startup_modal = {**menu_modal, "payload": {"is_startup": True}}

        assert app._render_geodb_status(_geodb_state(None), startup_modal) is None
        assert app._render_geodb_status(_geodb_state(None), menu_modal) is not None
    finally:
        app.close()


def test_render_geodb_status_offers_a_switch_and_reports_a_failed_reload(tmp_path: Path) -> None:
    """Offer a switch for open DB-IP readers; report a different disk pair and disable Update."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.geodb.local_status = MagicMock(return_value=_ACTIVE_MAXMIND_STATUS)
        app.model.geoinfo = MagicMock(provider="dbip")
        modal_state = {"screen": app.SCR_GEODB_MANAGEMENT, "t": "2026-01-01T00:00:00"}

        children = app._render_geodb_status(_geodb_state(None), modal_state)

        status = _find_by_id(children, "geodb-status-text")
        assert status.children == "Databases could not be loaded. Recheck databases."
        assert status.className == "mx-status__value mx-status__value--error"
        assert _find_by_id(children, "btn_install_maxmind").children == "Switch to MaxMind GeoLite2"
        assert _find_by_id(children, "input_maxmind_account_id") is not None
        assert _find_by_id(children, "btn_update_databases").disabled is True
    finally:
        app.close()


def test_render_geodb_status_shows_switch_progress(tmp_path: Path) -> None:
    """Show switching progress when an install runs while another provider is active."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.geodb.local_status = MagicMock(return_value=_ACTIVE_MAXMIND_STATUS)
        app.model.geoinfo = MagicMock(provider="maxmind")
        modal_state = {"screen": app.SCR_GEODB_MANAGEMENT, "t": "2026-01-01T00:00:00"}

        children = app._render_geodb_status(_geodb_state(None, "install_dbip"), modal_state)

        assert _find_by_id(children, "geodb-status-text").children == "Switching to DB-IP Lite…"
        switch_button = _find_by_id(children, "btn_install_dbip")
        assert switch_button.children == "Switch to DB-IP Lite"
        assert switch_button.disabled is True
        assert getattr(switch_button, "data-progress") == "Switching to DB-IP Lite…"
    finally:
        app.close()


def test_layout_shows_a_failed_auto_install_with_retry(tmp_path: Path) -> None:
    """Show the failed DB-IP install as an error with Retry on a page loaded after it."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        failure = {
            "action": "install_dbip",
            "response": {
                "message": "Unable to download DB-IP Lite databases",
                "error": "download_failed",
                "checked_at": "2026-01-01T00:00:05",
            },
        }
        app.geodb_runner.state = MagicMock(return_value=_geodb_state(failure))

        layout = app.app.layout()

        assert _find_by_id(layout, "btn_install_dbip").children == "Retry installation"
        status = _find_by_id(layout, "geodb-status-text")
        assert status.children == "Error: Unable to download DB-IP Lite databases"
        assert status.className == "mx-status__value mx-status__value--error"
    finally:
        app.close()


@pytest.mark.parametrize(
    ("has_credentials", "error", "expected_open"),
    [
        pytest.param(False, None, None, id="no-stored-credentials"),
        pytest.param(True, None, False, id="stored-credentials"),
        pytest.param(True, "credentials_invalid", True, id="rejected-credentials"),
    ],
)
def test_render_geodb_status_places_maxmind_credentials(
    tmp_path: Path, has_credentials: bool, error: str | None, expected_open: bool | None
) -> None:
    """Show empty fields directly, or behind Change credentials opened after a rejection."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.geodb.local_status = MagicMock(return_value=_ACTIVE_MAXMIND_STATUS)
        app.model.geoinfo = MagicMock(provider="maxmind")
        app._has_maxmind_credentials = has_credentials
        modal_state = {"screen": app.SCR_GEODB_MANAGEMENT, "t": "2026-01-01T00:00:00"}
        rejection = {
            "action": "update",
            "response": {
                **_ACTIVE_MAXMIND_STATUS,
                "message": "Invalid MaxMind credentials.",
                "error": error,
                "checked_at": "2026-01-01T00:00:05",
            },
        }

        children = app._render_geodb_status(_geodb_state(rejection if error else None), modal_state)

        sections = [c for c in _walk_components(children) if isinstance(c, html.Details)]
        assert [section.open for section in sections] == (
            [] if expected_open is None else [expected_open]
        )
        license_key = _find_by_id(children, "input_maxmind_license_key")
        assert license_key.type == "password"
        assert license_key.value == ""
        assert "Click Update databases to apply new credentials." in repr(children)
    finally:
        app.close()


def test_failed_geodb_operation_publishes_an_error_and_frees_the_runner(tmp_path: Path) -> None:
    """Publish an error event and leave the runner idle when an operation raises."""
    app = TapMap(_runtime_ctx(tmp_path))
    release = threading.Event()
    try:

        def _raise() -> GeoDbResponse:
            """Fail like an unexpected error in an operation, once released."""
            release.wait(timeout=5)
            raise RuntimeError("unexpected")

        app._start_geodb_operation("update", _raise)
        update_thread = next(t for t in threading.enumerate() if t.name == "geodb-update")
        release.set()
        update_thread.join(timeout=5)

        state = app.geodb_runner.state()
        assert state["running_action"] is None
        assert state["event"]["response"]["error"] == "operation_failed"
    finally:
        release.set()
        app.close()


def _callback_by_outputs_and_input(
    app: TapMap, outputs: set[tuple[str, str]], input_id: tuple[str, str]
) -> dict[str, Any]:
    """Return the callback matching the requested outputs and input."""
    matches = []
    for spec in app.app.callback_map.values():
        raw_output = spec["output"]
        items = raw_output if isinstance(raw_output, list) else [raw_output]
        ids = {(o.component_id, o.component_property) for o in items}
        if ids != outputs:
            continue
        input_ids = {(i["id"], i["property"]) for i in spec["inputs"]}
        if input_id in input_ids:
            matches.append(spec)
    assert len(matches) == 1, (
        f"expected exactly one callback with outputs {outputs} and input {input_id}, "
        f"found {len(matches)}"
    )
    return matches[0]


def _run_callback(spec: dict[str, Any], triggered: dict[str, Any], *args: Any) -> Any:
    """Call a registered callback's function with a single triggered input."""
    context = copy_context()

    def run() -> Any:
        """Set the Dash callback context and invoke the callback."""
        context_value.set(AttributeDict(triggered_inputs=[triggered]))
        return spec["callback"].__wrapped__(*args)

    return context.run(run)


_RESET_RELAYOUT = {
    "geo.fitbounds": False,
    "geo.projection.scale": 1,
    "geo.center.lon": 0,
    "geo.center.lat": 0,
    "geo.projection.rotation.lon": 0,
}


@pytest.mark.parametrize(
    ("relayout_data", "expected"),
    [
        (_RESET_RELAYOUT, (None, None, None)),
        (
            {"geo.center.lon": 10.5, "geo.center.lat": 59.9, "geo.projection.scale": 2},
            (dash.no_update, dash.no_update, dash.no_update),
        ),
        ({"geo.projection.scale": 4}, (dash.no_update, dash.no_update, dash.no_update)),
        (None, (dash.no_update, dash.no_update, dash.no_update)),
    ],
)
def test_map_reset_callback_clears_map_state_only_on_reset(
    tmp_path: Path, relayout_data: Any, expected: tuple[Any, Any, Any]
) -> None:
    """Clear selection, fit state and relayout data on Reset; preserve them for other events."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        spec = _callback_by_outputs_and_input(
            app,
            {("selected_country", "data"), ("camera_mode", "data"), ("map", "relayoutData")},
            ("map", "relayoutData"),
        )

        result = _run_callback(
            spec, {"prop_id": "map.relayoutData", "value": relayout_data}, relayout_data
        )

        assert result == expected
    finally:
        app.close()


_FIT_KEY_ACTION = {"action": ACTION_ZOOM_CONNECTIONS, "t": "2026-10-23T12:00:00"}


@pytest.mark.parametrize(
    ("input_id", "value", "key_action"),
    [
        pytest.param(("key_action", "data"), _FIT_KEY_ACTION, _FIT_KEY_ACTION, id="key-action"),
        pytest.param(("menu_fit_connections", "n_clicks"), 1, None, id="menu"),
    ],
)
def test_fit_connections_toggles_and_clears_selected_country(
    tmp_path: Path, input_id: tuple[str, str], value: Any, key_action: Any
) -> None:
    """Fit on the first activation and return to the default view on the next."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        spec = _callback_by_outputs_and_input(
            app, {("selected_country", "data"), ("camera_mode", "data")}, input_id
        )
        triggered = {"prop_id": ".".join(input_id), "value": value}

        assert _run_callback(spec, triggered, key_action, 1, [], "NO", None) == (
            None,
            "connections",
        )
        assert _run_callback(spec, triggered, key_action, 1, [], None, "connections") == (
            None,
            None,
        )
    finally:
        app.close()


def test_fit_connections_menu_item_precedes_technical_details_and_closes_menu(
    tmp_path: Path,
) -> None:
    """Place the item directly above Technical details and close the menu when selected."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        items = _find_by_id(app.app.layout(), "menu_panel").children
        ids = [getattr(item, "id", None) for item in items]
        index = ids.index("menu_fit_connections")
        assert items[index].children == "Fit connections (Z)"
        assert ids[index + 1] == "menu_technical_details"

        spec = _callback_by_outputs_and_input(
            app,
            {("menu_open", "data"), ("insights_on", "data"), ("technical_details_on", "data")},
            ("menu_fit_connections", "n_clicks"),
        )
        inputs = [None] * len(spec["inputs"])
        triggered = {"prop_id": "menu_fit_connections.n_clicks", "value": 1}

        result = _run_callback(spec, triggered, *inputs, True, False, False)

        assert result == (False, dash.no_update, dash.no_update)
    finally:
        app.close()


def _run_status_bar(
    app: TapMap, status_flash: dict[str, Any] | None = None
) -> tuple[str, bool, Any]:
    """Run the status bar callback for a flash change.

    Return the status text, the age warning hidden state, and the attribution content.
    """
    spec = _callback_by_outputs_and_input(
        app,
        {
            ("status_text", "children"),
            ("btn_geodb_age_warning", "hidden"),
            ("status_geo_attribution", "children"),
        },
        ("status_flash", "data"),
    )
    counts = {"sock": 0, "serv": 0, "map": 0, "unm": 0, "loc": 0}
    triggered = {"prop_id": "status_flash.data", "value": status_flash}
    return _run_callback(spec, triggered, None, counts, status_flash)


@pytest.mark.parametrize(
    ("provider", "expected_link"),
    [
        pytest.param("dbip", ("DB-IP", "https://db-ip.com"), id="dbip"),
        pytest.param("maxmind", ("MaxMind", "https://www.maxmind.com"), id="maxmind"),
        pytest.param("none", None, id="none"),
    ],
)
def test_status_bar_shows_the_attribution_of_the_open_provider(
    tmp_path: Path, provider: str, expected_link: tuple[str, str] | None
) -> None:
    """Show the open provider's attribution and link, or the hint without a provider."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.model.geoinfo = MagicMock(provider=provider, oldest_build_epoch=None)

        _text, _is_warning_hidden, attribution = _run_status_bar(app)

        if expected_link is None:
            assert attribution == "No GeoIP database \u2013 press G"
        else:
            prefix, link = attribution
            assert prefix == "IP Geolocation by "
            assert (link.children, link.href) == expected_link
    finally:
        app.close()


def test_status_bar_attribution_follows_the_provider_and_stays_during_a_flash(
    tmp_path: Path,
) -> None:
    """Keep the attribution beside a flash message and switch it with the open provider."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.model.geoinfo = MagicMock(provider="dbip", oldest_build_epoch=None)
        text, _is_warning_hidden, attribution = _run_status_bar(
            app, {"message": "Clearing cache..."}
        )
        assert text == "Clearing cache..."
        assert attribution[1].children == "DB-IP"

        app.model.geoinfo = MagicMock(provider="maxmind", oldest_build_epoch=None)
        _text, _is_warning_hidden, attribution = _run_status_bar(app)

        assert attribution[1].children == "MaxMind"
    finally:
        app.close()


_GEODB_AGE_WARNING = "GeoIP databases are more than 30 days old."


def test_layout_places_a_hidden_age_warning_button_before_the_attribution(
    tmp_path: Path,
) -> None:
    """Keep the accessible warning button in the layout, hidden, directly before the attribution."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        status_bar = _find_by_id(app.app.layout(), "status_bar")

        status_text, geo = status_bar.children
        warning, attribution = geo.children
        assert status_text.id == "status_text"
        assert geo.className == "status-bar__geo"
        assert attribution.id == "status_geo_attribution"
        assert isinstance(warning, html.Button)
        assert warning.id == "btn_geodb_age_warning"
        assert warning.hidden is True
        assert warning.title == _GEODB_AGE_WARNING
        assert getattr(warning, "aria-label") == (
            f"{_GEODB_AGE_WARNING} Open GeoIP Database Management."
        )
    finally:
        app.close()


def _fake_reader(build_epoch: int) -> SimpleNamespace:
    """Return a MaxMind reader stand-in with the given metadata build epoch."""
    return SimpleNamespace(
        metadata=lambda: SimpleNamespace(build_epoch=build_epoch),
        get=lambda _ip: None,
        close=lambda: None,
    )


def test_geodb_age_warning_follows_the_open_pair(monkeypatch, tmp_path: Path) -> None:
    """Show the status bar warning only while an outdated pair is open; keep text and link."""
    now_s = int(time.time())
    old_dbip, fresh_maxmind = _pair(tmp_path, "dbip"), _pair(tmp_path, "maxmind")
    readers = {
        old_dbip.city_db: _fake_reader(now_s - 31 * _DAY_S),
        old_dbip.asn_db: _fake_reader(now_s),
        fresh_maxmind.city_db: _fake_reader(now_s),
        fresh_maxmind.asn_db: _fake_reader(now_s),
    }
    monkeypatch.setattr("tapmap.model.geoinfo.maxminddb.open_database", readers.__getitem__)
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app._activate_geodb_pair(old_dbip)
        text, is_warning_hidden, attribution = _run_status_bar(
            app, {"message": "Clearing cache..."}
        )
        assert is_warning_hidden is False
        assert text == "Clearing cache..."
        assert attribution[1].children == "DB-IP"

        app._activate_geodb_pair(fresh_maxmind)
        assert _run_status_bar(app)[1] is True

        app.model.geoinfo.close()
        _text, is_warning_hidden, attribution = _run_status_bar(app)
        assert is_warning_hidden is True
        assert attribution == "No GeoIP database \N{EN DASH} press G"
    finally:
        app.close()


def test_geodb_modal_keeps_the_age_warning_apart_from_a_failed_operation(
    tmp_path: Path,
) -> None:
    """Place the warning below the heading and before the cards, separate from an error."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.geodb.local_status = MagicMock(return_value=_ACTIVE_MAXMIND_STATUS)
        app.model.geoinfo = MagicMock(provider="maxmind")
        modal_state = {"screen": app.SCR_GEODB_MANAGEMENT, "t": "2026-01-01T00:00:00"}
        failure = {
            "action": "update",
            "response": {
                **_ACTIVE_MAXMIND_STATUS,
                "message": "Unable to check for database updates",
                "error": "remote_check_failed",
                "checked_at": "2026-01-01T00:00:05",
            },
        }

        children = app._render_geodb_status(_geodb_state(failure), modal_state)

        heading, warning, cards = children[:3]
        assert heading.children == "GeoIP Database Management"
        assert (warning.children, warning.className) == (
            _GEODB_AGE_WARNING,
            "mx-geodb-age-warning",
        )
        assert cards.className == "mx-geodb-choices"
        status = _find_by_id(children, "geodb-status-text")
        assert status.children == "Error: Unable to check for database updates"
    finally:
        app.close()


def test_stylesheet_shows_the_modal_age_warning_only_with_the_status_bar_button() -> None:
    """Keep the modal warning hidden unless the status bar warning button is visible."""
    css = (Path(app_module.__file__).parent / "assets" / "styles.css").read_text(encoding="utf-8")
    shown = r"\.app:has\(#btn_geodb_age_warning:not\(\[hidden\]\)\)\s+\.mx-geodb-age-warning"

    assert re.search(shown + r"\s*\{[^}]*display:\s*block", css)
    assert re.search(r"^\.mx-geodb-age-warning\s*\{[^}]*display:\s*none", css, re.MULTILINE)


def test_age_warning_click_opens_geodb_management(tmp_path: Path) -> None:
    """Open GeoIP Database Management when the status bar warning button is clicked."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        spec = _callback_by_outputs_and_input(
            app, {("modal_state", "data")}, ("btn_geodb_age_warning", "n_clicks")
        )
        # Every other input and state is None; the warning route does not read them.
        values = {"btn_geodb_age_warning": 1}
        args = [values.get(item["id"]) for item in [*spec["inputs"], *spec["state"]]]
        triggered = {"prop_id": "btn_geodb_age_warning.n_clicks", "value": 1}

        opened = _run_callback(spec, triggered, *args)

        assert opened["screen"] == app.SCR_GEODB_MANAGEMENT
        assert opened["payload"] == {}
    finally:
        app.close()


_STARTUP_MODAL = {"screen": TapMap.SCR_GEODB_MANAGEMENT, "t": "", "payload": {"is_startup": True}}
_MANUAL_MODAL = {"screen": TapMap.SCR_GEODB_MANAGEMENT, "t": "", "payload": {}}


def _run_modal_controller_on_geodb_state(
    app: TapMap, modal_state: dict[str, Any], geodb_state: dict[str, Any]
) -> Any:
    """Run the modal controller for a GeoDB state change and return the new modal state."""
    spec = _callback_by_outputs_and_input(app, {("modal_state", "data")}, ("geodb_state", "data"))
    # Every other input and state is None; the GeoDB branch does not read them.
    values = {"geodb_state": geodb_state, "modal_state": modal_state}
    args = [values.get(item["id"]) for item in [*spec["inputs"], *spec["state"]]]
    triggered = {"prop_id": "geodb_state.data", "value": geodb_state}
    return _run_callback(spec, triggered, *args)


def test_startup_geodb_modal_closes_once_an_operation_opens_a_pair(tmp_path: Path) -> None:
    """Close the startup modal when the runner is idle and a pair is open."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.model.geoinfo = MagicMock(provider="dbip")

        result = _run_modal_controller_on_geodb_state(app, _STARTUP_MODAL, _geodb_state(None))

        assert result is None
    finally:
        app.close()


@pytest.mark.parametrize(
    ("modal_state", "running_action", "provider"),
    [
        pytest.param(_STARTUP_MODAL, "install_dbip", "none", id="startup-install-running"),
        pytest.param(_STARTUP_MODAL, None, "none", id="startup-install-failed"),
        pytest.param(_MANUAL_MODAL, None, "dbip", id="manually-opened"),
    ],
)
def test_geodb_modal_stays_open_otherwise(
    tmp_path: Path, modal_state: dict[str, Any], running_action: str | None, provider: str
) -> None:
    """Keep the modal while an operation runs, without an open pair, or when opened manually."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        app.model.geoinfo = MagicMock(provider=provider)

        with pytest.raises(PreventUpdate):
            _run_modal_controller_on_geodb_state(
                app, modal_state, _geodb_state(None, running_action)
            )
    finally:
        app.close()


def test_modal_shell_does_not_have_geodb_state_as_an_input(tmp_path: Path) -> None:
    """Keep GeoDB state changes from triggering the modal loading shell."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        spec = _callback_by_outputs_and_input(
            app,
            {
                ("modal_overlay", "className"),
                ("modal_body", "children"),
                ("modal_body", "className"),
                ("modal_content_request", "data"),
            },
            ("modal_state", "data"),
        )
        input_ids = {(i["id"], i["property"]) for i in spec["inputs"]}
        state_ids = {(i["id"], i["property"]) for i in spec["state"]}

        assert ("geodb_state", "data") not in input_ids
        assert input_ids == {("modal_state", "data")}
        assert ("geodb_state", "data") in state_ids
    finally:
        app.close()


def test_geodb_status_renderer_reacts_to_geodb_state_only(tmp_path: Path) -> None:
    """Trigger GeoDB status rendering only from GeoDB state changes."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        spec = _callback_by_outputs_and_input(
            app, {("modal_body", "children")}, ("geodb_state", "data")
        )
        input_ids = {(i["id"], i["property"]) for i in spec["inputs"]}
        state_ids = {(i["id"], i["property"]) for i in spec["state"]}

        assert input_ids == {("geodb_state", "data")}
        assert ("modal_state", "data") in state_ids
    finally:
        app.close()


def _app_for_runtime_info(tmp_path: Path) -> TapMap:
    """Build a minimal TapMap instance for runtime-info tests."""
    app = object.__new__(TapMap)
    app.runtime = _runtime_ctx(tmp_path)
    app.geodb = MagicMock()
    app.geodb.local_status.return_value = {"provider": "none", "local_display_date": "-"}
    app.model = SimpleNamespace(geoinfo=SimpleNamespace(provider="none", enabled=False))
    app._public_ip_cached = None
    app._auto_geo_cached = {}
    app.my_location = []
    app.desktop_notification_channel = None
    return app


def test_build_runtime_info_reports_mqtt_unconfigured_when_no_config_file(
    tmp_path: Path,
) -> None:
    """With no mqtt.json in the app data directory, MQTT reads as unconfigured."""
    app = _app_for_runtime_info(tmp_path)

    info = app._build_runtime_info()

    assert info["mqtt_configured"] is False
    assert info["mqtt_host"] is None
    assert info["mqtt_port"] is None
    assert info["mqtt_topic"] is None
    assert info["mqtt_tls"] is None


def test_build_runtime_info_reports_mqtt_config_without_leaking_credentials(
    tmp_path: Path,
) -> None:
    """A configured mqtt.json surfaces host/port/topic/tls but never the stored credentials."""
    app = _app_for_runtime_info(tmp_path)
    save_mqtt_config(
        mqtt_config_path(tmp_path),
        MqttConfig(
            host="192.0.2.1",
            port=8883,
            topic="tapmap/events",
            tls=True,
            username="secret-user",
            password="secret-pass",
        ),
    )

    info = app._build_runtime_info()

    assert info["mqtt_configured"] is True
    assert info["mqtt_host"] == "192.0.2.1"
    assert info["mqtt_port"] == 8883
    assert info["mqtt_topic"] == "tapmap/events"
    assert info["mqtt_tls"] is True
    assert info["notification_learning_days"] == app.runtime.notification_learning_days
    assert "secret-user" not in info.values()
    assert "secret-pass" not in info.values()


def test_build_runtime_info_reports_the_provider_of_the_open_readers(tmp_path: Path) -> None:
    """Report the GeoInfo provider, with the disk date only when it is the same provider."""
    app = _app_for_runtime_info(tmp_path)
    app.model = SimpleNamespace(geoinfo=SimpleNamespace(provider="dbip", enabled=True))

    app.geodb.local_status.return_value = {"provider": "dbip", "local_display_date": "2026-12-01"}
    info = app._build_runtime_info()

    assert info["geo_provider"] == "dbip"
    assert info["geoinfo_enabled"] is True
    assert info["geo_database_date"] == "2026-12-01"

    app.geodb.local_status.return_value = {
        "provider": "maxmind",
        "local_display_date": "2026-11-28",
    }
    assert app._build_runtime_info()["geo_database_date"] is None


def test_build_runtime_info_reports_installed_dash_version(tmp_path: Path) -> None:
    """Verify reported Dash version."""
    app = _app_for_runtime_info(tmp_path)

    info = app._build_runtime_info()

    assert info["dash_version"] == dash.__version__


def test_build_runtime_info_reports_desktop_notifications_unavailable_without_a_channel(
    tmp_path: Path,
) -> None:
    """With no desktop notification channel, availability reads as False."""
    app = _app_for_runtime_info(tmp_path)
    app.desktop_notification_channel = None

    info = app._build_runtime_info()

    assert info["desktop_notifications_available"] is False


def test_build_runtime_info_reports_desktop_notifications_available_with_a_channel(
    tmp_path: Path,
) -> None:
    """With a desktop notification channel present, availability reads as True."""
    app = _app_for_runtime_info(tmp_path)
    app.desktop_notification_channel = SimpleNamespace(enabled=True)

    info = app._build_runtime_info()

    assert info["desktop_notifications_available"] is True


# SHA-256 of dist/TwemojiCountryFlags.woff2 in country-flag-emoji-polyfill 0.1.10,
# as recorded in third_party/THIRD_PARTY_NOTICES.md.
_FLAG_FONT_SHA256 = "9f04f14429bb6a9f415c7a4dd902a918d7e81a4f7526c415496fdb063954e3b8"


def test_flag_font_is_served_unmodified(tmp_path: Path) -> None:
    """Serve the bundled flag font from assets, matching the recorded checksum."""
    app = TapMap(_runtime_ctx(tmp_path))
    try:
        response = app.app.server.test_client().get("/assets/TwemojiCountryFlags.woff2")

        assert response.status_code == 200
        assert hashlib.sha256(response.data).hexdigest() == _FLAG_FONT_SHA256
    finally:
        app.close()
