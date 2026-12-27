"""GeoDB orchestration service for TapMap.

The service layer coordinates provider-specific operations and exposes a small
API suitable for callback orchestration in app.py.
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, TypedDict

from tapmap.runtime import RuntimeContext

from .dbip import DbIpProvider
from .maxmind import InvalidCredentialsError, MaxMindProvider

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


ActivatePair = Callable[[GeoDbPair], None]

STAGING_DIR_NAME = "geodb-staging"
PROVIDER_NAMES = {"maxmind": "MaxMind GeoLite2", "dbip": "DB-IP Lite"}


class GeoDbService:
    """Coordinate local GeoDB status and provider operations.

    This class is intentionally minimal in Step 1. Operational methods are
    added in later implementation steps.
    """

    def __init__(self, runtime: RuntimeContext) -> None:
        """Create the provider handlers for the runtime's GeoIP data directory."""
        self.runtime = runtime
        self.data_dir = runtime.geo_data_dir
        self.maxmind = MaxMindProvider(
            data_dir=self.data_dir,
            is_docker=runtime.is_docker,
        )
        self.dbip = DbIpProvider(data_dir=self.data_dir)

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

    def _place_staged_pair(
        self,
        provider: Literal["maxmind", "dbip"],
        staged_dir: Path,
    ) -> None:
        """Move validated staged files into the data directory, City first."""
        pair = self._disk_pair(provider)
        staged_dir.joinpath(pair.city_db.name).replace(pair.city_db)
        staged_dir.joinpath(pair.asn_db.name).replace(pair.asn_db)

    def _download_and_place(
        self, provider: Literal["maxmind", "dbip"], *, is_update: bool
    ) -> GeoDbResponse | None:
        """Download, validate and place provider's pair; return an error response on failure.

        Stage downloads in `data_dir/geodb-staging`, emptied before the download
        and removed afterwards. When placement fails, remove the placed files
        unless is_update.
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
                message = f"Unable to download {PROVIDER_NAMES[provider]} databases"
                logger.exception(message)
                return self._result(message, "download_failed")

            if not self._validate_staged_pair(provider, staged_dir):
                return self._result("Downloaded databases failed validation", "validation_failed")

            try:
                self._place_staged_pair(provider, staged_dir)
            except Exception:
                logger.exception("Unable to place downloaded databases")
                # Preserve existing provider files when an update fails.
                if not is_update:
                    self._remove_pair_files(provider)
                return self._result("Unable to place downloaded databases", "placement_failed")
        finally:
            # Best effort; the next operation empties the directory again.
            shutil.rmtree(staged_dir, ignore_errors=True)

        return None

    def _remove_pair_files(self, provider: Literal["maxmind", "dbip"]) -> bool:
        """Delete provider's City and ASN files; return True when neither remains.

        Log each file that cannot be deleted.
        """
        is_removed = True
        pair = self._disk_pair(provider)
        for path in (pair.city_db, pair.asn_db):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logger.warning("Unable to remove %s", path, exc_info=True)
                is_removed = False
        return is_removed

    def _result(self, message: str, error: str | None = None) -> GeoDbResponse:
        """Return the current local status with message and error."""
        status = self.local_status()
        status["message"] = message
        status["error"] = error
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

    def _disk_pair(self, provider: Literal["maxmind", "dbip"]) -> GeoDbPair:
        """Return provider's City and ASN paths in the data directory."""
        city_name, asn_name = self._provider_file_names(provider)
        return GeoDbPair(
            provider=provider,
            city_db=self.data_dir / city_name,
            asn_db=self.data_dir / asn_name,
        )

    def _has_valid_pair(self, provider: Literal["maxmind", "dbip"]) -> bool:
        """Return True when provider's City and ASN files in the data directory are valid."""
        local = (self.maxmind if provider == "maxmind" else self.dbip).get_local_status()
        return self._pair_is_valid(local)

    def selected_pair(self) -> GeoDbPair | None:
        """Return the database pair to open from disk, or None without a valid pair."""
        selection = self._select_valid_pair()
        if selection is None:
            return None

        provider, _ = selection
        return self._disk_pair(provider)

    def local_status(self) -> GeoDbResponse:
        """Return the status of the disk-selected pair (see `selected_pair`).

        The installed/valid/date/version fields describe only the selected
        provider, not all provider files present on disk.
        """
        selection = self._select_valid_pair()
        if selection is None:
            status = self._empty_status("No valid GeoIP database pair found")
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

    def install(self, provider: str, activate: ActivatePair) -> GeoDbResponse:
        """Make provider's pair the active pair and remove the other provider's pair.

        Reuse a valid pair of provider in the data directory, otherwise download,
        validate and place one. Call activate with the pair; activate raises when
        the pair cannot be opened. Remove the other provider's valid pair only
        after activate succeeds, and report a switch when that pair existed. When
        activate fails, remove the downloaded files and leave all other files in place.
        """
        if provider not in {"maxmind", "dbip"}:
            return self._result("Unknown provider requested for installation", "invalid_provider")

        is_reused = self._has_valid_pair(provider)
        if not is_reused:
            error_status = self._download_and_place(provider, is_update=False)
            if error_status is not None:
                return error_status

        try:
            activate(self._disk_pair(provider))
        except Exception:
            logger.exception("Unable to open %s databases", PROVIDER_NAMES[provider])
            if not is_reused:
                self._remove_pair_files(provider)
            return self._result("Unable to open the new databases", "activation_failed")

        previous = "dbip" if provider == "maxmind" else "maxmind"
        is_switch = self._has_valid_pair(previous)
        if not is_switch:
            return self._result("Database installation completed")
        if not self._remove_pair_files(previous):
            return self._result(
                f"Unable to remove {PROVIDER_NAMES[previous]} database files", "remove_failed"
            )
        return self._result(f"Switched to {PROVIDER_NAMES[provider]}")

    def update(self, activate: ActivatePair) -> GeoDbResponse:
        """Update the disk-selected provider when the remote version is newer.

        Download, validate and place the new pair, then call activate with it;
        activate raises when the pair cannot be opened. Placed files stay in
        place when placement or activation fails.
        """
        status = self.local_status()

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

        if provider == "maxmind":
            try:
                has_credentials = self.maxmind.credentials_exist()
            except Exception:
                logger.exception("Unable to read stored MaxMind credentials")
                status["message"] = "Unable to read stored MaxMind credentials"
                status["error"] = "credential_read_failed"
                status["update_available"] = "unknown"
                return status

            if not has_credentials:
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
        except InvalidCredentialsError as exc:
            status["message"] = str(exc)
            status["error"] = "credentials_invalid"
            status["update_available"] = "unknown"
            return status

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

        result = self._download_and_place(provider, is_update=True)
        if result is None:
            try:
                activate(self._disk_pair(provider))
            except Exception:
                logger.exception("Unable to open %s databases", PROVIDER_NAMES[provider])
                result = self._result("Unable to open the new databases", "activation_failed")

        if result is None:
            result = self._result("Database update completed")
            result["update_available"] = "no"
        else:
            result["update_available"] = "yes"
        result["remote_version"] = remote_version
        return result

    @staticmethod
    def _is_remote_newer(
        local_version: str,
        remote_version: str,
    ) -> bool:
        """Return True when remote version is newer than local version."""
        return remote_version > local_version
