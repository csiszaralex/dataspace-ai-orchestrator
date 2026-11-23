import { afterEach, describe, expect, it, vi } from "vitest";
import {
  POLICY_DENIED_MESSAGE, getExchange, getInboxSummary, pdcConfigured, verdictOf,
  type InboxSummary, type PdcExchange,
} from "../src/pdc-client.js";
import { jsonResponse } from "./helpers.js";

const ex = (status: string, error?: { message?: string }): PdcExchange => ({ _id: "x1", status, ...(error ? { error } : {}) });
const inbox = (recordCount: number | null): InboxSummary => ({
  dataExchangeId: "x1", receivedAt: "2026-11-23T10:00:00Z", contractUrl: "http://c/1",
  recordCount, byteSize: 10, sample: [],
});

describe("verdictOf", () => {
  it.each(["PENDING", "EXPORT_SUCCESS"])("%s is pending, whatever the inbox says", (status) => {
    expect(verdictOf(ex(status), null).verdict).toBe("pending");
    expect(verdictOf(ex(status), inbox(3)).verdict).toBe("pending");
  });

  it("an unknown exchange (null) is pending", () => {
    expect(verdictOf(null, null).verdict).toBe("pending");
  });

  it("the policy refusal message is denied, even with an inbox entry", () => {
    const refused = ex("IMPORT_SUCCESS", { message: POLICY_DENIED_MESSAGE });
    expect(verdictOf(refused, inbox(null)).verdict).toBe("denied");
    expect(verdictOf(refused, inbox(5)).verdict).toBe("denied");
  });

  it("any other error message is failed and becomes the reason", () => {
    const v = verdictOf(ex("PROVIDER_EXPORT_ERROR", { message: "boom" }), inbox(2));
    expect(v).toEqual({ verdict: "failed", reason: "boom" });
  });

  it("a terminal exchange without error and with records is delivered", () => {
    expect(verdictOf(ex("IMPORT_SUCCESS"), inbox(1)).verdict).toBe("delivered");
    expect(verdictOf(ex("IMPORT_SUCCESS"), inbox(12)).verdict).toBe("delivered");
  });

  it("a terminal exchange without error but without usable inbox data is failed", () => {
    expect(verdictOf(ex("IMPORT_SUCCESS"), null).verdict).toBe("failed");
    expect(verdictOf(ex("IMPORT_SUCCESS"), inbox(null)).verdict).toBe("failed");
    expect(verdictOf(ex("IMPORT_SUCCESS"), inbox(0)).verdict).toBe("failed");
  });
});

describe("pdcConfigured", () => {
  afterEach(() => vi.unstubAllEnvs());
  function configure(overrides: Record<string, string> = {}) {
    const env = {
      CONSUMER_PDC_URL: "http://consumer-pdc:3000", CONSUMER_PDC_SERVICE_KEY: "sk",
      CONSUMER_PDC_SECRET_KEY: "xk", CONSUMER_INBOX_URL: "http://consumer-inbox:8300", ...overrides,
    };
    for (const [k, v] of Object.entries(env)) vi.stubEnv(k, v);
  }

  it("is true for an allowed host with both keys and the inbox URL", () => {
    configure();
    expect(pdcConfigured()).toBe(true);
    configure({ CONSUMER_PDC_URL: "http://localhost:3000" });
    expect(pdcConfigured()).toBe(true);
  });

  it("is false for a host outside the allowed set", () => {
    configure({ CONSUMER_PDC_URL: "https://pdc.example.org" });
    expect(pdcConfigured()).toBe(false);
  });

  it.each(["CONSUMER_PDC_SERVICE_KEY", "CONSUMER_PDC_SECRET_KEY", "CONSUMER_INBOX_URL", "CONSUMER_PDC_URL"])(
    "is false when %s is missing", (name) => {
      configure({ [name]: "" });
      expect(pdcConfigured()).toBe(false);
    });
});

describe("getInboxSummary", () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

  it("answers null for 404 and requests only /inbox/{id}", async () => {
    vi.stubEnv("CONSUMER_INBOX_URL", "http://consumer-inbox:8300/");
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ detail: "no" }, 404));
    vi.stubGlobal("fetch", fetchMock);
    expect(await getInboxSummary("x 1")).toBeNull();
    expect(String(fetchMock.mock.calls[0][0])).toBe("http://consumer-inbox:8300/inbox/x%201");
  });
});

describe("getExchange", () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

  it("answers null for 404 and refuses a response without a status", async () => {
    vi.stubEnv("CONSUMER_PDC_URL", "http://consumer-pdc:3000");
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ code: 404, content: { error: "Data exchange not found" } }, 404))
      .mockResolvedValueOnce(jsonResponse({ code: 200, content: {} }))
      .mockResolvedValueOnce(jsonResponse({ code: 200, content: { _id: "x1", status: "PENDING" } }));
    vi.stubGlobal("fetch", fetchMock);
    expect(await getExchange("x1")).toBeNull();
    await expect(getExchange("x1")).rejects.toMatchObject({ name: "PdcError", kind: "rejected" });
    expect(await getExchange("x1")).toEqual({ _id: "x1", status: "PENDING" });
    expect(String(fetchMock.mock.calls[0][0])).toBe("http://consumer-pdc:3000/dataexchanges/x1");
  });
});
