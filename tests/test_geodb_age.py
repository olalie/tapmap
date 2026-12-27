"""Test the GeoIP database age determination."""

import pytest

from tapmap.state.geodb_age import is_geodb_outdated

NOW_S = 1_798_000_000
DAY_S = 24 * 60 * 60


@pytest.mark.parametrize(
    ("age_s", "expected"),
    [
        pytest.param(0, False, id="fresh"),
        pytest.param(30 * DAY_S, False, id="exactly-30-days"),
        pytest.param(30 * DAY_S + 1, True, id="30-days-and-1-second"),
        pytest.param(45 * DAY_S, True, id="45-days"),
    ],
)
def test_is_geodb_outdated_only_beyond_30_days(age_s: int, expected: bool) -> None:
    """Report databases as outdated only when strictly more than 30 days have elapsed."""
    assert is_geodb_outdated(NOW_S - age_s, NOW_S) is expected


def test_is_geodb_outdated_without_an_active_pair() -> None:
    """Report no age warning without an active database pair."""
    assert is_geodb_outdated(None, NOW_S) is False
