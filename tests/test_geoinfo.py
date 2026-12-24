"""Test GeoInfo lookup, enrichment, cache, and pair reload behavior."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from tapmap.model import geoinfo
from tapmap.model.geoinfo import GeoInfo

CITY_DB = Path("City.mmdb")
ASN_DB = Path("ASN.mmdb")
BUILD_EPOCH = 1_798_000_000


class FakeReader:
    """Provide a minimal MaxMind reader stub."""

    def __init__(self, mapping, build_epoch: int = BUILD_EPOCH):
        """Store the records returned per IP and the database build epoch."""
        self._mapping = mapping
        self._build_epoch = build_epoch
        self.calls = []
        self.closed = False

    def metadata(self):
        """Return metadata with the database build epoch."""
        return SimpleNamespace(build_epoch=self._build_epoch)

    def get(self, ip):
        """Return mapped value for IP."""
        self.calls.append(ip)
        return self._mapping.get(ip)

    def close(self):
        """Mark reader as closed."""
        self.closed = True


def _open_fake_pair(
    monkeypatch, city_mapping: dict, asn_mapping: dict
) -> tuple[GeoInfo, FakeReader, FakeReader]:
    """Return GeoInfo with a fake MaxMind pair open, plus its City and ASN readers."""
    city_reader = FakeReader(city_mapping)
    asn_reader = FakeReader(asn_mapping)
    readers = {CITY_DB: city_reader, ASN_DB: asn_reader}
    monkeypatch.setattr(geoinfo.maxminddb, "open_database", readers.__getitem__)

    geo = GeoInfo()
    geo.reload(provider="maxmind", city_db=CITY_DB, asn_db=ASN_DB)
    return geo, city_reader, asn_reader


def test_lookup_returns_empty_result_for_empty_ip() -> None:
    """Verify empty IP returns an empty lookup result."""
    geo = GeoInfo()

    assert geo.lookup("") == {
        "lat": None,
        "lon": None,
        "city": None,
        "country": None,
        "country_code": None,
        "asn": None,
        "asn_org": None,
    }


def test_lookup_combines_city_and_asn_data(monkeypatch) -> None:
    """Verify lookup merges city and ASN fields into one result."""
    geo, _, _ = _open_fake_pair(
        monkeypatch,
        city_mapping={
            "203.0.113.10": {
                "location": {"latitude": 59.91, "longitude": 10.75},
                "city": {"names": {"en": "Oslo"}},
                "country": {
                    "names": {"en": "Norway"},
                    "iso_code": "NO",
                },
            }
        },
        asn_mapping={
            "203.0.113.10": {
                "autonomous_system_number": 64500,
                "autonomous_system_organization": "Example Networks",
            }
        },
    )

    assert geo.provider == "maxmind"
    assert geo.enabled is True
    assert geo.lookup("203.0.113.10") == {
        "lat": 59.91,
        "lon": 10.75,
        "city": "Oslo",
        "country": "Norway",
        "country_code": "NO",
        "asn": 64500,
        "asn_org": "Example Networks",
    }


def test_lookup_uses_cache_for_repeated_ip(monkeypatch) -> None:
    """Verify repeated lookup uses cached result."""
    geo, city_reader, _ = _open_fake_pair(
        monkeypatch,
        city_mapping={"203.0.113.20": {"location": {"latitude": 60.0, "longitude": 11.0}}},
        asn_mapping={},
    )

    first = geo.lookup("203.0.113.20")
    second = geo.lookup("203.0.113.20")

    assert first == second
    assert city_reader.calls == ["203.0.113.20"]


def test_enrich_updates_connections_in_place(monkeypatch) -> None:
    """Verify enrich updates connection dictionaries in place."""
    geo, _, _ = _open_fake_pair(
        monkeypatch,
        city_mapping={
            "203.0.113.30": {
                "location": {"latitude": 51.5, "longitude": -0.1},
                "city": {"names": {"en": "London"}},
                "country": {
                    "names": {"en": "United Kingdom"},
                    "iso_code": "GB",
                },
            }
        },
        asn_mapping={
            "203.0.113.30": {
                "autonomous_system_number": 64530,
                "autonomous_system_organization": "Example ISP",
            }
        },
    )

    connections = [
        {"raddr_ip": "203.0.113.30", "proto": "tcp"},
        {"raddr_ip": "", "proto": "tcp"},
        {"proto": "udp"},
        "not-a-dict",
    ]

    result = geo.enrich(connections)

    assert result is connections
    assert connections[0]["lat"] == 51.5
    assert connections[0]["lon"] == -0.1
    assert connections[0]["city"] == "London"
    assert connections[0]["country"] == "United Kingdom"
    assert connections[0]["country_code"] == "GB"
    assert connections[0]["asn"] == 64530
    assert connections[0]["asn_org"] == "Example ISP"
    assert "lat" not in connections[1]
    assert "lat" not in connections[2]


def test_close_closes_readers_and_clears_cache(monkeypatch) -> None:
    """Verify close closes readers, clears the provider, and discards cached lookups."""
    ip = "203.0.113.50"
    geo, city_reader, asn_reader = _open_fake_pair(
        monkeypatch,
        city_mapping={ip: {"location": {"latitude": 1.0, "longitude": 2.0}}},
        asn_mapping={},
    )
    assert geo.lookup(ip)["lat"] == 1.0

    geo.close()

    assert city_reader.closed is True
    assert asn_reader.closed is True
    assert geo.provider == "none"
    assert geo.enabled is False
    assert geo.oldest_build_epoch is None
    assert geo.lookup(ip)["lat"] is None


@pytest.mark.parametrize(
    ("city_epoch", "asn_epoch"),
    [
        pytest.param(BUILD_EPOCH - 100, BUILD_EPOCH, id="city-older"),
        pytest.param(BUILD_EPOCH, BUILD_EPOCH - 100, id="asn-older"),
    ],
)
def test_reload_records_the_older_build_epoch_of_the_pair(
    monkeypatch, city_epoch: int, asn_epoch: int
) -> None:
    """Verify reload records the build epoch of whichever database is older."""
    readers = {CITY_DB: FakeReader({}, city_epoch), ASN_DB: FakeReader({}, asn_epoch)}
    monkeypatch.setattr(geoinfo.maxminddb, "open_database", readers.__getitem__)
    geo = GeoInfo()

    geo.reload(provider="maxmind", city_db=CITY_DB, asn_db=ASN_DB)

    assert geo.oldest_build_epoch == BUILD_EPOCH - 100


def test_reload_replaces_readers_and_records_provider(monkeypatch) -> None:
    """Verify reload opens the new pair, closes the previous readers, and records its provider."""
    geo, maxmind_city, maxmind_asn = _open_fake_pair(monkeypatch, {}, {})
    dbip_city = FakeReader({}, BUILD_EPOCH + 100)
    dbip_asn = FakeReader({}, BUILD_EPOCH + 100)
    readers = {Path("DBIP-City.mmdb"): dbip_city, Path("DBIP-ASN.mmdb"): dbip_asn}
    monkeypatch.setattr(geoinfo.maxminddb, "open_database", readers.__getitem__)

    geo.reload(provider="dbip", city_db=Path("DBIP-City.mmdb"), asn_db=Path("DBIP-ASN.mmdb"))

    assert geo.provider == "dbip"
    assert geo.oldest_build_epoch == BUILD_EPOCH + 100
    assert maxmind_city.closed is True
    assert maxmind_asn.closed is True
    assert dbip_city.closed is False
    assert dbip_asn.closed is False


def test_reload_clears_ip_cache(monkeypatch) -> None:
    """Verify reload discards cached lookups made before the pair was open."""
    ip = "203.0.113.40"
    city_reader = FakeReader({ip: {"location": {"latitude": 40.0, "longitude": -74.0}}})
    readers = {CITY_DB: city_reader, ASN_DB: FakeReader({})}
    monkeypatch.setattr(geoinfo.maxminddb, "open_database", readers.__getitem__)

    geo = GeoInfo()
    assert geo.lookup(ip)["lat"] is None

    geo.reload(provider="maxmind", city_db=CITY_DB, asn_db=ASN_DB)
    result = geo.lookup(ip)

    assert result["lat"] == 40.0
    assert result["lon"] == -74.0
    assert city_reader.calls == [ip]


def test_failed_reload_keeps_current_readers_provider_and_cache(monkeypatch) -> None:
    """Verify a pair that cannot be opened leaves the open pair in use."""
    ip = "203.0.113.60"
    geo, maxmind_city, maxmind_asn = _open_fake_pair(
        monkeypatch,
        city_mapping={ip: {"location": {"latitude": 5.0, "longitude": 6.0}}},
        asn_mapping={},
    )
    assert geo.lookup(ip)["lat"] == 5.0
    dbip_city = FakeReader({}, BUILD_EPOCH + 100)

    def fake_open_database(path):
        """Open the DB-IP City file; fail for the DB-IP ASN file."""
        if path == Path("DBIP-ASN.mmdb"):
            raise OSError("cannot open")
        return dbip_city

    monkeypatch.setattr(geoinfo.maxminddb, "open_database", fake_open_database)

    with pytest.raises(OSError):
        geo.reload(provider="dbip", city_db=Path("DBIP-City.mmdb"), asn_db=Path("DBIP-ASN.mmdb"))

    assert geo.provider == "maxmind"
    assert geo.oldest_build_epoch == BUILD_EPOCH
    assert dbip_city.closed is True
    assert maxmind_city.closed is False
    assert maxmind_asn.closed is False
    assert geo.lookup(ip)["lat"] == 5.0
    assert maxmind_city.calls == [ip]


def test_reload_with_unreadable_metadata_closes_new_readers_and_keeps_current_pair(
    monkeypatch,
) -> None:
    """Verify a metadata failure after both new files open leaves the open pair in use."""
    ip = "203.0.113.70"
    geo, maxmind_city, maxmind_asn = _open_fake_pair(
        monkeypatch,
        city_mapping={ip: {"location": {"latitude": 7.0, "longitude": 8.0}}},
        asn_mapping={},
    )
    assert geo.lookup(ip)["lat"] == 7.0
    dbip_city = FakeReader({}, BUILD_EPOCH + 100)
    dbip_asn = FakeReader({}, BUILD_EPOCH + 100)

    def unreadable_metadata():
        """Fail like a reader without readable metadata."""
        raise RuntimeError("metadata unavailable")

    dbip_asn.metadata = unreadable_metadata
    readers = {Path("DBIP-City.mmdb"): dbip_city, Path("DBIP-ASN.mmdb"): dbip_asn}
    monkeypatch.setattr(geoinfo.maxminddb, "open_database", readers.__getitem__)

    with pytest.raises(RuntimeError):
        geo.reload(provider="dbip", city_db=Path("DBIP-City.mmdb"), asn_db=Path("DBIP-ASN.mmdb"))

    assert dbip_city.closed is True
    assert dbip_asn.closed is True
    assert geo.provider == "maxmind"
    assert geo.oldest_build_epoch == BUILD_EPOCH
    assert maxmind_city.closed is False
    assert maxmind_asn.closed is False
    assert geo.lookup(ip)["lat"] == 7.0
    assert maxmind_city.calls == [ip]


def test_cache_eviction_discards_oldest_entry(monkeypatch) -> None:
    """Verify cache evicts the least recently used entry."""
    city_reader = FakeReader(
        {
            "203.0.113.1": {"location": {"latitude": 1.0, "longitude": 1.0}},
            "203.0.113.2": {"location": {"latitude": 2.0, "longitude": 2.0}},
            "203.0.113.3": {"location": {"latitude": 3.0, "longitude": 3.0}},
        }
    )
    readers = {CITY_DB: city_reader, ASN_DB: FakeReader({})}
    monkeypatch.setattr(geoinfo.maxminddb, "open_database", readers.__getitem__)

    geo = GeoInfo(cache_size=2)
    geo.reload(provider="maxmind", city_db=CITY_DB, asn_db=ASN_DB)

    geo.lookup("203.0.113.1")
    geo.lookup("203.0.113.2")
    geo.lookup("203.0.113.3")

    assert list(geo._ip_cache.keys()) == ["203.0.113.2", "203.0.113.3"]


def test_context_manager_closes_readers(monkeypatch) -> None:
    """Verify context manager closes readers on exit."""
    readers = {CITY_DB: FakeReader({}), ASN_DB: FakeReader({})}
    monkeypatch.setattr(geoinfo.maxminddb, "open_database", readers.__getitem__)

    with GeoInfo() as geo:
        geo.reload(provider="maxmind", city_db=CITY_DB, asn_db=ASN_DB)
        assert geo.enabled is True

    assert readers[CITY_DB].closed is True
    assert readers[ASN_DB].closed is True
