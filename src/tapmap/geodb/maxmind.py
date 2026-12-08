"""MaxMind-specific GeoDB operations for TapMap.

Contains credential and remote/download logic specific to MaxMind GeoLite2.
"""

from __future__ import annotations

import json
import re
import shutil
import tarfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import keyring
import requests

from .mmdb import ASN_TYPE, CITY_TYPE, read_build_epoch


class InvalidCredentialsError(ValueError):
    """MaxMind credentials are incomplete or rejected by MaxMind."""


class MaxMindProvider:
    """Handle MaxMind provider-specific operations."""

    KEYRING_SERVICE = "tapmap_geolite2"
    ACCOUNT_ID_KEY = "account_id"
    LICENSE_KEY_NAME = "license_key"

    CITY_FILENAME = "GeoLite2-City.mmdb"
    ASN_FILENAME = "GeoLite2-ASN.mmdb"

    CITY_DOWNLOAD_NAME = "GeoLite2-City"
    ASN_DOWNLOAD_NAME = "GeoLite2-ASN"
    BASE_URL = "https://download.maxmind.com/app/geoip_download"

    def __init__(
        self,
        data_dir: Path,
        is_docker: bool = False,
    ) -> None:
        """Use data_dir for databases and, in Docker, the credential file."""
        self.data_dir = Path(data_dir)
        self.is_docker = is_docker

    @property
    def city_path(self) -> Path:
        """Return expected path for MaxMind City database."""
        return self.data_dir / self.CITY_FILENAME

    @property
    def asn_path(self) -> Path:
        """Return expected path for MaxMind ASN database."""
        return self.data_dir / self.ASN_FILENAME

    @property
    def credentials_path(self) -> Path:
        """Return Docker credential file path."""
        return self.data_dir / "maxmind.json"

    @staticmethod
    def _epoch_to_date(epoch: int | None) -> str | None:
        """Format epoch as YYYY-MM-DD in UTC."""
        if epoch is None:
            return None
        return datetime.fromtimestamp(epoch, tz=UTC).strftime("%Y-%m-%d")

    def get_local_status(self) -> dict[str, Any]:
        """Return local MaxMind pair presence/validity and version/date values."""
        city_installed = self.city_path.exists()
        asn_installed = self.asn_path.exists()

        city_epoch = read_build_epoch(self.city_path, CITY_TYPE)
        asn_epoch = read_build_epoch(self.asn_path, ASN_TYPE)

        city_valid = city_epoch is not None
        asn_valid = asn_epoch is not None

        city_date = self._epoch_to_date(city_epoch)
        asn_date = self._epoch_to_date(asn_epoch)

        local_version: str | None = None
        local_display_date: str | None = None
        if city_valid and asn_valid and city_epoch is not None and asn_epoch is not None:
            # For update logic, use the minimum (oldest) comparable local build key.
            local_version = self._epoch_to_date(min(city_epoch, asn_epoch))
            # For UI display, show minimum freshness across the active pair.
            local_display_date = self._epoch_to_date(min(city_epoch, asn_epoch))

        return {
            "city_installed": city_installed,
            "asn_installed": asn_installed,
            "city_valid": city_valid,
            "asn_valid": asn_valid,
            "local_version": local_version,
            "local_city_date": city_date,
            "local_asn_date": asn_date,
            "local_display_date": local_display_date,
        }

    @classmethod
    def _download_url(cls, edition_id: str, license_key: str) -> str:
        """Build MaxMind download URL for one edition."""
        # URL embeds license_key: raise request errors below with `from None`,
        # never chain them, or the key resurfaces in logged tracebacks.
        return f"{cls.BASE_URL}?edition_id={edition_id}&license_key={license_key}&suffix=tar.gz"

    def load_credentials(self) -> tuple[str, str]:
        """Load MaxMind credentials."""
        if self.is_docker:
            account_id, license_key = self.stored_credentials()

            if not account_id or not license_key:
                raise ValueError("MaxMind credentials are not configured")

            return account_id, license_key

        account_id = keyring.get_password(
            self.KEYRING_SERVICE,
            self.ACCOUNT_ID_KEY,
        )
        license_key = keyring.get_password(
            self.KEYRING_SERVICE,
            self.LICENSE_KEY_NAME,
        )

        if not account_id or not license_key:
            raise ValueError("MaxMind credentials are not configured")

        return account_id, license_key

    def credentials_exist(self) -> bool:
        """Return whether MaxMind credentials are available."""
        if self.is_docker:
            return self.credentials_path.exists()

        account_id = keyring.get_password(
            self.KEYRING_SERVICE,
            self.ACCOUNT_ID_KEY,
        )
        license_key = keyring.get_password(
            self.KEYRING_SERVICE,
            self.LICENSE_KEY_NAME,
        )

        return bool(account_id and license_key)

    def stored_credentials(self) -> tuple[str | None, str | None]:
        """Return stored MaxMind credentials without enforcing completeness."""
        if self.is_docker:
            if not self.credentials_path.exists():
                return None, None

            try:
                data = json.loads(self.credentials_path.read_text())
            except Exception:
                return None, None

            return (
                data.get("account_id"),
                data.get("license_key"),
            )

        account_id = keyring.get_password(
            self.KEYRING_SERVICE,
            self.ACCOUNT_ID_KEY,
        )
        license_key = keyring.get_password(
            self.KEYRING_SERVICE,
            self.LICENSE_KEY_NAME,
        )

        return account_id, license_key

    def register_credentials(self, account_id: str, license_key: str) -> None:
        """Persist MaxMind credentials."""
        if not account_id or not license_key:
            raise ValueError("Account ID and license key are required")

        if self.is_docker:
            data = {
                "account_id": account_id,
                "license_key": license_key,
            }

            self.credentials_path.write_text(
                json.dumps(data, indent=2),
                encoding="utf-8",
            )

            self.credentials_path.chmod(0o600)

            return

        keyring.set_password(
            self.KEYRING_SERVICE,
            self.ACCOUNT_ID_KEY,
            account_id,
        )

        keyring.set_password(
            self.KEYRING_SERVICE,
            self.LICENSE_KEY_NAME,
            license_key,
        )

    def validate_credentials(self, account_id: str, license_key: str) -> None:
        """Validate MaxMind credentials with one HEAD request.

        Raises:
            InvalidCredentialsError: Credentials are incomplete or rejected (HTTP 401).
            ValueError: MaxMind cannot be reached or reports another failure.
        """
        if not account_id or not license_key:
            raise InvalidCredentialsError("Account ID and license key are required")

        url = self._download_url(self.CITY_DOWNLOAD_NAME, license_key)

        try:
            response = requests.head(
                url,
                auth=(account_id, license_key),
                timeout=30,
                allow_redirects=True,
            )
            response.raise_for_status()

        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else None

            if status == 401:
                raise InvalidCredentialsError("Invalid MaxMind credentials.") from None

            if status == 429:
                raise ValueError(
                    "Too many MaxMind requests. Please wait a few minutes and try again."
                ) from None

            if status == 503:
                raise ValueError("MaxMind service unavailable. Please try again later.") from None

            raise ValueError(f"MaxMind request failed (HTTP {status}).") from None

        except requests.RequestException:
            raise ValueError("Unable to contact MaxMind.") from None

    def _remote_release_date(self, edition_id: str) -> str:
        """Return the remote release date (YYYY-MM-DD) of one MaxMind edition.

        Raises:
            InvalidCredentialsError: MaxMind rejects the stored credentials (HTTP 401).
            RuntimeError: The request fails otherwise, or the response names no release date.
        """
        account_id, license_key = self.load_credentials()
        url = self._download_url(edition_id, license_key)

        try:
            response = requests.head(
                url,
                auth=(account_id, license_key),
                timeout=60,
                allow_redirects=True,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            if exc.response is not None and exc.response.status_code == 401:
                raise InvalidCredentialsError("Invalid MaxMind credentials.") from None
            raise RuntimeError("Unable to fetch MaxMind remote version") from None

        # The file name date matches the local build date (e.g. GeoLite2-City_20261204.tar.gz).
        # Last-Modified is the later publication time and can fall on the next day.
        match = re.search(
            r"_(\d{4})(\d{2})(\d{2})\.tar\.gz",
            response.headers.get("Content-Disposition", ""),
        )
        if match is None:
            raise RuntimeError("Unable to parse MaxMind remote version")
        return "-".join(match.groups())

    def fetch_remote_version(self) -> str:
        """Return MaxMind remote version key for update logic.

        Uses the minimum (oldest) City/ASN release date.
        """
        return min(
            self._remote_release_date(self.CITY_DOWNLOAD_NAME),
            self._remote_release_date(self.ASN_DOWNLOAD_NAME),
        )

    def _download_edition_to(self, *, edition_id: str, target_path: Path) -> Path:
        """Download one MaxMind edition archive next to target_path and extract its MMDB file.

        The archive is removed after extraction.
        """
        account_id, license_key = self.load_credentials()
        url = self._download_url(edition_id, license_key)
        archive_path = target_path.with_name(f"{edition_id}.tar.gz")

        try:
            with requests.get(
                url,
                auth=(account_id, license_key),
                timeout=120,
                stream=True,
            ) as response:
                response.raise_for_status()
                with open(archive_path, "wb") as archive_file:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        archive_file.write(chunk)
        except requests.RequestException:
            raise RuntimeError("Unable to download MaxMind database") from None

        with tarfile.open(archive_path, "r:gz") as archive:
            mmdb_member = next(
                (
                    member
                    for member in archive.getmembers()
                    if member.isfile() and member.name.endswith(".mmdb")
                ),
                None,
            )
            if mmdb_member is None:
                raise RuntimeError("Unable to download MaxMind database")
            with archive.extractfile(mmdb_member) as source, open(target_path, "wb") as destination:
                shutil.copyfileobj(source, destination)

        archive_path.unlink()
        return target_path

    def download_pair_to(self, target_dir: Path) -> tuple[Path, Path]:
        """Download MaxMind City/ASN databases into target_dir.

        Returns paths to downloaded City and ASN files.
        """
        target = Path(target_dir)
        target.mkdir(parents=True, exist_ok=True)

        city_target = target / self.CITY_FILENAME
        asn_target = target / self.ASN_FILENAME

        city_path = self._download_edition_to(
            edition_id=self.CITY_DOWNLOAD_NAME,
            target_path=city_target,
        )
        asn_path = self._download_edition_to(
            edition_id=self.ASN_DOWNLOAD_NAME,
            target_path=asn_target,
        )

        return city_path, asn_path
