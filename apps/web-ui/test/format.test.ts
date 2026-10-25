import { describe, expect, it } from "vitest";
import type { JobView, StageRecord } from "@thesis/shared-types";
import { isExecuted, lastExecuteError } from "../lib/format";

const stage = (over: Partial<StageRecord>): StageRecord => ({
  name: "execute", status: "ok", started_at: "t", duration_ms: 1, input_summary: "", output: null,
  llm_calls: [], tool_calls: [], error: null, ...over,
});
const job = (stages: StageRecord[], executed = false): JobView => ({
  job_id: "j", status: "done", created_at: "t", finished_at: "t", message: "m", execute: false, mode: "4stage",
  trace: { stages },
  response: { proposal: null, trace: { stages }, mode: "4stage", executed, reply: "", execution: [] },
});

describe("isExecuted / lastExecuteError", () => {
  it("counts response.executed", () => {
    expect(isExecuted(job([], true))).toBe(true);
    expect(lastExecuteError(job([], true))).toBeNull();
  });

  it("keeps a failed execute stage retryable and surfaces its error", () => {
    const j = job([stage({ status: "error", error: "stub down", output: null,
      tool_calls: [{ tool: "validate_offering" } as unknown as StageRecord["tool_calls"][number]] })]);
    expect(isExecuted(j)).toBe(false);
    expect(lastExecuteError(j)).toBe("stub down");
  });

  it("counts an ok execute stage with results even when nothing was done", () => {
    const results = [{ step: 0, status: "denied" }, { step: 1, status: "skipped" }];
    const j = job([stage({ output: { results } })], false);
    expect(isExecuted(j)).toBe(true);
    expect(lastExecuteError(j)).toBeNull();
  });
});
