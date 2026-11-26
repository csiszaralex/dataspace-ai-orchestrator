import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, declineJob, getJob, refreshExchange, requestExchange, signJob, startJob } from "../lib/api";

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

describe("contract and exchange actions", () => {
  afterEach(() => vi.unstubAllGlobals());
  const jobBody = { job_id: "j1", status: "done" };
  const respond = (body: unknown, status: number) =>
    vi.stubGlobal("fetch", vi.fn().mockImplementation(async () => new Response(JSON.stringify(body), { status })));

  it("posts the sign and exchange requests to the job's routes without a body", async () => {
    const fetchMock = vi.fn().mockImplementation(async () => new Response(JSON.stringify(jobBody), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    expect(await signJob("j 1")).toEqual(jobBody);
    expect(await requestExchange("j1")).toEqual(jobBody);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/jobs/j%201/sign");
    expect((fetchMock.mock.calls[0][1] as RequestInit).method).toBe("POST");
    expect((fetchMock.mock.calls[0][1] as RequestInit).body).toBeUndefined();
    expect(fetchMock.mock.calls[1][0]).toBe("/api/jobs/j1/exchange");
    expect((fetchMock.mock.calls[1][1] as RequestInit).method).toBe("POST");
  });

  it("posts the decline to the job's route without a body", async () => {
    const fetchMock = vi.fn().mockImplementation(async () => new Response(JSON.stringify(jobBody), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    expect(await declineJob("j 1")).toEqual(jobBody);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/jobs/j%201/decline");
    expect((fetchMock.mock.calls[0][1] as RequestInit).method).toBe("POST");
    expect((fetchMock.mock.calls[0][1] as RequestInit).body).toBeUndefined();
  });

  it("reads one exchange with GET", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(jobBody), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    expect(await refreshExchange("j1", "de/1")).toEqual(jobBody);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/jobs/j1/exchange/de%2F1");
    expect((fetchMock.mock.calls[0][1] as RequestInit | undefined)?.method ?? "GET").toBe("GET");
  });

  it("returns the JobView of a 502 instead of throwing", async () => {
    respond(jobBody, 502);
    expect(await signJob("j1")).toEqual(jobBody);
    expect(await declineJob("j1")).toEqual(jobBody);
    expect(await requestExchange("j1")).toEqual(jobBody);
    expect(await refreshExchange("j1", "d")).toEqual(jobBody);
  });

  it("throws ApiError for other failures, also a 502 without a JobView", async () => {
    respond({ detail: "contract is Requested" }, 409);
    await expect(signJob("j1")).rejects.toMatchObject({ status: 409, message: "contract is Requested" });
    respond({ detail: "mandate unavailable: x" }, 503);
    await expect(signJob("j1")).rejects.toMatchObject({ status: 503 });
    respond({ detail: "orchestrator unreachable" }, 502);
    await expect(requestExchange("j1")).rejects.toBeInstanceOf(ApiError);
  });
});
