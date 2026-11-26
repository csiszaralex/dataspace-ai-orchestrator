"""Test doubles: the generic fakes live in `orchestrator.testing` and are re-exported here, so
the test files import every double from one module; the catalogue stub world below is
specific to the contract, sign and exchange tests.
"""

from __future__ import annotations

import json
from typing import Any

from orchestrator.mcp_client import ToolError
from orchestrator.testing import (
    FakeLlm,
    FakeMcp,
    Handler,
    fake_message,
    fallback_block,
    text_block,
    tool_use_block,
)

__all__ = [
    "CONSUMER_OFFERING", "NAMES", "PRINCIPAL", "PROVIDER", "PROVIDER_OFFERING", "FakeLlm",
    "FakeMcp", "Handler", "catalogue_read_handlers", "fake_message", "fallback_block",
    "negotiation_record", "text_block", "tool_use_block",
]


# --- catalogue stub world for the contract, sign and exchange tests -------------------------

PRINCIPAL = "aaaaaaaaaaaaaaaaaaaa0010"
PROVIDER = "aaaaaaaaaaaaaaaaaaaa0001"
PROVIDER_OFFERING = "bbbbbbbbbbbbbbbbbbbb0001"
CONSUMER_OFFERING = "bbbbbbbbbbbbbbbbbbbb0010"
NAMES = {PROVIDER: "Provider Ltd", PRINCIPAL: "Consumer Corp",
         PROVIDER_OFFERING: "Grades API", CONSUMER_OFFERING: "Skills Dashboard"}


def negotiation_record(**overrides: Any) -> dict[str, Any]:
    """A SignatureReady negotiation shaped like the catalogue stub's record."""
    record: dict[str, Any] = {
        "_id": "n1", "provider": PROVIDER, "consumer": PRINCIPAL,
        "providerServiceOffering": PROVIDER_OFFERING, "consumerServiceOffering": CONSUMER_OFFERING,
        "purpose": "L&D", "negotiationStatus": "SignatureReady", "exchangeable": True,
        "notExchangeableReason": None, "ecosystem": "e1",
        "terms": {
            "validFrom": "2026-11-23T10:00:00Z", "validUntil": "2026-12-23T10:00:00Z",
            "maxAccess": 2,
            "policies": [{
                "description": "CAN use data",
                "permission": [{"action": "use", "target": "t", "constraint": []}],
                "prohibition": [{"action": "http://www.w3.org/ns/odrl/2/distribute",
                                 "target": "t", "constraint": []}],
            }],
        },
        "history": [
            {"status": "Requested", "at": "t", "actor": "consumer", "simulated": False},
            {"status": "Authorized", "at": "t", "actor": "provider", "simulated": True},
            {"status": "SignatureReady", "at": "t", "actor": "catalogue", "simulated": False},
        ],
        "signatures": {"consumer": "", "provider": ""}, "contract": None, "exchange": None,
    }
    record.update(overrides)
    return record


def catalogue_read_handlers(negotiation: dict[str, Any]) -> dict[str, Handler]:
    """Read tools over one negotiation; it is serialised per call, so a test may mutate it."""
    def named(key: str) -> Handler:
        def handler(a: dict[str, Any]) -> Any:
            if a["id"] not in NAMES:
                return ToolError(f"{a['id']} not found")
            return json.dumps({"_id": a["id"], key: NAMES[a["id"]]})
        return handler

    def get_negotiation(a: dict[str, Any]) -> Any:
        if a["negotiationId"] != negotiation["_id"]:
            return ToolError("negotiation not found")
        return json.dumps(negotiation)

    return {"get_negotiation": get_negotiation, "get_participant": named("legalName"),
            "get_service_offering": named("name")}
