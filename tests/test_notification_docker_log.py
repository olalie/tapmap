"""Tests for the Docker log notification channel."""

from __future__ import annotations

import pytest

from tapmap.notifications.docker_log import DockerLogNotificationChannel

_EVENT = {
    "timestamp": "2026-09-08T12:00:00",
    "reasons": ["new_country"],
    "app_name": "Firefox",
    "country": "Germany",
}


def test_enabled_channel_writes_one_prefixed_line_to_stdout(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An enabled channel writes one prefixed line to stdout and nothing to stderr."""
    channel = DockerLogNotificationChannel(enabled=True)

    channel.send(_EVENT)

    captured = capsys.readouterr()
    assert captured.out == "TAPMAP NOTIFICATION: New country: Firefox — Germany\n"
    assert captured.err == ""


def test_disabled_channel_writes_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    """A disabled channel writes nothing to stdout or stderr."""
    channel = DockerLogNotificationChannel(enabled=False)

    channel.send(_EVENT)

    assert capsys.readouterr() == ("", "")
