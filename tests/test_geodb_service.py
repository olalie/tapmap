"""Test GeoDbService pair selection."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from tapmap.geodb import GeoDbService, mmdb
from tapmap.geodb.service import GeoDbPair

MAXMIND_TYPES = {"GeoLite2-City.mmdb": "GeoLite2-City", "GeoLite2-ASN.mmdb": "GeoLite2-ASN"}
DBIP_TYPES = {
    "DBIP-City.mmdb": "DBIP-City-Lite",
    "DBIP-ASN.mmdb": "DBIP-ASN-Lite (compat=GeoLite2-ASN)",
}


class FakeMetadataReader:
    """Provide a minimal MaxMind reader stub with metadata."""

    def __init__(self, database_type: str) -> None:
        """Store the database type reported in metadata."""
        self._database_type = database_type

    def __enter__(self) -> "FakeMetadataReader":
        """Return self for use as a context manager."""
        return self

    def __exit__(self, *_exc: object) -> None:
        """Do nothing on context exit."""

    def metadata(self) -> SimpleNamespace:
        """Return metadata with the database type and a build epoch."""
        return SimpleNamespace(database_type=self._database_type, build_epoch=1_764_547_200)


@pytest.mark.parametrize(
    ("database_types", "expected_provider"),
    # database_types: file name in the data directory -> database type, or None for a corrupt file
    [
        pytest.param({}, None, id="empty"),
        pytest.param(MAXMIND_TYPES | DBIP_TYPES, "maxmind", id="both-valid"),
        pytest.param(DBIP_TYPES, "dbip", id="dbip-only"),
        pytest.param(
            MAXMIND_TYPES | {"GeoLite2-City.mmdb": None} | DBIP_TYPES,
            "dbip",
            id="corrupt-maxmind-city",
        ),
        pytest.param(
            {"GeoLite2-City.mmdb": "GeoLite2-City", "DBIP-ASN.mmdb": "DBIP-ASN-Lite"},
            None,
            id="mixed-incomplete",
        ),
        pytest.param(
            MAXMIND_TYPES | {"GeoLite2-City.mmdb": "GeoLite2-ASN"} | DBIP_TYPES,
            "dbip",
            id="wrong-maxmind-type",
        ),
    ],
)
def test_selected_pair(
    monkeypatch,
    tmp_path: Path,
    database_types: dict[str, str | None],
    expected_provider: str | None,
) -> None:
    """Select the valid pair, MaxMind first, from the files in the data directory."""
    for name in database_types:
        (tmp_path / name).write_bytes(b"")

    def fake_open_database(path: Path) -> FakeMetadataReader:
        """Return a reader for the file's database type; fail for a corrupt file."""
        database_type = database_types[path.name]
        if database_type is None:
            raise ValueError("corrupt database")
        return FakeMetadataReader(database_type)

    monkeypatch.setattr(mmdb.maxminddb, "open_database", fake_open_database)
    service = GeoDbService(SimpleNamespace(geo_data_dir=tmp_path, is_docker=False))

    pair = service.selected_pair()

    assert service.local_status()["provider"] == (expected_provider or "none")
    if expected_provider is None:
        assert pair is None
    else:
        city_name, asn_name = {"maxmind": MAXMIND_TYPES, "dbip": DBIP_TYPES}[expected_provider]
        assert pair == GeoDbPair(
            provider=expected_provider, city_db=tmp_path / city_name, asn_db=tmp_path / asn_name
        )
