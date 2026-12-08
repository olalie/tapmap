"""Test status line rendering."""

from tapmap.state import status_line

_COUNTS = {"sock": 3, "serv": 2, "map": 1, "unm": 0, "loc": 1}
_CACHE_TEXT = "SOCK 3 SERV 2 MAP 1 UNM 0 LOC 1"


def test_render_status_text_returns_flash_message_when_present() -> None:
    """Return the flash message when present."""
    result = status_line.render_status_text(
        snapshot=None,
        status_cache_data=_COUNTS,
        status_flash={"message": "Clearing cache..."},
        myloc_label="Oslo",
        to_int=int,
    )

    assert result == "Clearing cache..."


def test_render_status_text_returns_wait_status_when_snapshot_is_missing() -> None:
    """Return WAIT status when snapshot is missing."""
    result = status_line.render_status_text(
        snapshot=None,
        status_cache_data=_COUNTS,
        status_flash=None,
        myloc_label="Oslo",
        to_int=int,
    )

    assert result == (
        "STATUS: WAIT | "
        "LIVE: TCP 0 EST 0 LST 0 UDP R 0 B 0 | "
        f"CACHE: {_CACHE_TEXT} | "
        "UPDATED: --:--:-- | "
        "MYLOC: Oslo"
    )


def test_render_status_text_returns_error_status() -> None:
    """Return ERROR status when snapshot has error."""
    result = status_line.render_status_text(
        snapshot={"error": "boom"},
        status_cache_data=_COUNTS,
        status_flash=None,
        myloc_label="Oslo",
        to_int=int,
    )

    assert result == (
        "STATUS: ERROR | "
        "LIVE: TCP 0 EST 0 LST 0 UDP R 0 B 0 | "
        f"CACHE: {_CACHE_TEXT} | "
        "UPDATED: --:--:-- | "
        "MYLOC: Oslo"
    )


def test_render_status_text_returns_ok_status_when_snapshot_has_no_error() -> None:
    """Return OK status when snapshot has no error."""
    snapshot = {
        "stats": {
            "live_tcp_total": "10",
            "live_tcp_established": "4",
            "live_tcp_listen": "2",
            "live_udp_remote": "3",
            "live_udp_bound": "1",
            "updated": "10:15:30",
        }
    }

    result = status_line.render_status_text(
        snapshot=snapshot,
        status_cache_data=_COUNTS,
        status_flash=None,
        myloc_label="Oslo",
        to_int=int,
    )

    assert result == (
        "STATUS: OK | "
        "LIVE: TCP 10 EST 4 LST 2 UDP R 3 B 1 | "
        f"CACHE: {_CACHE_TEXT} | "
        "UPDATED: 10:15:30 | "
        "MYLOC: Oslo"
    )


def test_render_status_text_uses_default_updated_when_stats_updated_is_missing() -> None:
    """Keep the default updated value when stats.updated is missing."""
    snapshot = {
        "stats": {
            "live_tcp_total": "1",
            "live_tcp_established": "1",
            "live_tcp_listen": "0",
            "live_udp_remote": "0",
            "live_udp_bound": "0",
        }
    }

    result = status_line.render_status_text(
        snapshot=snapshot,
        status_cache_data=_COUNTS,
        status_flash=None,
        myloc_label="Oslo",
        to_int=int,
    )

    assert result == (
        "STATUS: OK | "
        "LIVE: TCP 1 EST 1 LST 0 UDP R 0 B 0 | "
        f"CACHE: {_CACHE_TEXT} | "
        "UPDATED: --:--:-- | "
        "MYLOC: Oslo"
    )
