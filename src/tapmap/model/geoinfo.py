"""Enrich connection records with GeoIP and ASN data from one MMDB database pair.

Without an open pair, lookups return None for all fields.
"""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
from typing import Any, Final, Literal, TypedDict

import maxminddb


class GeoResult(TypedDict):
    """Define a normalized lookup result for the application."""

    lat: float | None
    lon: float | None
    city: str | None
    country: str | None
    country_code: str | None
    asn: int | None
    asn_org: str | None


_EMPTY_RESULT: Final[GeoResult] = {
    "lat": None,
    "lon": None,
    "city": None,
    "country": None,
    "country_code": None,
    "asn": None,
    "asn_org": None,
}


class GeoInfo:
    """Enrich connection dictionaries with GeoIP and ASN data from one open pair.

    Start without readers, cache lookups per IP (LRU), open readers through `reload`,
    and close them through `close`.
    """

    def __init__(self, *, cache_size: int = 10_000) -> None:
        """Initialize GeoInfo without open readers.

        Args:
            cache_size: Maximum number of IP lookup results kept in memory.
        """
        self._cache_size = max(0, int(cache_size))
        self._provider: Literal["maxmind", "dbip", "none"] = "none"
        self._city_reader: maxminddb.Reader | None = None
        self._asn_reader: maxminddb.Reader | None = None
        self._oldest_build_epoch: int | None = None
        self._ip_cache: OrderedDict[str, GeoResult] = OrderedDict()

    @property
    def provider(self) -> Literal["maxmind", "dbip", "none"]:
        """Return the provider of the open readers, or "none"."""
        return self._provider

    @property
    def oldest_build_epoch(self) -> int | None:
        """Return the older MMDB build_epoch of the open City and ASN readers, or None."""
        return self._oldest_build_epoch

    @property
    def enabled(self) -> bool:
        """Return True when a database pair is open."""
        return self._provider != "none"

    def reload(
        self,
        *,
        provider: Literal["maxmind", "dbip"],
        city_db: Path,
        asn_db: Path,
    ) -> None:
        """Replace the open readers with readers for one provider's City and ASN files.

        Clear cached lookups and record the older build_epoch of the pair on success.

        Raises:
            OSError, maxminddb.InvalidDatabaseError: A file cannot be opened. The
                current readers, provider and cache stay unchanged.
            Exception: The build_epoch of a new reader cannot be read or compared. The
                new readers are closed; the current state stays unchanged.
        """
        city_reader = maxminddb.open_database(city_db)
        try:
            asn_reader = maxminddb.open_database(asn_db)
        except BaseException:
            city_reader.close()
            raise

        try:
            # Metadata is parsed when a reader opens; reading it does not access the file.
            oldest_build_epoch = min(
                city_reader.metadata().build_epoch, asn_reader.metadata().build_epoch
            )
        except BaseException:
            city_reader.close()
            asn_reader.close()
            raise

        self.close()
        self._city_reader = city_reader
        self._asn_reader = asn_reader
        self._oldest_build_epoch = oldest_build_epoch
        self._provider = provider

    def close(self) -> None:
        """Close the open readers, set the provider to "none", and clear cached lookups."""
        if self._city_reader is not None:
            self._city_reader.close()
            self._city_reader = None
        if self._asn_reader is not None:
            self._asn_reader.close()
            self._asn_reader = None
        self._provider = "none"
        self._oldest_build_epoch = None
        self._ip_cache.clear()

    def __enter__(self) -> GeoInfo:
        """Return self for use as a context manager."""
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        """Close database readers on context exit."""
        self.close()

    def enrich(self, connections: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Enrich connection dictionaries in-place using raddr_ip.

        Args:
            connections: List of connection dicts.

        Returns:
            The same list object, enriched in-place.
        """
        if not isinstance(connections, list) or not connections:
            return connections

        if not self.enabled:
            return connections

        for conn in connections:
            if not isinstance(conn, dict):
                continue

            ip = conn.get("raddr_ip")
            if not isinstance(ip, str) or not ip:
                continue

            geo = self.lookup(ip)
            conn["lat"] = geo["lat"]
            conn["lon"] = geo["lon"]
            conn["city"] = geo["city"]
            conn["country"] = geo["country"]
            conn["country_code"] = geo["country_code"]
            conn["asn"] = geo["asn"]
            conn["asn_org"] = geo["asn_org"]

        return connections

    def lookup(self, ip: str) -> GeoResult:
        """Look up GeoIP and ASN data for an IP address.

        Returns:
            GeoResult with None for unavailable fields.
        """
        if not ip:
            return dict(_EMPTY_RESULT)

        cached = self._ip_cache_get(ip)
        if cached is not None:
            return dict(cached)

        result: GeoResult = {**_EMPTY_RESULT}

        if self._city_reader is not None:
            self._fill_city(ip, result)

        if self._asn_reader is not None:
            self._fill_asn(ip, result)

        self._ip_cache_put(ip, result)
        return result

    def _fill_city(self, ip: str, result: GeoResult) -> None:
        """Fill city-related fields into result if available."""
        try:
            record = self._city_reader.get(ip) if self._city_reader else None
        except Exception:
            return

        if not isinstance(record, dict):
            return

        loc = record.get("location")
        if isinstance(loc, dict):
            lat = loc.get("latitude")
            lon = loc.get("longitude")
            result["lat"] = float(lat) if isinstance(lat, (int, float)) else None
            result["lon"] = float(lon) if isinstance(lon, (int, float)) else None

        city_block = record.get("city")
        if isinstance(city_block, dict):
            names = city_block.get("names")
            if isinstance(names, dict):
                name = names.get("en")
                result["city"] = name if isinstance(name, str) and name else None

        country_block = record.get("country")
        if isinstance(country_block, dict):
            names = country_block.get("names")
            if isinstance(names, dict):
                name = names.get("en")
                result["country"] = name if isinstance(name, str) and name else None

            code = country_block.get("iso_code")
            result["country_code"] = code if isinstance(code, str) and code else None

    def _fill_asn(self, ip: str, result: GeoResult) -> None:
        """Fill ASN-related fields into result if available."""
        try:
            record = self._asn_reader.get(ip) if self._asn_reader else None
        except Exception:
            return

        if not isinstance(record, dict):
            return

        asn_num = record.get("autonomous_system_number")
        result["asn"] = int(asn_num) if isinstance(asn_num, int) else None

        org = record.get("autonomous_system_organization")
        result["asn_org"] = org if isinstance(org, str) and org else None

    def _ip_cache_get(self, ip: str) -> GeoResult | None:
        """Return cached value and refresh LRU order."""
        if self._cache_size <= 0:
            return None
        val = self._ip_cache.get(ip)
        if val is None:
            return None
        self._ip_cache.move_to_end(ip, last=True)
        return val

    def _ip_cache_put(self, ip: str, result: GeoResult) -> None:
        """Insert into cache and evict least-recently-used items if needed."""
        if self._cache_size <= 0:
            return
        self._ip_cache[ip] = result
        self._ip_cache.move_to_end(ip, last=True)
        while len(self._ip_cache) > self._cache_size:
            self._ip_cache.popitem(last=False)
