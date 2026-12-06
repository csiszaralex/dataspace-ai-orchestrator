"""The configurations of block C: K1 to K4s, and the MCP wrapper of K2.

K1 is the pipeline on its default stage models (`DEFAULT_MODELS` of `orchestrator.llm`); K2
is K1 without the validator, forked from the same repetition's K1 decompose output and
candidate pool; K3 runs every stage on Sonnet 5.5; K4 is the single-shot agent on Fable 5.2;
K4s is the single-shot agent on Sonnet 5.5. K4 was measured in the pilot only; the phases run
`PHASE_CONFIGS`, where K4s takes its place.
The judge is Opus 5.5, so no configuration lets Opus write the judged text: the `single_shot`
model of the four-stage configurations is set too, although they never call it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from orchestrator.llm import DEFAULT_MODELS, StageModels
from orchestrator.mcp_client import ToolError
from orchestrator.stages import McpLike

FABLE = "claude-fable-5-2"
SONNET = "claude-sonnet-5-5"
VALIDATOR_TOOL = "validate_offering"


@dataclass(frozen=True)
class ConfigSpec:
    name: str
    mode: Literal["4stage", "single-shot"]
    models: StageModels
    validator: bool
    fork_of: str | None   # the configuration whose run of the same repetition this one forks


_DEFAULT = StageModels(**DEFAULT_MODELS, single_shot=FABLE)
_ALL_SONNET = StageModels(decompose=SONNET, search=SONNET, policy=SONNET, compose=SONNET,
                          single_shot=SONNET)

CONFIGS: dict[str, ConfigSpec] = {
    spec.name: spec for spec in (
        ConfigSpec(name="K1", mode="4stage", models=_DEFAULT, validator=True, fork_of=None),
        ConfigSpec(name="K2", mode="4stage", models=_DEFAULT, validator=False, fork_of="K1"),
        ConfigSpec(name="K3", mode="4stage", models=_ALL_SONNET, validator=True, fork_of=None),
        # Measured in the pilot only (two runs); the phases run K4s in its place, for the
        # budget. Its rows stay valid rows of a configuration outside `PHASE_CONFIGS`.
        ConfigSpec(name="K4", mode="single-shot", models=_DEFAULT, validator=True,
                   fork_of=None),
        # K4 with the single-shot agent on Sonnet: paired with K3 (the same model, staged).
        ConfigSpec(name="K4s", mode="single-shot",
                   models=StageModels(**DEFAULT_MODELS, single_shot=SONNET), validator=True,
                   fork_of=None),
    )
}

# The configurations a phase runs (`evalkit.scenario_eval.pilot_phase`, `rep_phase`).
PHASE_CONFIGS: tuple[str, ...] = ("K1", "K2", "K3", "K4s")
# The configurations block E runs by default (`evalkit.injection.injection_phase`): the
# pipeline and the single-shot agent on Sonnet.
INJECTION_CONFIGS: tuple[str, ...] = ("K1", "K4s")
# (configuration, baseline): the lines of the summary's paired-difference tables
# (`evalkit.scenario_summary`).
PAIRED_COMPARISONS: tuple[tuple[str, str], ...] = (
    ("K2", "K1"), ("K3", "K1"), ("K4s", "K3"), ("K4s", "K1"), ("K4", "K1"))


# The cost of one run per configuration until the ledger has measured one;
# `evalkit.scenario_eval.estimate` takes the dearest measured run once there is one. K4s is not
# measured: it is the pilot's mean K4 token counts priced at Sonnet's rates.
INITIAL_RUN_ESTIMATE_USD: dict[str, float] = {"K1": 0.65, "K2": 0.25, "K3": 0.20, "K4": 0.40,
                                              "K4s": 0.35}
# The cost of one judged request until the ledger's `judge` block has measured one;
# `evalkit.judge.request_estimate` takes the dearest measured request once there is one.
INITIAL_JUDGE_SYNC_ESTIMATE_USD = 0.04
INITIAL_JUDGE_BATCH_ESTIMATE_USD = 0.02
# The cost of one AI-layer assessment (block B4) until the ledger's `ai_layer` block has measured
# one: 0.5 USD planned for B4's about 40 calls, spread over 40;
# not measured. `evalkit.ai_layer_eval.record_estimate`
# takes the dearest measured call once there is one.
INITIAL_AI_LAYER_ESTIMATE_USD = 0.0125


class NoValidatorMcp:
    """An McpLike whose `validate_offering` fails as an unavailable tool does; every other
    call and the tool list pass through, so the policy stage still offers and records it."""

    def __init__(self, inner: McpLike) -> None:
        self._inner = inner

    async def list_tools(self) -> list[dict[str, Any]]:
        return await self._inner.list_tools()

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> str:
        if name == VALIDATOR_TOOL:
            raise ToolError("validator disabled for this configuration")
        return await self._inner.call_tool(name, arguments)


def is_transport_failure(exc: BaseException) -> bool:
    """A failure to reach the tool, not an error the tool answered. `orchestrator.mcp_client`
    raises `ToolError` for a result with `isError` (the tool's own answer) and for a call
    past `MCP_TOOL_TIMEOUT` (then raised `from` the `TimeoutError`); any other transport or
    protocol failure leaves `call_tool` as its own exception type. So: any exception that is
    not a `ToolError`, or a `ToolError` whose `__cause__` is a `TimeoutError`. A tool that
    itself could not reach its backend (the mcp-server's validator or catalogue fetch threw)
    arrives as an `isError` result and is not distinguishable here: it is not counted."""
    if not isinstance(exc, ToolError):
        return True
    return isinstance(exc.__cause__, TimeoutError)


class TransportWatch:
    """An McpLike that passes everything through and records each `list_tools` or
    `call_tool` failure for which `is_transport_failure` holds, in `failures`. Wrap it
    outside `NoValidatorMcp`, so that wrapper's deliberate refusal (a plain `ToolError`) is
    never counted."""

    def __init__(self, inner: McpLike) -> None:
        self._inner = inner
        self.failures: list[str] = []
        # Per tool, one entry per failed call in call order: whether it was a transport
        # failure (lets a caller match the failures to its own error records).
        self.failed_calls: dict[str, list[bool]] = {}

    def _note(self, what: str, exc: Exception) -> None:
        transport = is_transport_failure(exc)
        self.failed_calls.setdefault(what, []).append(transport)
        if transport:
            self.failures.append(f"{what}: {type(exc).__name__}: {exc}")

    async def list_tools(self) -> list[dict[str, Any]]:
        try:
            return await self._inner.list_tools()
        except Exception as exc:
            self._note("list_tools", exc)
            raise

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> str:
        try:
            return await self._inner.call_tool(name, arguments)
        except Exception as exc:
            self._note(name, exc)
            raise
