import json
from datetime import date
from pathlib import Path

import pytest

from orchestrator.mandate import check_write, load_mandate, requires_approval

APP = Path(__file__).parent.parent
FIXTURE = APP.parent / "validator" / "tests" / "fixtures" / "ds4s" / "agent_mandate_valid.json"


def test_mandate_file_is_the_validator_fixture() -> None:
    load_mandate.cache_clear()
    mandate = load_mandate(str(APP / "mandate.json"))
    assert mandate == json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert (
        mandate["mandateId"].startswith("thesis-orchestrator")
        and requires_approval(mandate) is True
    )


@pytest.fixture
def mandate() -> dict:  # type: ignore[type-arg]
    load_mandate.cache_clear()
    return dict(load_mandate(str(APP / "mandate.json")))


def test_allowed_action_within_window(mandate: dict) -> None:  # type: ignore[type-arg]
    d = check_write(mandate, "register_offering", 0, today=date(2026, 11, 1))
    assert d.allowed and "thesis-orchestrator-mandate-2026-11 v1.1" in d.reason


def test_denied_outside_validity_or_inactive(mandate: dict) -> None:  # type: ignore[type-arg]
    assert not check_write(mandate, "register_offering", 0, today=date(2026, 10, 1)).allowed
    assert (
        "not valid on 2027-03-01"
        in check_write(mandate, "register_offering", 0, today=date(2027, 3, 1)).reason
    )
    mandate["status"] = "revoked"
    assert (
        "status is revoked"
        in check_write(mandate, "register_offering", 0, today=date(2026, 11, 1)).reason
    )


def test_denied_prohibited_or_unlisted_action(mandate: dict) -> None:  # type: ignore[type-arg]
    assert (
        "prohibited" in check_write(mandate, "delete_offering", 0, today=date(2026, 11, 1)).reason
    )
    mandate["allowedActions"] = ["patch_quality_score"]
    assert (
        "not in allowedActions"
        in check_write(mandate, "register_offering", 0, today=date(2026, 11, 1)).reason
    )


def test_prohibition_wins_when_an_action_is_on_both_lists(
    mandate: dict,  # type: ignore[type-arg]
) -> None:
    assert check_write(mandate, "register_offering", 0, today=date(2026, 11, 1)).allowed
    mandate["prohibitedActions"] = [*mandate["prohibitedActions"], "register_offering"]
    d = check_write(mandate, "register_offering", 0, today=date(2026, 11, 1))
    assert not d.allowed and "prohibited" in d.reason


def test_denied_when_max_writes_reached(mandate: dict) -> None:  # type: ignore[type-arg]
    assert check_write(mandate, "start_negotiation", 5, today=date(2026, 11, 1)).allowed
    d = check_write(mandate, "start_negotiation", 6, today=date(2026, 11, 1))
    assert not d.allowed and "maxWritesPerRun=6" in d.reason


def test_the_agent_may_request_an_exchange_but_never_sign(
    mandate: dict,  # type: ignore[type-arg]
) -> None:
    assert check_write(mandate, "request_data_exchange", 0, today=date(2026, 11, 23)).allowed
    for tool in ("sign_contract", "transfer_data"):
        assert not check_write(mandate, tool, 0, today=date(2026, 11, 23)).allowed
    assert mandate["maxWritesPerRun"] == 6


def test_missing_file_raises_clear_error(tmp_path: Path) -> None:
    load_mandate.cache_clear()
    with pytest.raises(FileNotFoundError, match="mandate"):
        load_mandate(str(tmp_path / "nope.json"))
