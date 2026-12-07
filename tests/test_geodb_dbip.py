"""Test DB-IP database downloads."""

import gzip
import io
from pathlib import Path
from unittest.mock import MagicMock

from tapmap.geodb import dbip
from tapmap.geodb.dbip import DbIpProvider

DOWNLOAD_URL = "https://download.db-ip.com/free/dbip-{name}-lite-{version}.mmdb.gz"


def test_download_pair_to_writes_latest_release_decompressed(monkeypatch, tmp_path: Path) -> None:
    """Download the latest release of each database and write it decompressed."""
    pages = {
        DbIpProvider.CITY_PAGE_URL: " ".join(
            DOWNLOAD_URL.format(name="city", version=v) for v in ("2026-11", "2026-12")
        ),
        DbIpProvider.ASN_PAGE_URL: DOWNLOAD_URL.format(name="asn", version="2026-12"),
    }

    def fake_get(url: str, **kwargs: object) -> MagicMock:
        """Return the release page, or a streamed gzip file whose content is the download URL."""
        if url not in pages:
            assert kwargs["stream"] is True
        response = MagicMock()
        response.__enter__.return_value = response
        response.text = pages.get(url)
        response.raw = io.BytesIO(gzip.compress(url.encode()))
        return response

    monkeypatch.setattr(dbip.requests, "get", fake_get)

    DbIpProvider(tmp_path).download_pair_to(tmp_path)

    assert (tmp_path / "DBIP-City.mmdb").read_bytes() == DOWNLOAD_URL.format(
        name="city", version="2026-12"
    ).encode()
    assert (tmp_path / "DBIP-ASN.mmdb").read_bytes() == DOWNLOAD_URL.format(
        name="asn", version="2026-12"
    ).encode()
