import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, getJob, startJob } from "../lib/api";

describe("api client", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("posts a job and returns the accepted id", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ job_id: "abc", status: "running" }), { status: 202 }));
    vi.stubGlobal("fetch", fetchMock);
    expect(await startJob("hello", true)).toEqual({ job_id: "abc", status: "running" });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/jobs");
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({ message: "hello", execute: true, mode: "4stage" });
  });

  it("throws ApiError with the orchestrator's detail on non-2xx", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "unknown job" }), { status: 404 })));
    await expect(getJob("nope")).rejects.toMatchObject({ status: 404, message: "unknown job" });
    await expect(getJob("nope")).rejects.toBeInstanceOf(ApiError);
  });

  it("joins FastAPI 422 validation messages", async () => {
    const detail = [{ loc: ["body", "message"], msg: "Field required" }, { loc: ["body", "mode"], msg: "Input should be '4stage'" }];
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail }), { status: 422 })));
    await expect(startJob("", false)).rejects.toMatchObject({ status: 422, message: "Field required; Input should be '4stage'" });
  });
});
