import pytest

from orchestrator.models import ChainSchema, GlobalPolicy, LayerRequirement, StageRecord
from orchestrator.stages import StageError
from orchestrator.stages.decompose import DECOMPOSE_SYSTEM, run_decompose
from tests.fakes import FakeLlm


def _record() -> StageRecord:
    return StageRecord(name="decompose", started_at="2026-09-30T10:00:00Z")


async def test_decompose_returns_schema_and_records_call() -> None:
    llm = FakeLlm()
    expected = ChainSchema(
        layers=[LayerRequirement(role="data_source", description="grades")],
        policy=GlobalPolicy(region="EU"),
    )
    llm.parse_queue.append(expected)
    record = _record()
    out = await run_decompose("EU-s tanulási adatot keresek", llm, record)
    assert out == expected
    call = llm.parse_calls[0]
    assert call["stage"] == "decompose" and call["output_format"] is ChainSchema
    assert call["system"] == DECOMPOSE_SYSTEM
    assert call["messages"][-1]["content"].endswith("EU-s tanulási adatot keresek")
    assert len(record.llm_calls) == 1 and record.input_summary.startswith("EU-s")


async def test_decompose_rejects_empty_layers() -> None:
    llm = FakeLlm()
    llm.parse_queue.append(ChainSchema(layers=[]))
    with pytest.raises(StageError, match="no layers"):
        await run_decompose("x", llm, _record())
