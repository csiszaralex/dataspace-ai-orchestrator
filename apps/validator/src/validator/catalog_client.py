"""Catalog client for /validate/{resourceId}.

Reads the DataResource self-description from the public catalog route
``GET {base}/catalog/dataresources/{id}`` and validates its ``anonymized_extract`` sample.
Writes (``PATCH {base}/dataresources/{id}``) are allowed only with CATALOG_WRITE_ENABLED=true
AND a stub base URL — the live VisionsTrust catalogue is read-only for this project.
"""

from __future__ import annotations

import json
import os
from typing import Any
from urllib.parse import quote, urlparse

import httpx

from .logging_config import get_logger
from .models import OverallStatus

log = get_logger("validator.catalog")

DEFAULT_BASE_URL = "https://api.visionstrust.com/v1"
STUB_HOSTS = {"localhost", "127.0.0.1", "catalog-stub"}
TIMEOUT = 20.0

QUALITY_SCORES: dict[OverallStatus, float | None] = {
    OverallStatus.VALID: 1.0,
    OverallStatus.VALID_WITH_WARNING: 0.7,
    OverallStatus.INVALID_MISSING_REQUIRED: 0.3,
    OverallStatus.INVALID_SEMANTIC_MISMATCH: 0.0,
    OverallStatus.INVALID_STRUCTURE: 0.0,
    OverallStatus.INVALID_UNKNOWN_PROFILE: 0.0,
    OverallStatus.NO_SAMPLE: None,
}


class CatalogError(Exception):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def env_flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    return default if raw is None else raw.strip().lower() in ("1", "true", "yes", "on")


def is_stub_url(url: str) -> bool:
    return (urlparse(url).hostname or "") in STUB_HOSTS


def quality_score(status: OverallStatus) -> float | None:
    return QUALITY_SCORES.get(status, 0.0)


def extract_sample(resource: dict[str, Any]) -> dict[str, Any] | None:
    """The PTX ``anonymized_extract`` as one record: dict, JSON string of a dict, or the first
    dict of a list. Anything else (empty, unparsable, no dict) -> None."""
    raw = resource.get("anonymized_extract")
    if isinstance(raw, str):
        if not raw.strip():
            return None
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return None
    if isinstance(raw, list):
        raw = next((item for item in raw if isinstance(item, dict)), None)
    return raw if isinstance(raw, dict) else None


class CatalogClient:
    def __init__(
        self,
        base_url: str | None = None,
        token: str | None = None,
        write_enabled: bool | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        resolved = base_url or os.environ.get("CATALOG_API_URL") or DEFAULT_BASE_URL
        self.base_url = resolved.rstrip("/")
        self._token = token if token is not None else os.getenv("CATALOG_API_TOKEN", "")
        self._write_enabled = (
            write_enabled if write_enabled is not None
            else env_flag("CATALOG_WRITE_ENABLED", False)
        )
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {"accept": "application/json"}
        if self._token:
            headers["authorization"] = f"Bearer {self._token}"
        return headers

    def can_write(self) -> bool:
        return self._write_enabled and is_stub_url(self.base_url)

    async def _get_json(self, url: str, what: str, item_id: str) -> dict[str, Any]:
        """Közös GET-hibakezelés: hálózati hiba, 404, egyéb hiba, nem-JSON, hiányzó ``_id``."""
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=TIMEOUT) as client:
                res = await client.get(url, headers=self._headers())
        except httpx.HTTPError as exc:
            raise CatalogError(f"catalog unreachable: {exc}") from exc
        if res.status_code == 404:
            raise CatalogError(f"{what} not found: {item_id}", status=404)
        if res.status_code >= 400:
            raise CatalogError(f"catalog {res.status_code} on {url}", status=res.status_code)
        try:
            data = res.json()
        except ValueError as exc:
            raise CatalogError(
                f"catalog returned non-JSON on {url}", status=res.status_code
            ) from exc
        if not isinstance(data, dict) or not isinstance(data.get("_id"), str):
            raise CatalogError(f"{what} not found: {item_id}", status=404)
        return data

    async def get_resource(self, resource_id: str) -> dict[str, Any]:
        url = f"{self.base_url}/catalog/dataresources/{quote(resource_id, safe='')}"
        return await self._get_json(url, "resource", resource_id)

    async def get_offering(self, offering_id: str) -> dict[str, Any]:
        url = f"{self.base_url}/serviceofferings/{quote(offering_id, safe='')}?populated=true"
        return await self._get_json(url, "offering", offering_id)

    async def patch_quality(
        self, resource_id: str, score: float, validated_at: str,
        declaration: dict[str, Any] | None = None,
    ) -> bool:
        if not self.can_write():
            log.info("catalog: write disabled or non-stub URL, skipping qualityScore patch")
            return False
        url = f"{self.base_url}/dataresources/{quote(resource_id, safe='')}"
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=TIMEOUT) as client:
                res = await client.patch(
                    url, headers=self._headers(),
                    json={"qualityScore": score, "validatedAt": validated_at,
                          **({"qualityDeclaration": declaration} if declaration else {})},
                )
        except httpx.HTTPError as exc:
            raise CatalogError(f"catalog unreachable: {exc}") from exc
        if res.status_code >= 400:
            raise CatalogError(f"catalog {res.status_code} on PATCH {url}", status=res.status_code)
        return True
