"""Az ágens gépi olvasható mandátuma (DS4Skills UC-16): betöltés és determinisztikus ellenőrzés.
A formális (SHACL) ellenőrzést a validátor ds4s:AgentMandate profilja végzi az execute lépcső
elején; itt a tartalmi döntés születik akciónként."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

DEFAULT_MANDATE_FILE = Path(__file__).resolve().parent.parent.parent / "mandate.json"


@dataclass(frozen=True)
class MandateDecision:
    allowed: bool
    reason: str


@lru_cache(maxsize=4)
def load_mandate(path: str | None = None) -> dict[str, Any]:
    file = Path(path or os.getenv("AGENT_MANDATE_FILE") or DEFAULT_MANDATE_FILE)
    if not file.is_file():
        raise FileNotFoundError(f"agent mandate file not found: {file}")
    with open(file, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"agent mandate must be a JSON object: {file}")
    return data


def requires_approval(mandate: dict[str, Any]) -> bool:
    return bool(mandate.get("requiresHumanApproval", True))


def check_write(mandate: dict[str, Any], tool: str, writes_so_far: int,
                today: date | None = None) -> MandateDecision:
    today = today or datetime.now(UTC).date()
    status = str(mandate.get("status", "revoked"))
    if status != "active":
        return MandateDecision(False, f"mandate status is {status}")
    try:
        valid_from = date.fromisoformat(str(mandate.get("validFrom")))
        valid_until = date.fromisoformat(str(mandate.get("validUntil")))
    except ValueError:
        return MandateDecision(False, "mandate validity dates are unreadable")
    if not valid_from <= today <= valid_until:
        return MandateDecision(False, f"mandate not valid on {today.isoformat()}")
    if tool in (mandate.get("prohibitedActions") or []):
        return MandateDecision(False, f"action {tool} is prohibited by the mandate")
    if tool not in (mandate.get("allowedActions") or []):
        return MandateDecision(False, f"action {tool} is not in allowedActions")
    limit = int(mandate.get("maxWritesPerRun", 0))
    if writes_so_far >= limit:
        return MandateDecision(False, f"maxWritesPerRun={limit} reached")
    return MandateDecision(
        True, f"within mandate {mandate.get('mandateId')} v{mandate.get('version')}",
    )
