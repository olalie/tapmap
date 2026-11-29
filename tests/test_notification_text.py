"""Tests for Significant Connection notification text."""

from __future__ import annotations

from typing import Any

from tapmap.notifications.text import _REASON_LABELS, _format_reasons, notification_text


def _event(**overrides: object) -> dict[str, Any]:
    """Return a Significant Connection event with defaults overridden by keyword arguments."""
    values: dict[str, object] = {
        "timestamp": "2026-09-08T12:00:00",
        "reasons": ["new_country"],
        "app_name": "Firefox",
        "country": "United States",
    }
    values.update(overrides)
    return values


def test_format_reasons_maps_known_reasons_to_labels() -> None:
    assert _format_reasons(["new_country", "new_app"]) == "New country, New application"


def test_every_significant_connection_reason_has_a_notification_label() -> None:
    """Require a notification label for every significance reason."""
    from tapmap.state import significance

    reasons = {
        significance.REASON_NEW_APP,
        significance.REASON_NEW_COUNTRY,
        significance.REASON_NEW_PROVIDER,
        significance.REASON_NEW_PORT,
        significance.REASON_VERIFICATION_FAILED,
    }

    assert reasons <= _REASON_LABELS.keys()


def test_notification_text_includes_app_name_and_country() -> None:
    title, body = notification_text(_event(app_name="Firefox", country="Germany"))

    assert "Firefox" not in title
    assert "New country" in title
    assert "Firefox" in body
    assert "Germany" in body


def test_notification_text_falls_back_for_missing_app_name_and_country() -> None:
    _title, body = notification_text(_event(app_name=None, country=None))

    assert "Unknown application" in body
    assert "an unknown location" in body
