import type { HealthInfo, JobAccepted, JobView, PipelineMode } from "@thesis/shared-types";

export class ApiError extends Error {
  constructor(public status: number, public body: unknown) {
    super(describe(status, body));
  }
}

function describe(status: number, body: unknown): string {
  const detail = typeof body === "object" && body !== null && "detail" in body
    ? (body as { detail: unknown }).detail : undefined;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => (d && typeof d === "object" && typeof (d as { msg?: unknown }).msg === "string"
      ? (d as { msg: string }).msg : JSON.stringify(d))).join("; ");
  }
  if (detail !== undefined && detail !== null) return JSON.stringify(detail);
  return `HTTP ${status}`;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { ...init, headers: { "content-type": "application/json", ...(init?.headers ?? {}) } });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, body);
  return body as T;
}

export const getHealth = () => call<HealthInfo>("/api/health");
export const startJob = (message: string, execute: boolean, mode: PipelineMode = "4stage") =>
  call<JobAccepted>("/api/jobs", { method: "POST", body: JSON.stringify({ message, execute, mode }) });
export const getJob = (id: string) => call<JobView>(`/api/jobs/${encodeURIComponent(id)}`);

/** 502 carries a JobView with the failed execute stage: return it instead of throwing. */
export async function executeJob(id: string, approvedSteps: number[]): Promise<JobView> {
  const res = await fetch(`/api/jobs/${encodeURIComponent(id)}/execute`, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ approved_steps: approvedSteps }),
  });
  const body = await res.json().catch(() => ({}));
  if (res.ok || (res.status === 502 && typeof body === "object" && body !== null && "job_id" in body)) return body as JobView;
  throw new ApiError(res.status, body);
}
