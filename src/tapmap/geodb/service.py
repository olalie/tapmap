"""GeoDB orchestration service for TapMap.

The service layer coordinates provider-specific operations and exposes a small
API suitable for callback orchestration in app.py.
"""

from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, TypedDict

from tapmap.runtime import RuntimeContext

from .dbip import DbIpProvider
from .maxmind import MaxMindProvider

logger = logging.getLogger(__name__)

class GeoDbResponse(TypedDict):
    """Service payload contract for GeoDB callbacks."""

    provider: Literal["maxmind", "dbip", "none"]
    city_installed: bool
    asn_installed: bool
    city_valid: bool
    asn_valid: bool
    local_version: str | None
    local_city_date: str | None
    local_asn_date: str | None
    local_display_date: str | None
    remote_version: str | None
    update_available: Literal["yes", "no", "unknown"]
    message: str
    error: str | None
    checked_at: str | None


@dataclass(frozen=True)
class GeoDbPair:
    """Identify the City and ASN database files of one provider."""

    provider: Literal["maxmind", "dbip"]
    city_db: Path
    asn_db: Path


STAGING_DIR_NAME = "geodb-staging"


class GeoDbService:
    """Coordinate local GeoDB status and provider operations.

    This class is intentionally minimal in Step 1. Operational methods are
    added in later implementation steps.
    """

    def __init__(self, runtime: RuntimeContext) -> None:
        self.runtime = runtime
        self.data_dir = runtime.geo_data_dir
        self.maxmind = MaxMindProvider(
            data_dir=self.data_dir,
            is_docker=runtime.is_docker,
        )
        self.dbip = DbIpProvider(data_dir=self.data_dir)
        self._busy = False

    @property
    def busy(self) -> bool:
        """Return whether a GeoDB operation is running."""
        return self._busy

    @staticmethod
    def _empty_status(message: str) -> GeoDbResponse:
        """Return default status for no active provider."""
        return {
            "provider": "none",
            "city_installed": False,
            "asn_installed": False,
            "city_valid": False,
            "asn_valid": False,
            "local_version": None,
            "local_city_date": None,
            "local_asn_date": None,
            "local_display_date": None,
            "remote_version": None,
            "update_available": "unknown",
            "message": message,
            "error": None,
            "checked_at": None,
        }

    def _build_active_status(
        self,
        provider: Literal["maxmind", "dbip"],
        local: dict[str, Any],
        message: str,
    ) -> GeoDbResponse:
        """Build active-provider status payload with stable keys."""
        return {
            "provider": provider,
            "city_installed": bool(local.get("city_installed", False)),
            "asn_installed": bool(local.get("asn_installed", False)),
            "city_valid": bool(local.get("city_valid", False)),
            "asn_valid": bool(local.get("asn_valid", False)),
            "local_version": local.get("local_version"),
            "local_city_date": local.get("local_city_date"),
            "local_asn_date": local.get("local_asn_date"),
            "local_display_date": local.get("local_display_date"),
            "remote_version": None,
            "update_available": "unknown",
            "message": message,
            "error": None,
            "checked_at": None,
        }

    @staticmethod
    def _add_checked_at(status: GeoDbResponse) -> GeoDbResponse:
        """Return response adjusted to final caller-visible state."""
        status["checked_at"] = datetime.now().isoformat()
        return status

    @staticmethod
    def _pair_is_valid(local: dict[str, Any]) -> bool:
        """Return True when both City and ASN files are valid MMDB files."""
        return bool(local.get("city_valid", False) and local.get("asn_valid", False))

    @staticmethod
    def _provider_file_names(provider: Literal["maxmind", "dbip"]) -> tuple[str, str]:
        """Return City and ASN filenames for one provider."""
        if provider == "maxmind":
            return MaxMindProvider.CITY_FILENAME, MaxMindProvider.ASN_FILENAME
        return DbIpProvider.CITY_FILENAME, DbIpProvider.ASN_FILENAME

    def _validate_staged_pair(
        self,
        provider: Literal["maxmind", "dbip"],
        staged_dir: Path,
    ) -> bool:
        """Return True when staged City and ASN files are both valid for provider."""
        if provider == "maxmind":
            local = MaxMindProvider(staged_dir).get_local_status()
        else:
            local = DbIpProvider(staged_dir).get_local_status()
        return self._pair_is_valid(local)

    def _activate_staged_pair(
        self,
        provider: Literal["maxmind", "dbip"],
        staged_dir: Path,
    ) -> None:
        """Replace live provider files with validated staged files."""
        city_name, asn_name = self._provider_file_names(provider)
        staged_city = staged_dir / city_name
        staged_asn = staged_dir / asn_name

        live_city = self.data_dir / city_name
        live_asn = self.data_dir / asn_name

        staged_city.replace(live_city)
        staged_asn.replace(live_asn)

    def _install_provider(self, provider: Literal["maxmind", "dbip"]) -> GeoDbResponse:
        """Run staged install for one provider and return resulting status.

        Stage downloads in `data_dir/geodb-staging`, emptied before the download
        and removed afterwards.
        """
        staged_dir = self.data_dir / STAGING_DIR_NAME
        try:
            try:
                # Leftovers from an interrupted operation are removed here.
                if staged_dir.exists():
                    shutil.rmtree(staged_dir)
                staged_dir.mkdir()
                if provider == "maxmind":
                    self.maxmind.download_pair_to(staged_dir)
                else:
                    self.dbip.download_pair_to(staged_dir)
            except Exception:
                logger.exception("Unable to download provider databases")
                status = self.local_status()
                status["message"] = "Unable to download provider databases"
                status["error"] = "download_failed"
                return status

            if not self._validate_staged_pair(provider, staged_dir):
                status = self.local_status()
                status["message"] = "Downloaded databases failed validation"
                status["error"] = "validation_failed"
                return status

            try:
                self._activate_staged_pair(provider, staged_dir)
            except Exception:
                logger.exception("Unable to activate downloaded databases")
                status = self.local_status()
                status["message"] = "Unable to activate downloaded databases"
                status["error"] = "activation_failed"
                return status
        finally:
            # Best effort; the next operation empties the directory again.
            shutil.rmtree(staged_dir, ignore_errors=True)

        status = self.local_status()
        status["message"] = "Database installation completed"
        status["error"] = None
        return status

    def _select_valid_pair(
        self,
    ) -> tuple[Literal["maxmind", "dbip"], dict[str, Any]] | None:
        """Return the provider and local status of the selected valid pair, or None.

        Select MaxMind when its pair is valid, otherwise DB-IP when its pair is
        valid. A pair is valid only when both of its own files are valid.
        """
        maxmind_local = self.maxmind.get_local_status()
        if self._pair_is_valid(maxmind_local):
            return "maxmind", maxmind_local

        dbip_local = self.dbip.get_local_status()
        if self._pair_is_valid(dbip_local):
            return "dbip", dbip_local

        return None

    def selected_pair(self) -> GeoDbPair | None:
        """Return the database pair to open from disk, or None without a valid pair."""
        selection = self._select_valid_pair()
        if selection is None:
            return None

        provider, _ = selection
        city_name, asn_name = self._provider_file_names(provider)
        return GeoDbPair(
            provider=provider,
            city_db=self.data_dir / city_name,
            asn_db=self.data_dir / asn_name,
        )

    def local_status(self) -> GeoDbResponse:
        """Return the status of the disk-selected pair (see `selected_pair`).

        The installed/valid/date/version fields describe only the selected
        provider, not all provider files present on disk.
        """
        selection = self._select_valid_pair()
        if selection is None:
            status = self._empty_status("No valid GeoIP provider databases detected.")
            return self._add_checked_at(status)

        provider, local = selection
        message = {
            "maxmind": "MaxMind GeoLite2 databases detected",
            "dbip": "DB-IP Lite databases detected",
        }[provider]
        return self._add_checked_at(
            self._build_active_status(provider=provider, local=local, message=message)
        )

    def recheck(self) -> GeoDbResponse:
        """Re-evaluate local database status."""
        return self.local_status()

    def install(self, provider: str) -> GeoDbResponse:
        """Install provider databases using staged download and validation."""
        status = self.local_status()

        if self._busy:
            status["message"] = "Another GeoDB operation is already running"
            status["error"] = "busy"
            return status

        if provider not in {"maxmind", "dbip"}:
            status["message"] = "Unknown provider requested for installation"
            status["error"] = "invalid_provider"
            return status

        self._busy = True
        try:
            return self._install_provider(provider)
        finally:
            self._busy = False

    def update(self) -> GeoDbResponse:
        """Update currently active provider after explicit version comparison."""
        status = self.local_status()

        if self._busy:
            status["message"] = "Another GeoDB operation is already running"
            status["error"] = "busy"
            return status

        self._busy = True
        try:
            provider = status["provider"]
            local_version = status["local_version"]

            if provider == "none":
                status["message"] = "No active provider available for update"
                status["error"] = "no_provider"
                return status

            if not isinstance(local_version, str) or not local_version:
                status["message"] = "Unable to determine local provider version"
                status["error"] = "local_version_missing"
                return status

            if provider == "maxmind" and not self.maxmind.credentials_exist():
                status["message"] = (
                    "Configure MaxMind Account ID and License Key before updating databases"
                )
                status["error"] = "credentials_missing"
                status["update_available"] = "unknown"
                return status

            try:
                if provider == "maxmind":
                    remote_version = self.maxmind.fetch_remote_version()
                else:
                    remote_version = self.dbip.fetch_remote_version()
            except ValueError as exc:
                status["message"] = str(exc)
                status["error"] = "credentials_missing"
                status["update_available"] = "unknown"
                return status

            except Exception:
                logger.exception("Unable to check for database updates")
                status["message"] = "Unable to check for database updates"
                status["error"] = "remote_check_failed"
                status["update_available"] = "unknown"
                return status

            status["remote_version"] = remote_version

            if not self._is_remote_newer(local_version, remote_version):
                status["update_available"] = "no"
                status["message"] = "Databases are already up to date"
                status["error"] = None
                return status

            result = self._install_provider(provider)
            result["remote_version"] = remote_version
            result["update_available"] = "no"
            result["message"] = "Database update completed"
            return result
        finally:
            self._busy = False

    @staticmethod
    def _is_remote_newer(
        local_version: str,
        remote_version: str,
    ) -> bool:
        """Return True when remote version is newer than local version."""
        return remote_version > local_version
