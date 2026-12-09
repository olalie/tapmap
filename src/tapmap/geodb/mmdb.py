"""MMDB file validation shared by the GeoDB providers."""

from __future__ import annotations

from pathlib import Path

import maxminddb

CITY_TYPE = "City"
ASN_TYPE = "ASN"


def read_build_epoch(path: Path, expected_type: str) -> int | None:
    """Return the build epoch of a readable MMDB file, or None.

    Return None also when the file's database_type does not contain expected_type.
    """
    if not path.exists():
        return None
    try:
        with maxminddb.open_database(path) as reader:
            metadata = reader.metadata()
    except Exception:
        return None

    if expected_type not in metadata.database_type:
        return None
    build_epoch = metadata.build_epoch
    return int(build_epoch) if isinstance(build_epoch, int) else None
