"""Pytest configuration and session-wide stubs.

pycountry is a runtime dependency that is not available in all test
environments (e.g. when the system Python is used instead of the
project venv).  None of the tests exercise pycountry directly, so a
lightweight stub is sufficient to allow collection and import to succeed.
"""

import sys
from unittest.mock import MagicMock

import keyring
import pytest

if "pycountry" not in sys.modules:
    sys.modules["pycountry"] = MagicMock()


@pytest.fixture(autouse=True)
def _empty_keyring(monkeypatch: pytest.MonkeyPatch) -> None:
    """Report no stored passwords instead of reading the real keyring."""
    # TapMap reads stored MaxMind credentials on construction.
    monkeypatch.setattr(keyring, "get_password", lambda _service, _key: None)
