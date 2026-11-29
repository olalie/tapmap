from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

from .runtime import RuntimeContext


class _TapMapFormatter(logging.Formatter):
    """Formatter for TapMap log output.

    Removes trailing CR/LF from formatted log output to avoid duplicate blank
    lines. When has_section_breaks is True, inserts a blank line before records
    marked as a section break.
    """

    def __init__(self, fmt: str, *, has_section_breaks: bool = True) -> None:
        super().__init__(fmt)
        self._has_section_breaks = has_section_breaks

    def format(self, record: logging.LogRecord) -> str:
        formatted = super().format(record).rstrip("\r\n")
        if self._has_section_breaks and getattr(record, "section_break", False):
            formatted = "\n" + formatted
        return formatted


def configure_logging(runtime: RuntimeContext) -> None:
    """Configure logging to tapmap.log in the application data directory.

    In Docker mode, also log to stderr without timestamps.
    """
    log_path = runtime.app_data_dir / "tapmap.log"
    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=100_000,
        backupCount=3,
        encoding="utf-8",
        delay=True,
    )
    file_handler.setFormatter(_TapMapFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.handlers.clear()
    root_logger.addHandler(file_handler)

    if runtime.is_docker:
        # Docker timestamps each captured line.
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setFormatter(
            _TapMapFormatter("%(levelname)s %(name)s: %(message)s", has_section_breaks=False)
        )
        root_logger.addHandler(stream_handler)

    logging.getLogger("werkzeug").setLevel(logging.WARNING)
