"""Age determination for the active GeoIP database pair."""

from __future__ import annotations

from typing import Final

GEODB_MAX_AGE_S: Final[int] = 30 * 24 * 60 * 60
GEODB_AGE_WARNING: Final[str] = "GeoIP databases are more than 30 days old."


def is_geodb_outdated(oldest_build_epoch: int | None, now_s: float) -> bool:
    """Return True when oldest_build_epoch lies strictly more than 30 days before now_s.

    Args:
        oldest_build_epoch: Older MMDB build_epoch of the active pair, or None without one.
        now_s: Current time as a Unix timestamp in seconds.
    """
    if oldest_build_epoch is None:
        return False
    return now_s - oldest_build_epoch > GEODB_MAX_AGE_S
