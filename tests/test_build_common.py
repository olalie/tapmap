"""Test captured output decoding in the shared build command runner."""

from __future__ import annotations

import subprocess
import sys

import pytest
from build_common import run

# 0x9d is undefined in cp1252.
_CHILD = (
    "import sys;"
    "sys.stdout.buffer.write(b'before \\x9d after');"
    "sys.stderr.buffer.write(b'error \\x9d detail');"
    "sys.exit(int(sys.argv[1]))"
)


@pytest.fixture(autouse=True)
def _cp1252_output(monkeypatch) -> None:
    """Decode captured output as cp1252 regardless of the configured locale."""
    real_run = subprocess.run

    def _run(*args, **kwargs) -> subprocess.CompletedProcess[str]:
        """Run the real subprocess.run with cp1252 decoding and the runner's other arguments."""
        return real_run(*args, encoding="cp1252", **kwargs)

    monkeypatch.setattr(subprocess, "run", _run)


def test_run_keeps_output_with_undecodable_bytes() -> None:
    """Return all captured output when it contains bytes invalid in the decoding encoding."""
    result = run([sys.executable, "-c", _CHILD, "0"], capture_output=True)

    assert result.returncode == 0
    assert result.stdout == "before \\x9d after"
    assert result.stderr == "error \\x9d detail"


def test_run_raises_with_output_when_failing_command_emits_undecodable_bytes() -> None:
    """Raise CalledProcessError with the exit code and all captured output."""
    with pytest.raises(subprocess.CalledProcessError) as exc_info:
        run([sys.executable, "-c", _CHILD, "3"], capture_output=True)

    assert exc_info.value.returncode == 3
    assert exc_info.value.output == "before \\x9d after"
    assert exc_info.value.stderr == "error \\x9d detail"
