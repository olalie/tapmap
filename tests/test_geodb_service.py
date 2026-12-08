"""Test GeoDbService pair selection, staged installation, provider switching and updates."""

from collections.abc import Iterable
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from keyring.errors import NoKeyringError

from tapmap.geodb import GeoDbService, mmdb
from tapmap.geodb.maxmind import InvalidCredentialsError
from tapmap.geodb.service import PROVIDER_NAMES, GeoDbPair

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

    response = service.install("dbip", lambda _pair: None)

    assert response["error"] is None
    assert response["message"] == "Database installation completed"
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

    response = service.install("dbip", lambda _pair: None)

    assert response["error"] == "validation_failed"
    assert (tmp_path / "DBIP-City.mmdb").read_bytes() == b"live city"
    assert (tmp_path / "DBIP-ASN.mmdb").read_bytes() == b"live asn"
    assert not (tmp_path / "geodb-staging").exists()


def _use_fake_databases(monkeypatch) -> None:
    """Report every existing provider file as a valid database of its own type."""
    database_types = MAXMIND_TYPES | DBIP_TYPES
    monkeypatch.setattr(
        mmdb.maxminddb,
        "open_database",
        lambda path: FakeMetadataReader(database_types[path.name]),
    )


def _write_files(directory: Path, names: Iterable[str], content: bytes = b"old") -> None:
    """Write each named file into directory."""
    for name in names:
        (directory / name).write_bytes(content)


def _file_names(directory: Path) -> set[str]:
    """Return the names of the files in directory."""
    return {path.name for path in directory.iterdir()}


@pytest.mark.parametrize(
    ("target", "initial_names", "is_downloaded"),
    [
        pytest.param("dbip", MAXMIND_TYPES | DBIP_TYPES, False, id="reuse-dbip"),
        pytest.param("maxmind", DBIP_TYPES, True, id="download-maxmind"),
    ],
)
def test_switch_removes_previous_pair_after_activation(
    monkeypatch, tmp_path: Path, target: str, initial_names: dict, is_downloaded: bool
) -> None:
    """Reuse a valid target pair or download one, activate it, then remove the previous pair."""
    _use_fake_databases(monkeypatch)
    _write_files(tmp_path, initial_names)
    service = GeoDbService(SimpleNamespace(geo_data_dir=tmp_path, is_docker=False))
    target_names = MAXMIND_TYPES if target == "maxmind" else DBIP_TYPES
    downloads: list[Path] = []
    files_at_activation: list[set[str]] = []

    def fake_download_pair_to(target_dir: Path) -> None:
        """Write the target pair into staging."""
        downloads.append(target_dir)
        _write_files(target_dir, target_names, b"new")

    def record_files(_pair: GeoDbPair) -> None:
        """Record the files present when the pair is activated."""
        files_at_activation.append(_file_names(tmp_path))

    monkeypatch.setattr(getattr(service, target), "download_pair_to", fake_download_pair_to)

    response = service.install(target, record_files)

    assert response["error"] is None
    assert response["message"] == f"Switched to {PROVIDER_NAMES[target]}"
    assert len(downloads) == int(is_downloaded)
    assert files_at_activation == [set(initial_names) | set(target_names)]
    assert _file_names(tmp_path) == set(target_names)


@pytest.mark.parametrize(
    ("target", "initial_names"),
    [
        pytest.param("maxmind", DBIP_TYPES, id="downloaded-target"),
        pytest.param("dbip", MAXMIND_TYPES | DBIP_TYPES, id="reused-target"),
    ],
)
def test_failed_activation_leaves_the_files_as_before(
    monkeypatch, tmp_path: Path, target: str, initial_names: dict
) -> None:
    """Remove a downloaded target and keep all other files when the target cannot be opened."""
    _use_fake_databases(monkeypatch)
    _write_files(tmp_path, initial_names)
    service = GeoDbService(SimpleNamespace(geo_data_dir=tmp_path, is_docker=False))
    monkeypatch.setattr(
        service.maxmind,
        "download_pair_to",
        lambda target_dir: _write_files(target_dir, MAXMIND_TYPES, b"new"),
    )

    def fail_activation(_pair: GeoDbPair) -> None:
        """Fail like a pair that cannot be opened."""
        raise OSError("cannot open")

    response = service.install(target, fail_activation)

    assert response["error"] == "activation_failed"
    assert _file_names(tmp_path) == set(initial_names)


def test_failed_removal_of_previous_pair_is_reported(monkeypatch, tmp_path: Path) -> None:
    """Report the previous provider's files that cannot be removed after activation."""
    _use_fake_databases(monkeypatch)
    _write_files(tmp_path, MAXMIND_TYPES | DBIP_TYPES)
    service = GeoDbService(SimpleNamespace(geo_data_dir=tmp_path, is_docker=False))
    real_unlink = Path.unlink

    def fake_unlink(path: Path, missing_ok: bool = False) -> None:
        """Fail for MaxMind files and delete other files."""
        if path.name in MAXMIND_TYPES:
            raise PermissionError("in use")
        real_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", fake_unlink)

    response = service.install("dbip", lambda _pair: None)

    assert response["error"] == "remove_failed"
    assert response["message"] == "Unable to remove MaxMind GeoLite2 database files"
    assert _file_names(tmp_path) == set(MAXMIND_TYPES | DBIP_TYPES)


def test_partially_placed_update_keeps_the_provider(monkeypatch, tmp_path: Path) -> None:
    """Keep the provider's valid pair and skip activation when the ASN file cannot be placed."""
    _use_fake_databases(monkeypatch)
    _write_files(tmp_path, DBIP_TYPES)
    service = GeoDbService(SimpleNamespace(geo_data_dir=tmp_path, is_docker=False))
    monkeypatch.setattr(service.dbip, "fetch_remote_version", lambda: "2099-01")
    monkeypatch.setattr(
        service.dbip,
        "download_pair_to",
        lambda target_dir: _write_files(target_dir, DBIP_TYPES, b"new"),
    )
    real_replace = Path.replace

    def fake_replace(path: Path, target: Path) -> Path:
        """Fail for the ASN file and move other files."""
        if path.name == "DBIP-ASN.mmdb":
            raise PermissionError("in use")
        return real_replace(path, target)

    monkeypatch.setattr(Path, "replace", fake_replace)
    activations: list[GeoDbPair] = []

    response = service.update(activations.append)

    assert response["error"] == "placement_failed"
    assert activations == []
    assert (tmp_path / "DBIP-City.mmdb").read_bytes() == b"new"
    assert (tmp_path / "DBIP-ASN.mmdb").read_bytes() == b"old"
    assert service.local_status()["provider"] == "dbip"


@pytest.mark.parametrize(
    ("failing_method", "error", "expected_error"),
    [
        pytest.param(
            "credentials_exist",
            NoKeyringError("no backend"),
            "credential_read_failed",
            id="unreadable-keyring",
        ),
        pytest.param(
            "fetch_remote_version",
            InvalidCredentialsError("Invalid MaxMind credentials."),
            "credentials_invalid",
            id="rejected-credentials",
        ),
    ],
)
def test_maxmind_update_reports_credential_failures(
    monkeypatch, tmp_path: Path, failing_method: str, error: Exception, expected_error: str
) -> None:
    """Report an unreadable keyring and credentials rejected by the version check."""
    _use_fake_databases(monkeypatch)
    _write_files(tmp_path, MAXMIND_TYPES)
    service = GeoDbService(SimpleNamespace(geo_data_dir=tmp_path, is_docker=False))
    monkeypatch.setattr(service.maxmind, "credentials_exist", lambda: True)
    monkeypatch.setattr(service.maxmind, failing_method, MagicMock(side_effect=error))

    response = service.update(lambda _pair: None)

    assert response["error"] == expected_error
    assert response["update_available"] == "unknown"


@pytest.mark.parametrize(
    ("remote_version", "is_newer"),
    # The fake databases report release month 2025-12.
    [
        pytest.param("2025-12", False, id="up-to-date"),
        pytest.param("2026-01", True, id="newer"),
    ],
)
def test_update_activates_only_a_newer_pair(
    monkeypatch, tmp_path: Path, remote_version: str, is_newer: bool
) -> None:
    """Download and activate the provider's pair only when the remote version is newer."""
    _use_fake_databases(monkeypatch)
    _write_files(tmp_path, DBIP_TYPES)
    service = GeoDbService(SimpleNamespace(geo_data_dir=tmp_path, is_docker=False))
    monkeypatch.setattr(service.dbip, "fetch_remote_version", lambda: remote_version)
    downloads: list[Path] = []

    def fake_download_pair_to(target_dir: Path) -> None:
        """Write a new DB-IP pair into staging."""
        downloads.append(target_dir)
        _write_files(target_dir, DBIP_TYPES, b"new")

    monkeypatch.setattr(service.dbip, "download_pair_to", fake_download_pair_to)
    activations: list[GeoDbPair] = []

    response = service.update(activations.append)

    assert response["error"] is None
    assert response["update_available"] == "no"
    if is_newer:
        assert response["message"] == "Database update completed"
        assert len(downloads) == 1
        assert activations == [
            GeoDbPair("dbip", tmp_path / "DBIP-City.mmdb", tmp_path / "DBIP-ASN.mmdb")
        ]
    else:
        assert response["message"] == "Databases are already up to date"
        assert downloads == []
        assert activations == []
