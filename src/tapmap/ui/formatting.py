"""Value normalization and formatting helpers for the UI.

Provide small utility functions used when rendering
values in the TapMap interface.
"""

from __future__ import annotations

import html
import ipaddress
import re
from typing import Any

_CAMEL_CASE_BOUNDARY = re.compile(r"(?<!^)(?=[A-Z])")


def safe_str(value: Any) -> str:
    """Return empty string for None, otherwise str(value)."""
    return "" if value is None else str(value)


def safe_int(value: Any, default: int = -1) -> int:
    """Convert value to int, or return default on failure."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def scope_rank(scope: str) -> int:
    """Return sort rank for scope values."""
    order = {"PUBLIC": 0, "LAN": 1, "LOCAL": 2}
    return order.get(scope.upper(), 9)


def port_from_local(addr: str) -> int:
    """Extract port from an 'ip:port' string."""
    try:
        return int(addr.rsplit(":", 1)[-1])
    except (ValueError, TypeError):
        return -1


def strip_port(addr: str) -> str:
    """Remove trailing ':port' from an address string."""
    if not addr:
        return ""

    s = addr.strip()

    if s.startswith("["):
        end = s.find("]")
        return s[1:end].strip() if end != -1 else s

    if s.count(":") == 1:
        return s.rsplit(":", 1)[0].strip()

    return s


def pretty_bind_ip(ip: str) -> str:
    """Return "ALL (IPv4)" or "ALL (IPv6)" for unspecified addresses, otherwise ip unchanged."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if addr.is_unspecified:
        return f"ALL (IPv{addr.version})"
    return ip


def country_flag(code: str | None) -> str:
    """Return a flag emoji for a two-letter ISO country code, or a globe fallback."""
    if not isinstance(code, str) or len(code) != 2:
        return "🌐"
    code = code.upper()
    return chr(127397 + ord(code[0])) + chr(127397 + ord(code[1]))


# Display-only; never stored in ApplicationMetadata/ui_cache (those use None).
PENDING_VERIFICATION_STATUS = "pending"

_VERIFICATION_STATUS_COLORS = {
    "verified": "#00ff66",
    "failed": "#ff4444",
    PENDING_VERIFICATION_STATUS: "#ffffff",
}
_UNKNOWN_VERIFICATION_STATUS_COLOR = "#ffff00"


def verification_status_color(verification_status: str | None) -> str:
    """Return the semantic color for an app_verification_status value.

    Accepts "verified", "failed", "pending", "unknown", or None; any other
    value maps to the unknown color (yellow).
    """
    return _VERIFICATION_STATUS_COLORS.get(verification_status, _UNKNOWN_VERIFICATION_STATUS_COLOR)


def escape_markup(text: str) -> str:
    """Escape text for embedding in markup strings, preserving quotes."""
    # Quotes stay unescaped: Plotly hover text does not decode &quot;.
    return html.escape(text, quote=False)


def verification_status_glyph(verification_status: str | None) -> str:
    """Return a colored bullet glyph for an app_verification_status value."""
    return f'<span style="color:{verification_status_color(verification_status)}">■</span>'


_VERIFICATION_STATUS_LABELS = {
    "verified": "Verified",
    "failed": "Failed",
    "unknown": "Unknown",
    PENDING_VERIFICATION_STATUS: "Pending",
}


def verification_status_label(verification_status: str | None) -> str:
    """Return the display label for a verification status, defaulting to 'Unknown'."""
    return _VERIFICATION_STATUS_LABELS.get(verification_status, "Unknown")


_VERIFICATION_STATUS_PRIORITY = {
    "failed": 0,
    "unknown": 1,
    PENDING_VERIFICATION_STATUS: 2,
    "verified": 3,
}


def verification_status_priority(verification_status: str | None) -> int:
    """Return the severity rank for an app_verification_status value: lower is more concerning."""
    return _VERIFICATION_STATUS_PRIORITY.get(verification_status, 1)


def display_verification_status(app: dict[str, Any]) -> str | None:
    """Return app_verification_status for display, substituting the pending sentinel.

    Only substitutes for a real application (exe is not None) - the
    synthetic unknown-application bucket has no pending work and must
    keep showing "unknown".
    """
    status = app.get("app_verification_status")
    if status is None and app.get("exe") is not None:
        return PENDING_VERIFICATION_STATUS
    return status


def elide_path_middle(path: str, max_length: int = 60) -> str:
    r"""Shorten a filesystem path for display by collapsing middle directory components.

    Returns path unchanged if its length is already within max_length, or if
    it has no directory components to drop (e.g. "C:\file.exe"). Otherwise
    keeps the drive/root, the first one or two directory levels, and the
    filename, replacing the rest with a single "..." component. Always
    truncates on whole path-separator components, never mid-component.
    """
    if not path or len(path) <= max_length:
        return path

    sep = "\\" if "\\" in path else "/"
    parts = [p for p in path.split(sep) if p]

    if len(parts) < 3:
        return path

    root = parts[0]
    filename = parts[-1]
    middle = parts[1:-1]

    keep = min(2, len(middle))
    if keep >= len(middle):
        return path

    return sep.join([root, *middle[:keep], "...", filename])


def humanize_camel_case(text: str) -> str:
    """Convert PascalCase/camelCase text into normal, space-separated words.

    Only the first word keeps its original casing; the rest are lowercased.
    """
    words = _CAMEL_CASE_BOUNDARY.sub(" ", text).split()
    if not words:
        return text
    return " ".join([words[0], *(w.lower() for w in words[1:])])
