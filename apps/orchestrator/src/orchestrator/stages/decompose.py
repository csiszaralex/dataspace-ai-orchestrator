"""Stage 1: free-text request -> ChainSchema (one structured call, no tools)."""

from __future__ import annotations

from ..logging_config import get_logger, truncate
from ..models import ChainSchema, StageRecord
from . import LlmLike, StageError

log = get_logger("orchestrator.stages.decompose")

DECOMPOSE_SYSTEM = """You are the Decompose stage of a data-space mediation agent for the \
Prometheus-X / VisionsTrust ecosystem. Turn the user's request into a chain schema.

Layers (in chain order):
- data_source: a catalog data offering the user needs (grades, learning records, \
course descriptions / curricula, ...).
- processing: an infrastructure service applied to the data (anonymization, aggregation, \
pseudonymization, format conversion). Add one whenever the policy requires anonymized or \
pseudonymized data, or the user mentions processing.
- consumer: the service/participant that finally uses the data (model training, analytics). \
Add one when the user names a purpose or a consuming party.

Global policy: fill region (e.g. "EU", "FR"), commercial_use (true only if the user states a \
commercial purpose; false if explicitly non-commercial; null if unknown), pii_handling \
(raw / pseudonymized / anonymized / null), and list any other constraints as short phrases.

Rules: at least one layer; keep descriptions concrete and searchable (2-3 English keywords in \
required_capabilities); write description text in the language of the user's request."""


async def run_decompose(
    user_message: str, llm: LlmLike, record: StageRecord
) -> ChainSchema:
    record.input_summary = truncate(user_message, 200)
    schema = await llm.parse(
        "decompose",
        system=DECOMPOSE_SYSTEM,
        messages=[{"role": "user", "content": f"Request:\n{user_message}"}],
        output_format=ChainSchema,
        calls=record.llm_calls,
    )
    if not schema.layers:
        raise StageError("decompose produced no layers")
    log.info(
        "decompose: %d layers, policy=%s",
        len(schema.layers),
        schema.policy.model_dump(),
    )
    return schema
