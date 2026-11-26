import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  registerExchangeResultTool, registerNegotiationReadTool, registerRequestExchangeTool,
} from "../src/tools/exchange.js";
import { POLICY_DENIED_MESSAGE } from "../src/pdc-client.js";
import { captureTools, jsonResponse } from "./helpers.js";

const CATALOG = "http://catalog-stub:8200/v1";
const PDC = "http://consumer-pdc:3000";
const INBOX = "http://consumer-inbox:8300";
const C = "http://contract-manager:8888/contracts/c1";
const P = "http://catalog-stub:8200/v1/catalog/serviceofferings/consumer1";
const R = "http://catalog-stub:8200/v1/catalog/serviceofferings/provider1";
const SECRETS = ["service-key-value", "secret-key-value", "token-value"];

const SIGNED = { _id: "n1", negotiationStatus: "Signed", exchange: { contract: C, purposeId: P, resourceId: R } };

function tools() {
  return captureTools((s) => {
    registerNegotiationReadTool(s);
    registerRequestExchangeTool(s);
    registerExchangeResultTool(s);
  });
}

/** URL alapú fetch-mock: a kérések sorrendje nem számít, a kapott kéréseket rögzíti. */
function route(handlers: Record<string, (init?: RequestInit) => Response>) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const mock = vi.fn(async (input: URL | string, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, init });
    const handler = handlers[url];
    if (!handler) throw new Error(`unexpected fetch ${url}`);
    return handler(init);
  });
  vi.stubGlobal("fetch", mock);
  return calls;
}

describe("exchange tools", () => {
  beforeEach(() => {
    vi.stubEnv("CATALOG_API_URL", CATALOG);
    vi.stubEnv("CONSUMER_PDC_URL", PDC);
    vi.stubEnv("CONSUMER_PDC_SERVICE_KEY", SECRETS[0]);
    vi.stubEnv("CONSUMER_PDC_SECRET_KEY", SECRETS[1]);
    vi.stubEnv("CONSUMER_INBOX_URL", INBOX);
  });
  afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

  const pdcOk = {
    [`${PDC}/login`]: () => jsonResponse({ code: 200, content: { token: SECRETS[2], refreshToken: "r" } }),
    [`${PDC}/consumer/exchange`]: () => jsonResponse({ code: 200, content: { success: true, dataExchange: { _id: "dx1" } } }),
  };

  it("get_negotiation returns the stub record", async () => {
    route({ [`${CATALOG}/negotiation/n1`]: () => jsonResponse(SIGNED) });
    const out = await tools().get("get_negotiation")!({ negotiationId: "n1" });
    expect(JSON.parse(out.content[0].text)).toEqual(SIGNED);
  });

  it("request_data_exchange uses the three URLs of the negotiation record, unchanged", async () => {
    const calls = route({ [`${CATALOG}/negotiation/n1`]: () => jsonResponse(SIGNED), ...pdcOk });
    const out = await tools().get("request_data_exchange")!({ negotiationId: "n1" });
    expect(out.isError).toBeUndefined();
    expect(JSON.parse(out.content[0].text)).toEqual({ dataExchangeId: "dx1", contract: C });
    expect(calls.map((c) => c.url)).toEqual([`${CATALOG}/negotiation/n1`, `${PDC}/login`, `${PDC}/consumer/exchange`]);
    expect(JSON.parse(calls[1].init!.body as string)).toEqual({ serviceKey: SECRETS[0], secretKey: SECRETS[1] });
    expect(JSON.parse(calls[2].init!.body as string)).toEqual({ contract: C, purposeId: P, resourceId: R });
    expect((calls[2].init!.headers as Record<string, string>).authorization).toBe(`Bearer ${SECRETS[2]}`);
    for (const secret of SECRETS) expect(out.content[0].text).not.toContain(secret);
  });

  it.each(["Requested", "SignatureReady"])("refuses a %s negotiation without calling the PDC", async (negotiationStatus) => {
    const calls = route({ [`${CATALOG}/negotiation/n1`]: () => jsonResponse({ _id: "n1", negotiationStatus, exchange: null }) });
    const out = await tools().get("request_data_exchange")!({ negotiationId: "n1" });
    expect(out.isError).toBe(true);
    expect(JSON.parse(out.content[0].text).error).toBe("negotiation-not-signed");
    expect(calls).toHaveLength(1);
  });

  it("maps a PDC 500 to pdc-rejected with its message", async () => {
    route({
      [`${CATALOG}/negotiation/n1`]: () => jsonResponse(SIGNED),
      ...pdcOk,
      [`${PDC}/consumer/exchange`]: () => jsonResponse({ code: 500, content: { success: false, message: "provider unreachable" } }, 500),
    });
    const out = await tools().get("request_data_exchange")!({ negotiationId: "n1" });
    expect(out.isError).toBe(true);
    expect(JSON.parse(out.content[0].text)).toEqual({ error: "pdc-rejected", message: "provider unreachable" });
  });

  it("maps a network error to pdc-unreachable", async () => {
    const mock = vi.fn(async (input: URL | string) => {
      if (String(input).startsWith(CATALOG)) return jsonResponse(SIGNED);
      throw new TypeError("fetch failed");
    });
    vi.stubGlobal("fetch", mock);
    const out = await tools().get("request_data_exchange")!({ negotiationId: "n1" });
    expect(out.isError).toBe(true);
    expect(JSON.parse(out.content[0].text).error).toBe("pdc-unreachable");
  });

  it("a failed login reports the HTTP status only, never the response body or the keys", async () => {
    route({
      [`${CATALOG}/negotiation/n1`]: () => jsonResponse(SIGNED),
      [`${PDC}/login`]: () => jsonResponse({ message: `bad ${SECRETS[0]} ${SECRETS[1]}` }, 404),
    });
    const out = await tools().get("request_data_exchange")!({ negotiationId: "n1" });
    const body = JSON.parse(out.content[0].text);
    expect(body.error).toBe("pdc-rejected");
    expect(body.message).toContain("404");
    for (const secret of SECRETS) expect(out.content[0].text).not.toContain(secret);
  });

  describe("get_exchange_result", () => {
    const exchangeUrl = `${PDC}/dataexchanges/dx1`;
    const inboxUrl = `${INBOX}/inbox/dx1`;
    const summary = { dataExchangeId: "dx1", receivedAt: "2026-11-23T10:00:00Z", contractUrl: C,
      recordCount: 2, byteSize: 64, sample: [{ a: 1 }] };

    it("reads the inbox summary only", async () => {
      const calls = route({
        [exchangeUrl]: () => jsonResponse({ code: 200, content: { _id: "dx1", status: "IMPORT_SUCCESS" } }),
        [inboxUrl]: () => jsonResponse(summary),
      });
      const out = await tools().get("get_exchange_result")!({ dataExchangeId: "dx1", waitSeconds: 0 });
      expect(JSON.parse(out.content[0].text)).toMatchObject({
        verdict: "delivered", pdcStatus: "IMPORT_SUCCESS", recordCount: 2, byteSize: 64, sample: [{ a: 1 }],
      });
      const inboxCalls = calls.filter((c) => c.url.startsWith(INBOX)).map((c) => c.url);
      expect(inboxCalls.length).toBeGreaterThan(0);
      for (const url of inboxCalls) expect(url).toBe(`${INBOX}/inbox/dx1`);
    });

    it("a denied exchange with an inbox stub entry is denied, not delivered", async () => {
      route({
        [exchangeUrl]: () => jsonResponse({ code: 200, content: { _id: "dx1", status: "IMPORT_SUCCESS", error: { message: POLICY_DENIED_MESSAGE } } }),
        [inboxUrl]: () => jsonResponse({ ...summary, recordCount: null, sample: [] }),
      });
      const out = await tools().get("get_exchange_result")!({ dataExchangeId: "dx1", waitSeconds: 0 });
      expect(JSON.parse(out.content[0].text)).toMatchObject({ verdict: "denied", recordCount: null });
    });

    it("waitSeconds 0 returns pending for a PENDING exchange without sleeping", async () => {
      const calls = route({
        [exchangeUrl]: () => jsonResponse({ code: 200, content: { _id: "dx1", status: "PENDING" } }),
        [inboxUrl]: () => jsonResponse({}, 404),
      });
      const out = await tools().get("get_exchange_result")!({ dataExchangeId: "dx1", waitSeconds: 0 });
      expect(JSON.parse(out.content[0].text)).toMatchObject({ verdict: "pending", pdcStatus: "PENDING", recordCount: null, byteSize: null, sample: [] });
      expect(calls.filter((c) => c.url === exchangeUrl)).toHaveLength(1);
    });

    it("an unknown id is pending with a null pdcStatus", async () => {
      route({
        [exchangeUrl]: () => jsonResponse({ code: 404, content: { error: "Data exchange not found" } }, 404),
        [inboxUrl]: () => jsonResponse({}, 404),
      });
      const out = await tools().get("get_exchange_result")!({ dataExchangeId: "dx1", waitSeconds: 0 });
      expect(JSON.parse(out.content[0].text)).toMatchObject({ verdict: "pending", pdcStatus: null });
    });

    it("polls every 2 s until the verdict is final", async () => {
      vi.useFakeTimers();
      try {
        let n = 0;
        route({
          [exchangeUrl]: () => jsonResponse({ code: 200, content: { _id: "dx1", status: ++n < 2 ? "PENDING" : "IMPORT_SUCCESS" } }),
          [inboxUrl]: () => jsonResponse(summary),
        });
        const pending = tools().get("get_exchange_result")!({ dataExchangeId: "dx1", waitSeconds: 20 });
        await vi.advanceTimersByTimeAsync(2000);
        const out = await pending;
        expect(JSON.parse(out.content[0].text).verdict).toBe("delivered");
        expect(n).toBe(2);
      } finally { vi.useRealTimers(); }
    });
  });
});
