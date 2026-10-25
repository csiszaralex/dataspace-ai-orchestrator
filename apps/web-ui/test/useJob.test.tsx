import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { JobView } from "@thesis/shared-types";
import { useJob } from "../lib/useJob";

const view = (id: string, status: JobView["status"]): JobView => ({
  job_id: id, status, created_at: "t", finished_at: status === "running" ? null : "t", message: "m",
  execute: false, mode: "4stage", trace: { stages: [] }, response: null,
});
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

describe("useJob", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  it("survives transient poll failures and ends done without an error", async () => {
    let gets = 0;
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url === "/api/jobs") return json({ job_id: "j1", status: "running" }, 202);
      gets += 1;
      if (gets <= 2) throw new TypeError("network down");
      return json(view("j1", "done"));
    }));
    const { result } = renderHook(() => useJob());
    await act(async () => { await result.current.start("hi", false); });
    expect(result.current.busy).toBe(true);
    expect(result.current.error).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(result.current.job?.status).toBe("done");
    expect(result.current.error).toBeNull();
    expect(result.current.busy).toBe(false);
  });

  it("ignores the late response of a superseded start()", async () => {
    let releaseFirst: (r: Response) => void = () => {};
    const first = new Promise<Response>((res) => { releaseFirst = res; });
    let posts = 0;
    const fetchMock = vi.fn((url: string) => {
      if (url === "/api/jobs") {
        posts += 1;
        return posts === 1 ? first : Promise.resolve(json({ job_id: "j2", status: "running" }, 202));
      }
      return Promise.resolve(json(view(url.endsWith("j1") ? "j1" : "j2", "running")));
    });
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useJob());
    await act(async () => { void result.current.start("one", false); });
    await act(async () => { await result.current.start("two", false); });
    await act(async () => { releaseFirst(json({ job_id: "j1", status: "running" }, 202)); });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(result.current.job?.job_id).toBe("j2");
    expect(fetchMock.mock.calls.some(([u]) => u === "/api/jobs/j1")).toBe(false);
  });
});
