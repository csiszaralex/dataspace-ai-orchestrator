import { describe, expect, it } from "vitest";
import type { JobView, StageRecord } from "@thesis/shared-types";
import { STAGE_LABELS, formatBytes, isExecuted, lastContractError, lastExecuteError } from "../lib/format";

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

describe("formatBytes", () => {
  it("scales to B, KB and MB", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(48213)).toBe("47.1 KB");
    expect(formatBytes(5 * 1024 * 1024)).toBe("5.0 MB");
  });
});

describe("STAGE_LABELS", () => {
  it("labels the human and exchange stages", () => {
    expect(STAGE_LABELS.sign).toBe("Aláírás (ember)");
    expect(STAGE_LABELS.decline).toBe("Aláírás megtagadva (ember)");
    expect(STAGE_LABELS.exchange).toBe("Adatcsere (PDC)");
    expect(STAGE_LABELS.exchange_refresh).toBe("Adatcsere frissítése");
  });
});

describe("lastContractError", () => {
  it("surfaces a failed sign or exchange step only while it is the newest stage", () => {
    const failedSign = stage({ name: "sign", status: "error", error: "StageError: signing failed: 503" });
    expect(lastContractError(job([stage({}), failedSign]))).toBe("StageError: signing failed: 503");
    expect(lastContractError(job([failedSign, stage({ name: "sign" })]))).toBeNull();
    const failedDecline = stage({ name: "decline", status: "error", error: "StageError: declining failed: 409" });
    expect(lastContractError(job([stage({}), failedDecline]))).toBe("StageError: declining failed: 409");
    expect(lastContractError(job([stage({ name: "exchange", status: "error", error: null })]))).toBe("ismeretlen hiba");
  });

  it("ignores other stages and an empty trace", () => {
    expect(lastContractError(job([]))).toBeNull();
    expect(lastContractError(job([stage({ status: "error", error: "stub down" })]))).toBeNull();
  });
});
