"""Test MaxMind downloads and license key exposure in errors and logs."""

from __future__ import annotations

import io
import tarfile
import traceback
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import requests

from tapmap.app import APP_META
from tapmap.geodb.maxmind import InvalidCredentialsError, MaxMindProvider
from tapmap.geodb.service import GeoDbService
from tapmap.runtime import RuntimeContext

LICENSE_KEY = "supersecretlicensekey123"
ACCOUNT_ID = "12345"


def _http_error(status_code: int, url: str) -> requests.HTTPError:
    """Build an HTTPError the way requests.Response.raise_for_status() would."""
    response = requests.Response()
    response.status_code = status_code
    response.url = url
    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        return exc
    raise AssertionError("status_code did not trigger raise_for_status")


def _leaking_url(provider: MaxMindProvider, edition_id: str) -> str:
    """Return a MaxMind download URL containing the license key."""
    return provider._download_url(edition_id, LICENSE_KEY)


def _assert_license_key_absent(exc: BaseException) -> None:
    """Assert the license key is absent from exc's message and formatted traceback."""
    assert LICENSE_KEY not in str(exc)

    # Same rendering logger.exception() uses: proves the key can't reach tapmap.log.
    formatted = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    assert LICENSE_KEY not in formatted


def _runtime_ctx(tmp_path: Path) -> RuntimeContext:
    """Build a minimal runtime context for GeoDbService construction."""
    return RuntimeContext(
        meta=APP_META,
        app_data_dir=tmp_path,
        run_dir=tmp_path,
        is_frozen=False,
        net_backend="psutil",
        net_backend_version="test",
        server_host="127.0.0.1",
        server_port=8050,
        launch_browser=True,
        cache_retention_min=0,
        is_docker=False,
        location_override=None,
        security_extensions_dir=tmp_path,
        tray_icon_path=tmp_path / "tapmap.ico",
        notification_learning_days=7,
    )


class TestValidateCredentials:
    @pytest.mark.parametrize(
        ("status_code", "expected_message", "is_rejected"),
        [
            (401, "Invalid MaxMind credentials.", True),
            (500, "MaxMind request failed (HTTP 500).", False),
        ],
    )
    def test_http_error_does_not_leak_license_key(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        status_code: int,
        expected_message: str,
        is_rejected: bool,
    ) -> None:
        """Keep the public message, drop the raw request error, and mark only a 401 as rejected."""
        provider = MaxMindProvider(tmp_path)
        url = _leaking_url(provider, provider.CITY_DOWNLOAD_NAME)

        def fake_head(*_args: Any, **_kwargs: Any) -> Any:
            raise _http_error(status_code, url)

        monkeypatch.setattr(requests, "head", fake_head)

        with pytest.raises(ValueError) as exc_info:
            provider.validate_credentials(ACCOUNT_ID, LICENSE_KEY)

        assert str(exc_info.value) == expected_message
        assert isinstance(exc_info.value, InvalidCredentialsError) is is_rejected
        _assert_license_key_absent(exc_info.value)

    def test_connection_error_does_not_leak_license_key(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """requests.ConnectionError has no response; this except clause must also drop it."""
        provider = MaxMindProvider(tmp_path)
        url = _leaking_url(provider, provider.CITY_DOWNLOAD_NAME)
        message = (
            f"HTTPSConnectionPool(host='download.maxmind.com', port=443): "
            f"Max retries exceeded with url: {url}"
        )

        def fake_head(*_args: Any, **_kwargs: Any) -> Any:
            raise requests.ConnectionError(message)

        monkeypatch.setattr(requests, "head", fake_head)

        with pytest.raises(ValueError) as exc_info:
            provider.validate_credentials(ACCOUNT_ID, LICENSE_KEY)

        assert str(exc_info.value) == "Unable to contact MaxMind."
        _assert_license_key_absent(exc_info.value)


class TestFetchRemoteVersion:
    def test_remote_version_is_oldest_file_name_release_date(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Use the release date in the file name, not the later Last-Modified date."""
        provider = MaxMindProvider(tmp_path)
        monkeypatch.setattr(provider, "load_credentials", lambda: (ACCOUNT_ID, LICENSE_KEY))
        # Observed on 2026-12-07: City built 2026-12-04 21:59 UTC, published after midnight.
        headers = {
            provider.CITY_DOWNLOAD_NAME: {
                "Content-Disposition": "attachment; filename=GeoLite2-City_20261204.tar.gz",
                "Last-Modified": "Sat, 05 Dec 2026 01:30:46 GMT",
            },
            provider.ASN_DOWNLOAD_NAME: {
                "Content-Disposition": "attachment; filename=GeoLite2-ASN_20261206.tar.gz",
                "Last-Modified": "Sun, 06 Dec 2026 08:30:22 GMT",
            },
        }

        def fake_head(url: str, **_kwargs: Any) -> MagicMock:
            """Return the headers of the requested edition."""
            edition_id = next(name for name in headers if f"edition_id={name}&" in url)
            return MagicMock(headers=headers[edition_id])

        monkeypatch.setattr(requests, "head", fake_head)

        assert provider.fetch_remote_version() == "2026-12-04"

    @pytest.mark.parametrize(
        ("status_code", "expected_type", "expected_message"),
        [
            (401, InvalidCredentialsError, "Invalid MaxMind credentials."),
            (503, RuntimeError, "Unable to fetch MaxMind remote version"),
        ],
    )
    def test_head_failure_does_not_leak_license_key(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        status_code: int,
        expected_type: type[Exception],
        expected_message: str,
    ) -> None:
        """A failed remote-version check reports rejected credentials apart, without the key."""
        provider = MaxMindProvider(tmp_path)
        monkeypatch.setattr(provider, "load_credentials", lambda: (ACCOUNT_ID, LICENSE_KEY))
        url = _leaking_url(provider, provider.CITY_DOWNLOAD_NAME)

        def fake_head(*_args: Any, **_kwargs: Any) -> Any:
            raise _http_error(status_code, url)

        monkeypatch.setattr(requests, "head", fake_head)

        with pytest.raises(expected_type) as exc_info:
            provider.fetch_remote_version()

        assert str(exc_info.value) == expected_message
        _assert_license_key_absent(exc_info.value)


class TestDownloadPair:
    def test_download_pair_extracts_mmdb_files_and_removes_archives(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Write each edition's MMDB file from its streamed archive and remove the archive."""
        provider = MaxMindProvider(tmp_path)
        monkeypatch.setattr(provider, "load_credentials", lambda: (ACCOUNT_ID, LICENSE_KEY))

        def fake_get(url: str, **kwargs: Any) -> MagicMock:
            """Return a streamed tar.gz archive with the edition's MMDB file in a subdirectory."""
            assert kwargs["stream"] is True
            edition_id = next(
                name
                for name in (provider.CITY_DOWNLOAD_NAME, provider.ASN_DOWNLOAD_NAME)
                if f"edition_id={name}&" in url
            )
            content = edition_id.encode()
            archive_bytes = io.BytesIO()
            with tarfile.open(fileobj=archive_bytes, mode="w:gz") as archive:
                member = tarfile.TarInfo(f"{edition_id}_20261201/{edition_id}.mmdb")
                member.size = len(content)
                archive.addfile(member, io.BytesIO(content))
            response = MagicMock()
            response.__enter__.return_value = response
            response.iter_content.return_value = [archive_bytes.getvalue()]
            return response

        monkeypatch.setattr(requests, "get", fake_get)

        provider.download_pair_to(tmp_path)

        assert (tmp_path / "GeoLite2-City.mmdb").read_bytes() == b"GeoLite2-City"
        assert (tmp_path / "GeoLite2-ASN.mmdb").read_bytes() == b"GeoLite2-ASN"
        assert sorted(path.name for path in tmp_path.iterdir()) == [
            "GeoLite2-ASN.mmdb",
            "GeoLite2-City.mmdb",
        ]

    def test_download_failure_does_not_leak_license_key(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """A failed database download must not chain the raw request error."""
        provider = MaxMindProvider(tmp_path)
        monkeypatch.setattr(provider, "load_credentials", lambda: (ACCOUNT_ID, LICENSE_KEY))
        url = _leaking_url(provider, provider.CITY_DOWNLOAD_NAME)

        def fake_get(*_args: Any, **_kwargs: Any) -> Any:
            raise _http_error(429, url)

        monkeypatch.setattr(requests, "get", fake_get)

        with pytest.raises(RuntimeError) as exc_info:
            provider.download_pair_to(tmp_path / "staged")

        assert str(exc_info.value) == "Unable to download MaxMind database"
        _assert_license_key_absent(exc_info.value)

    def test_install_failure_not_logged_with_license_key(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """GeoDbService.install() must log a failed MaxMind download without the license key."""
        service = GeoDbService(_runtime_ctx(tmp_path))
        monkeypatch.setattr(
            service.maxmind, "load_credentials", lambda: (ACCOUNT_ID, LICENSE_KEY)
        )
        url = _leaking_url(service.maxmind, service.maxmind.CITY_DOWNLOAD_NAME)

        def fake_get(*_args: Any, **_kwargs: Any) -> Any:
            raise _http_error(500, url)

        monkeypatch.setattr(requests, "get", fake_get)

        with caplog.at_level("ERROR", logger="tapmap.geodb.service"):
            response = service.install("maxmind", lambda _pair: None)

        assert response["error"] == "download_failed"
        assert response["message"] == "Unable to download MaxMind GeoLite2 databases"
        assert LICENSE_KEY not in caplog.text
