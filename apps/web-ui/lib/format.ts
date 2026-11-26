import type { JobView, StageRecord } from "@thesis/shared-types";

export type Tone = "ok" | "warn" | "bad" | "muted" | "info";

export const STAGE_LABELS: Record<string, string> = {
  decompose: "1. Lebontás", search: "2. Keresés", policy: "3. Szabályok és validálás",
  compose: "4. Lánc-javaslat", execute: "5. Végrehajtás", "single-shot": "Egylövetű ágens",
  sign: "Aláírás (ember)", decline: "Aláírás megtagadva (ember)", exchange: "Adatcsere (PDC)", exchange_refresh: "Adatcsere frissítése",
};

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  return n < 1024 * 1024 ? `${(n / 1024).toFixed(1)} KB` : `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

export function ms(n: number): string {
  return n >= 1000 ? `${(n / 1000).toFixed(1)} s` : `${n} ms`;
}

export function stageTone(status: string): Tone {
  return status === "ok" ? "ok" : status === "error" ? "bad" : "info";
}

export function validationTone(status: string): Tone {
  if (status === "VALID") return "ok";
  if (status === "VALID_WITH_WARNING") return "warn";
  if (status.startsWith("INVALID_")) return "bad";
  return "muted";   // UNAVAILABLE, NO_SAMPLE, NO_RESOURCES
}

function executeStage(job: JobView): StageRecord | undefined {
  return [...job.trace.stages].reverse().find((s) => s.name === "execute");
}

/** True once a write run has finished: only a successful execute stage with results counts, a failed one stays retryable. */
export function isExecuted(job: JobView): boolean {
  if (job.response?.executed) return true;
  const stage = executeStage(job);
  const results = (stage?.output as { results?: unknown[] } | null | undefined)?.results;
  return stage?.status === "ok" && Array.isArray(results) && results.length > 0;
}

/** Error text of the last execute stage when it failed, else null. */
export function lastExecuteError(job: JobView): string | null {
  const stage = executeStage(job);
  return stage?.status === "error" ? (stage.error ?? "ismeretlen hiba") : null;
}

const CONTRACT_STAGES = new Set(["sign", "decline", "exchange", "exchange_refresh"]);

/** Error text of the newest stage when it is a failed sign, decline or exchange step, else null. */
export function lastContractError(job: JobView): string | null {
  const stage = job.trace.stages.at(-1);
  if (!stage || !CONTRACT_STAGES.has(stage.name) || stage.status !== "error") return null;
  return stage.error ?? "ismeretlen hiba";
}
