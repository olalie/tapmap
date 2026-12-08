"""Tests for the CACHE counters and the cache export."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest

from tapmap.state import status_cache, status_line
from tapmap.state.status_cache import StatusCache, format_counts

_EMPTY: dict[str, Any] = {}


def _item(ip: str, port: int = 443, **overrides: Any) -> dict[str, Any]:
    """Return a snapshot connection with the fields StatusCache reads."""
    item = {"ip": ip, "port": port, "proto": "tcp", "pid": 100, "service_scope": "PUBLIC"}
    item.update(overrides)
    return item


def _entries(**services: list[str]) -> dict[str, dict[str, Any]]:
    """Return cache entries keyed "ip|443" with the given protocols."""
    return {f"{ip}|443": {"protocols": protocols} for ip, protocols in services.items()}


def _set_clock(monkeypatch: pytest.MonkeyPatch, timestamp: float) -> None:
    """Make StatusCache read timestamp as the current time."""
    clock = SimpleNamespace(now=lambda: datetime.fromtimestamp(timestamp))
    monkeypatch.setattr(status_cache, "datetime", clock)


def test_sockets_are_counted_by_protocol_and_owner() -> None:
    """Count one socket per (proto, IP, port, PID or process), across repeated updates."""
    cache = StatusCache()
    items = [
        _item("8.8.8.8", pid=10),
        _item("8.8.8.8", pid=20),
        _item("8.8.8.8", proto="udp", pid=10),
        _item("8.8.8.8", pid=None, process_name="dns"),
    ]
    mapped = _entries(**{"8.8.8.8": ["tcp", "udp"]})

    cache.update(items, mapped_cache=mapped, unmapped_cache=_EMPTY)
    cache.update(items, mapped_cache=mapped, unmapped_cache=_EMPTY)

    assert cache.counts(mapped_cache=mapped, unmapped_cache=_EMPTY)["sock"] == 4


def test_counts_services_from_the_caches_and_local_records() -> None:
    """Count MAP and UNM from the caches, LOC from LAN/LOCAL records, SERV as their sum."""
    cache = StatusCache()
    mapped = _entries(**{"8.8.8.8": ["tcp", "udp"]})
    unmapped = _entries(**{"203.0.113.7": ["tcp"]})
    cache.update(
        [
            _item("8.8.8.8"),
            _item("8.8.8.8", proto="udp"),
            _item("203.0.113.7"),
            _item("192.168.1.10", port=445, service_scope="LAN"),
            _item("127.0.0.1", port=8000, service_scope="LOCAL"),
            _item("127.0.0.1", port=8000, proto="udp", service_scope="LOCAL"),
        ],
        mapped_cache=mapped,
        unmapped_cache=unmapped,
    )

    counts = cache.counts(mapped_cache=mapped, unmapped_cache=unmapped)

    assert counts == {"sock": 6, "serv": 6, "map": 2, "unm": 1, "loc": 3}


def test_update_skips_unknown_scope() -> None:
    """Leave connections with UNKNOWN scope out of the counters."""
    cache = StatusCache()

    cache.update(
        [_item("5.6.7.8", service_scope="UNKNOWN")], mapped_cache=_EMPTY, unmapped_cache=_EMPTY
    )

    assert cache.counts(mapped_cache=_EMPTY, unmapped_cache=_EMPTY) == {
        "sock": 0,
        "serv": 0,
        "map": 0,
        "unm": 0,
        "loc": 0,
    }


def test_sockets_stay_when_a_service_moves_from_unmapped_to_mapped() -> None:
    """Keep a service's sockets when it leaves Unmapped for the map cache."""
    cache = StatusCache(cache_retention_min=1)
    unmapped = _entries(**{"8.8.8.8": ["tcp"]})
    cache.update([_item("8.8.8.8")], mapped_cache=_EMPTY, unmapped_cache=unmapped)
    mapped = _entries(**{"8.8.8.8": ["tcp"]})

    cache.update([], mapped_cache=mapped, unmapped_cache=_EMPTY)

    counts = cache.counts(mapped_cache=mapped, unmapped_cache=_EMPTY)
    assert (counts["sock"], counts["map"], counts["unm"]) == (1, 1, 0)


@pytest.mark.parametrize(
    ("retention_min", "expected_sock", "expected_loc"),
    [
        pytest.param(1, 1, 0, id="retention"),
        pytest.param(0, 3, 1, id="retention-disabled"),
    ],
)
def test_retention_prunes_local_services_and_sockets_of_removed_services(
    monkeypatch: pytest.MonkeyPatch, retention_min: int, expected_sock: int, expected_loc: int
) -> None:
    """Drop LAN/LOCAL services past retention and sockets whose service left the caches."""
    cache = StatusCache(cache_retention_min=retention_min)
    mapped = _entries(**{"8.8.8.8": ["tcp"], "1.1.1.1": ["tcp"]})
    _set_clock(monkeypatch, 1_800_000_000.0)
    cache.update(
        [_item("8.8.8.8"), _item("1.1.1.1"), _item("127.0.0.1", port=8000, service_scope="LOCAL")],
        mapped_cache=mapped,
        unmapped_cache=_EMPTY,
    )
    if retention_min:
        # Two minutes later, only 8.8.8.8 is still seen; the map cache has pruned 1.1.1.1.
        del mapped["1.1.1.1|443"]
    _set_clock(monkeypatch, 1_800_000_120.0)

    cache.update([_item("8.8.8.8")], mapped_cache=mapped, unmapped_cache=_EMPTY)

    counts = cache.counts(mapped_cache=mapped, unmapped_cache=_EMPTY)
    assert (counts["sock"], counts["loc"]) == (expected_sock, expected_loc)


def test_clear_removes_sockets_and_local_services() -> None:
    """Leave no sockets or LAN/LOCAL services after clear."""
    cache = StatusCache()
    cache.update(
        [_item("8.8.8.8"), _item("127.0.0.1", port=8000, service_scope="LOCAL")],
        mapped_cache=_entries(**{"8.8.8.8": ["tcp"]}),
        unmapped_cache=_EMPTY,
    )

    cache.clear()

    counts = cache.counts(mapped_cache=_EMPTY, unmapped_cache=_EMPTY)
    assert (counts["sock"], counts["loc"]) == (0, 0)


def test_status_line_and_export_show_the_same_counters() -> None:
    """Show the same CACHE text in the status line and the cache export header."""
    counts = {"sock": 3, "serv": 2, "map": 1, "unm": 0, "loc": 1}

    status = status_line.render_status_text(
        snapshot=None, status_cache_data=counts, status_flash=None, myloc_label="Oslo", to_int=int
    )
    export = StatusCache.format_ui_cache_text({}, counts, header="HDR")

    assert format_counts(counts) == "SOCK 3 SERV 2 MAP 1 UNM 0 LOC 1"
    assert "CACHE: SOCK 3 SERV 2 MAP 1 UNM 0 LOC 1 |" in status
    assert "CACHE: SOCK 3 SERV 2 MAP 1 UNM 0 LOC 1\n" in export


_ZERO_COUNTS = {"sock": 0, "serv": 0, "map": 0, "unm": 0, "loc": 0}


def test_format_ui_cache_text_empty_cache_uses_default_title() -> None:
    """Default header contains the UI CACHE title."""
    text = StatusCache.format_ui_cache_text({}, _ZERO_COUNTS)

    assert "\nUI CACHE (" in text
    assert "Cache entries: 0" in text


def test_format_ui_cache_text_custom_header_replaces_default() -> None:
    """Custom header replaces the default title line."""
    header = "TapMap Cache Export\nGenerated: 2026-01-01 00:00:00"
    text = StatusCache.format_ui_cache_text({}, _ZERO_COUNTS, header=header)

    assert text.startswith(header)
    assert "UI CACHE" not in text


def test_format_ui_cache_text_formats_entry_fields() -> None:
    """Entry line contains IP, all protocols, ASN org, and place."""
    ui_cache = {
        "8.8.8.8|53": {
            "ip": "8.8.8.8",
            "port": 53,
            "protocols": ["tcp", "udp"],
            "asn_org": "Google LLC",
            "city": "Mountain View",
            "country": "US",
        }
    }
    text = StatusCache.format_ui_cache_text(ui_cache, _ZERO_COUNTS, header="HDR")

    assert "8.8.8.8:53" in text
    assert "(tcp, udp)" in text
    assert "Google LLC" in text
    assert "Mountain View, US" in text
    assert "Cache entries: 1" in text


def test_owner_label_prefers_non_negative_pid() -> None:
    """Prefer pid label when pid is valid."""
    assert StatusCache._owner_label(12, "python") == "pid:12"


def test_owner_label_falls_back_to_process_name() -> None:
    """Use process name when pid is invalid."""
    assert StatusCache._owner_label(None, "python") == "proc:python"


def test_owner_label_falls_back_to_unknown_when_owner_data_is_missing() -> None:
    """Use Unknown owner label when pid and process name are missing."""
    assert StatusCache._owner_label(None, None) == "proc:Unknown"
