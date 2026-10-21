"""Élő mintákból (seed/live/*.json, 2026-10-21-i GET-ek) levezetett „üres" dokumentumok: minden
élő kulcs jelen van a típusának üres értékével ("" / 0 / False / [] / rekurzív dict)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

LIVE_DIR = Path(__file__).resolve().parent.parent.parent / "seed" / "live"

# Ezeket a hívó állítja be (hivatkozások, azonosítók, időbélyegek, JSON-LD kulcsok).
NESTED_REFERENCES = frozenset({
    "_id", "provider", "providedBy", "dataResources", "softwareResources", "policy",
    "createdAt", "updatedAt", "__v", "@context", "@type",
})


def load_sample(name: str) -> Any:
    return json.loads((LIVE_DIR / name).read_text(encoding="utf-8"))


def empty_like(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: empty_like(v) for k, v in value.items()}
    if isinstance(value, list):
        return []
    if isinstance(value, bool):
        return False
    if isinstance(value, int | float):
        return 0
    if isinstance(value, str):
        return ""
    return None


def defaults_from(sample: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    out = {k: v for k, v in empty_like(sample).items() if k not in NESTED_REFERENCES}
    out.update(overrides)
    return out


OFFERING_DEFAULTS = defaults_from(
    load_sample("serviceoffering_populated.json"),
    status="published", visible=True, currency="EUR", billingPeriod="Daily",
    schema_version="1.2.0", completion={"percentage": 100, "isComplete": True},
)
