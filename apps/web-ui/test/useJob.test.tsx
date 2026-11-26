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

describe("useJob.execute", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  const setup = async (executeResponse: Response) => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url === "/api/jobs") return json({ job_id: "j1", status: "running" }, 202);
      if (url === "/api/jobs/j1/execute") return executeResponse;
      return json(view("j1", "done"));
    }));
    const hook = renderHook(() => useJob());
    await act(async () => { await hook.result.current.start("hi", false); });
    return hook;
  };

  it("replaces the job with the JobView of a 502 and sets no error", async () => {
    const failed: JobView = {
      ...view("j1", "done"),
      trace: { stages: [{ name: "execute", status: "error" }] } as unknown as JobView["trace"],
    };
    const { result } = await setup(json(failed, 502));
    await act(async () => { await result.current.execute([0]); });
    expect(result.current.job?.trace.stages[0].status).toBe("error");
    expect(result.current.error).toBeNull();
    expect(result.current.busy).toBe(false);
  });

  it("surfaces the detail of a 409 as the error", async () => {
    const { result } = await setup(json({ detail: "already executed" }, 409));
    await act(async () => { await result.current.execute([0]); });
    expect(result.current.error).toBe("already executed");
    expect(result.current.busy).toBe(false);
  });
});

describe("useJob contract actions", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  const setup = async (routes: Record<string, Response>) => {
    const fetchMock = vi.fn(async (url: string) => {
      if (url === "/api/jobs") return json({ job_id: "j1", status: "running" }, 202);
      return routes[url] ?? json(view("j1", "done"));
    });
    vi.stubGlobal("fetch", fetchMock);
    const hook = renderHook(() => useJob());
    await act(async () => { await hook.result.current.start("hi", true); });
    return { ...hook, fetchMock };
  };

  it("replaces the job with the JobView of sign, decline, exchange and refreshExchange", async () => {
    const signed = { ...view("j1", "done"), message: "signed" };
    const declined = { ...view("j1", "done"), message: "declined" };
    const exchanged = { ...view("j1", "done"), message: "exchanged" };
    const refreshed = { ...view("j1", "done"), message: "refreshed" };
    const { result, fetchMock } = await setup({
      "/api/jobs/j1/sign": json(signed), "/api/jobs/j1/decline": json(declined),
      "/api/jobs/j1/exchange": json(exchanged), "/api/jobs/j1/exchange/de1": json(refreshed),
    });
    await act(async () => { await result.current.sign(); });
    expect(result.current.job?.message).toBe("signed");
    await act(async () => { await result.current.decline(); });
    expect(result.current.job?.message).toBe("declined");
    await act(async () => { await result.current.exchange(); });
    expect(result.current.job?.message).toBe("exchanged");
    await act(async () => { await result.current.refreshExchange("de1"); });
    expect(result.current.job?.message).toBe("refreshed");
    expect(result.current.actionError).toBeNull();
    expect(result.current.busy).toBe(false);
    expect(fetchMock.mock.calls.map((c) => c[0])).toContain("/api/jobs/j1/exchange/de1");
  });

  it("keeps the job and shows a 502 JobView without an action error", async () => {
    const failed = { ...view("j1", "done"), message: "failed stage" };
    const { result } = await setup({ "/api/jobs/j1/sign": json(failed, 502) });
    await act(async () => { await result.current.sign(); });
    expect(result.current.job?.message).toBe("failed stage");
    expect(result.current.actionError).toBeNull();
  });

  it("stores the detail of a 409 as the action error and clears it on the next action", async () => {
    const { result } = await setup({ "/api/jobs/j1/sign": json({ detail: "contract is Signed" }, 409) });
    await act(async () => { await result.current.sign(); });
    expect(result.current.actionError).toBe("contract is Signed");
    expect(result.current.error).toBeNull();
    expect(result.current.busy).toBe(false);
    await act(async () => { await result.current.exchange(); });
    expect(result.current.actionError).toBeNull();
  });
});
