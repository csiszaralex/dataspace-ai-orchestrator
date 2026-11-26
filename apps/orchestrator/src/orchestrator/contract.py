"""The contract view: the catalogue's negotiation record turned into what the human reads
before signing (parties, offerings, validity, permitted and prohibited actions, and whether
the provider's decision was simulated). Reads only, through the mcp-server's read tools."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

from .models import ContractView, StageRecord
from .stages import McpLike, StageError, call_recorded


def is_principal_party(contract: ContractView, mandate: dict[str, Any]) -> bool:
    """Sign and exchange act only for the mandate's principal as the consuming party."""
    return contract.consumer_id == mandate.get("principal")


async def _read_object(tool: str, arguments: dict[str, Any], mcp: McpLike,
                       record: StageRecord) -> dict[str, Any] | None:
    text, is_error = await call_recorded(tool, arguments, mcp, record)
    if is_error:
        return None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


async def _name(tool: str, id: str, keys: tuple[str, ...], mcp: McpLike,
                record: StageRecord) -> str:
    """The display name of a participant or offering; its id when it cannot be read."""
    doc = await _read_object(tool, {"id": id}, mcp, record) if id else None
    for key in keys:
        value = (doc or {}).get(key)
        if isinstance(value, str) and value:
            return value
    return id


def _action_name(action: Any) -> str:
    """An ODRL action name; a URL action is shortened to its last path segment."""
    text = str(action)
    if urlparse(text).scheme in ("http", "https"):
        return text.rstrip("/").rsplit("/", 1)[-1]
    return text


def _actions(policies: list[Any], rule: str) -> list[str]:
    names: list[str] = []
    for policy in policies:
        for item in (policy.get(rule) or []) if isinstance(policy, dict) else []:
            name = _action_name(item.get("action")) if isinstance(item, dict) else ""
            if name and name not in names:
                names.append(name)
    return names


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def optional_str(value: Any) -> str | None:
    """A non-empty string, else None."""
    return value if isinstance(value, str) and value else None


def _positive_int(value: Any) -> int | None:
    """A positive integer (not a bool), else None."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


async def load_contract(negotiation_id: str, mcp: McpLike, record: StageRecord) -> ContractView:
    neg = await _read_object("get_negotiation", {"negotiationId": negotiation_id}, mcp, record)
    if neg is None:
        raise StageError(f"negotiation {negotiation_id} could not be read")
    provider, consumer = str(neg.get("provider") or ""), str(neg.get("consumer") or "")
    terms = _dict(neg.get("terms"))
    policies = terms.get("policies")
    policies = policies if isinstance(policies, list) else []
    history = neg.get("history")
    entries = [_dict(h) for h in history] if isinstance(history, list) else []
    provider_entry = next((h for h in entries if h.get("actor") == "provider"), {})
    signatures = _dict(neg.get("signatures"))
    return ContractView(
        negotiation_id=negotiation_id,
        status=str(neg.get("negotiationStatus") or ""),
        exchangeable=bool(neg.get("exchangeable")),
        not_exchangeable_reason=str(neg.get("notExchangeableReason") or ""),
        provider_id=provider,
        provider_name=await _name("get_participant", provider, ("legalName", "name"), mcp,
                                  record),
        consumer_id=consumer,
        consumer_name=await _name("get_participant", consumer, ("legalName", "name"), mcp,
                                  record),
        provider_offering_name=await _name(
            "get_service_offering", str(neg.get("providerServiceOffering") or ""), ("name",),
            mcp, record),
        consumer_offering_name=await _name(
            "get_service_offering", str(neg.get("consumerServiceOffering") or ""), ("name",),
            mcp, record),
        valid_from=optional_str(terms.get("validFrom")),
        valid_until=optional_str(terms.get("validUntil")),
        max_access=_positive_int(terms.get("maxAccess")),
        permitted=_actions(policies, "permission"),
        prohibited=_actions(policies, "prohibition"),
        provider_decision_simulated=bool(provider_entry.get("simulated")),
        signed_by=optional_str(signatures.get("consumer")),
        contract_url=optional_str(neg.get("contract")),
    )
