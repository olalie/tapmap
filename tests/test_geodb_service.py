"""Test GeoDbService pair selection and staged installation."""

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


def test_install_moves_pair_from_emptied_staging_dir(monkeypatch, tmp_path: Path) -> None:
    """Download into an emptied staging directory, replace the live pair, and remove staging."""
    staged_dir = tmp_path / "geodb-staging"
    staged_dir.mkdir()
    (staged_dir / "leftover.mmdb").write_bytes(b"interrupted download")
    (tmp_path / "DBIP-City.mmdb").write_bytes(b"old city")
    service = GeoDbService(SimpleNamespace(geo_data_dir=tmp_path, is_docker=False))

    def fake_download_pair_to(target_dir: Path) -> None:
        """Check that staging is empty, then write a new pair."""
        assert list(target_dir.iterdir()) == []
        (target_dir / "DBIP-City.mmdb").write_bytes(b"new city")
        (target_dir / "DBIP-ASN.mmdb").write_bytes(b"new asn")

    monkeypatch.setattr(service.dbip, "download_pair_to", fake_download_pair_to)
    monkeypatch.setattr(service, "_validate_staged_pair", lambda _provider, _dir: True)

    response = service.install("dbip")

    assert response["error"] is None
    assert (tmp_path / "DBIP-City.mmdb").read_bytes() == b"new city"
    assert (tmp_path / "DBIP-ASN.mmdb").read_bytes() == b"new asn"
    assert not staged_dir.exists()


def test_failed_validation_leaves_live_pair(monkeypatch, tmp_path: Path) -> None:
    """Keep the live pair and remove staging when the downloaded pair is invalid."""
    (tmp_path / "DBIP-City.mmdb").write_bytes(b"live city")
    (tmp_path / "DBIP-ASN.mmdb").write_bytes(b"live asn")
    service = GeoDbService(SimpleNamespace(geo_data_dir=tmp_path, is_docker=False))

    def fake_download_pair_to(target_dir: Path) -> None:
        """Write a new pair into staging."""
        (target_dir / "DBIP-City.mmdb").write_bytes(b"new city")
        (target_dir / "DBIP-ASN.mmdb").write_bytes(b"new asn")

    monkeypatch.setattr(service.dbip, "download_pair_to", fake_download_pair_to)
    monkeypatch.setattr(service, "_validate_staged_pair", lambda _provider, _dir: False)

    response = service.install("dbip")

    assert response["error"] == "validation_failed"
    assert (tmp_path / "DBIP-City.mmdb").read_bytes() == b"live city"
    assert (tmp_path / "DBIP-ASN.mmdb").read_bytes() == b"live asn"
    assert not (tmp_path / "geodb-staging").exists()
