import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { registerWriteTools } from "../src/tools/write.js";
import { captureTools, jsonResponse } from "./helpers.js";

const VALID = { overallStatus: "VALID", feedback: { summary: "ok", items: [], aiSuggestions: [] } };
const INVALID = { overallStatus: "INVALID_MISSING_REQUIRED",
  feedback: { summary: "Hiányzik a description", items: [{ path: "ds4s:description" }], aiSuggestions: [] } };

function tools() { return captureTools(registerWriteTools); }

describe("write tools", () => {
  beforeEach(() => {
    vi.stubEnv("CATALOG_API_URL", "http://catalog-stub:8200/v1");
    vi.stubEnv("VALIDATOR_URL", "http://validator:8100");
  });
  afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

  const BASE = { _id: "base1", providedBy: "aaaaaaaaaaaaaaaaaaaa0001", location: "HU", keywords: ["grades"], category: [{ _id: "cat1" }],
    policy: [{ _id: "pol1" }], dataResources: ["bbbbbbbbbbbbbbbbbbbb0009"] };

  it("register_offering inherits from the base offering, validates, then POSTs", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse(BASE))
      .mockResolvedValueOnce(jsonResponse(VALID))
      .mockResolvedValueOnce(jsonResponse({ _id: "new1", name: "Grades", status: "published" }, 201));
    vi.stubGlobal("fetch", fetchMock);
    const out = await tools().get("register_offering")!({
      name: "Grades", description: "Anonymised grades", basedOnOfferingId: "base1",
      keywords: "grades, skills", dataResources: "bbbbbbbbbbbbbbbbbbbb0001",
    });
    expect(out.isError).toBeUndefined();
    const body = JSON.parse(out.content[0].text);
    expect(body.created._id).toBe("new1");
    expect(body.validation.overallStatus).toBe("VALID");
    expect(String(fetchMock.mock.calls[0][0])).toBe("http://catalog-stub:8200/v1/serviceofferings/base1");
    const [vUrl, vInit] = fetchMock.mock.calls[1];
    expect(String(vUrl)).toBe("http://validator:8100/validate");
    const sent = JSON.parse((vInit as RequestInit).body as string);
    expect(sent.domainProfile).toBe("ds4s:CatalogueEntry");
    expect(sent.dataResource).toMatchObject({ name: "Grades", keywords: ["grades", "skills"],
      dataResources: ["bbbbbbbbbbbbbbbbbbbb0001"], location: "HU",
      policy: [{ _id: "pol1" }], category: [{ _id: "cat1" }],
      providedBy: "aaaaaaaaaaaaaaaaaaaa0001" });
    const [cUrl, cInit] = fetchMock.mock.calls[2];
    expect(String(cUrl)).toBe("http://catalog-stub:8200/v1/serviceofferings");
    expect((cInit as RequestInit).method).toBe("POST");
    expect(JSON.parse((cInit as RequestInit).body as string).providedBy).toBe("aaaaaaaaaaaaaaaaaaaa0001");
  });

  it("register_offering resolves providedBy from a populated base offering", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ ...BASE, providedBy: { _id: "p1", legalName: "X" } }))
      .mockResolvedValueOnce(jsonResponse(VALID))
      .mockResolvedValueOnce(jsonResponse({ _id: "new2" }, 201));
    vi.stubGlobal("fetch", fetchMock);
    await tools().get("register_offering")!({ name: "G", description: "d", basedOnOfferingId: "base1" });
    const sent = JSON.parse((fetchMock.mock.calls[1][1] as RequestInit).body as string);
    expect(sent.dataResource.providedBy).toBe("p1");
    expect(JSON.parse((fetchMock.mock.calls[2][1] as RequestInit).body as string).providedBy).toBe("p1");
  });

  it("register_offering refuses an INVALID entry without writing", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ ...BASE, policy: [] }))
      .mockResolvedValueOnce(jsonResponse(INVALID));
    vi.stubGlobal("fetch", fetchMock);
    const out = await tools().get("register_offering")!({ name: "x", description: "", basedOnOfferingId: "base1" });
    expect(out.isError).toBe(true);
    const body = JSON.parse(out.content[0].text);
    expect(body.error).toBe("catalogue-entry-invalid");
    expect(body.validation.feedback.summary).toContain("description");
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls.filter(([, init]) => (init as RequestInit | undefined)?.method === "POST"
      && !String((init as RequestInit).body).includes("domainProfile"))).toHaveLength(0);
  });

  it("patch_quality_score PATCHes a numeric score with a timestamp", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ _id: "dr1", qualityScore: 0.7 }));
    vi.stubGlobal("fetch", fetchMock);
    const out = await tools().get("patch_quality_score")!({ resourceId: "dr1", score: "0.7" });
    expect(JSON.parse(out.content[0].text).qualityScore).toBe(0.7);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe("http://catalog-stub:8200/v1/dataresources/dr1");
    expect((init as RequestInit).method).toBe("PATCH");
    const body = JSON.parse((init as RequestInit).body as string);
    expect(body.agentQualityScore).toBe(0.7);
    expect(body.agentScoredAt).toMatch(/Z$/);
    expect(body.agentScoreSource).toBe("agent");
    expect(body.qualityScore).toBeUndefined();
    await expect(tools().get("patch_quality_score")!({ resourceId: "dr1", score: "1.5" }))
      .rejects.toThrow("score must be a number between 0 and 1");
  });

  it("patch_quality_score rejects blank scores without calling fetch", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    for (const score of ["", "  "]) {
      await expect(tools().get("patch_quality_score")!({ resourceId: "dr1", score }))
        .rejects.toThrow("score must be a number between 0 and 1");
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });

  const POST_BODY = { provider: "p1", consumer: "c1", providerServiceOffering: "o1", purpose: "research" };

  it("start_negotiation resolves the provider from the offering and forwards consumerOfferingId", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ _id: "o1", providedBy: "p1" }))
      .mockResolvedValueOnce(jsonResponse({ _id: "n1", negotiationStatus: "SignatureReady" }));
    vi.stubGlobal("fetch", fetchMock);
    const out = await tools().get("start_negotiation")!({
      offeringId: "o1", consumerId: "c1", purpose: "research", consumerOfferingId: "co1",
    });
    expect(JSON.parse(out.content[0].text).negotiationStatus).toBe("SignatureReady");
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(String(fetchMock.mock.calls[0][0])).toBe("http://catalog-stub:8200/v1/serviceofferings/o1");
    const [url, init] = fetchMock.mock.calls[1];
    expect(String(url)).toBe("http://catalog-stub:8200/v1/negotiation");
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({ ...POST_BODY, consumerServiceOffering: "co1" });
  });

  it("start_negotiation picks the consumer's single software offering when none is given", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ _id: "o1", providedBy: "p1" }))
      .mockResolvedValueOnce(jsonResponse([
        { _id: "co-data", softwareResources: [] },
        { _id: "co-soft", softwareResources: ["sw1"] },
      ]))
      .mockResolvedValueOnce(jsonResponse({ _id: "n1", negotiationStatus: "SignatureReady" }));
    vi.stubGlobal("fetch", fetchMock);
    await tools().get("start_negotiation")!({ offeringId: "o1", consumerId: "c1", purpose: "research" });
    expect(String(fetchMock.mock.calls[1][0])).toBe("http://catalog-stub:8200/v1/serviceofferings/participant/c1");
    expect(JSON.parse((fetchMock.mock.calls[2][1] as RequestInit).body as string).consumerServiceOffering).toBe("co-soft");
  });

  it("start_negotiation treats a blank consumerOfferingId as absent", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ _id: "o1", providedBy: "p1" }))
      .mockResolvedValueOnce(jsonResponse([{ _id: "co-soft", softwareResources: ["sw1"] }]))
      .mockResolvedValueOnce(jsonResponse({ _id: "n1", negotiationStatus: "SignatureReady" }));
    vi.stubGlobal("fetch", fetchMock);
    await tools().get("start_negotiation")!({
      offeringId: "o1", consumerId: "c1", purpose: "research", consumerOfferingId: " ",
    });
    expect(JSON.parse((fetchMock.mock.calls[2][1] as RequestInit).body as string).consumerServiceOffering).toBe("co-soft");
  });

  it("start_negotiation sends an empty consumer offering when the choice is not unique", async () => {
    for (const offerings of [[], [{ _id: "a", softwareResources: ["s"] }, { _id: "b", softwareResources: ["t"] }]]) {
      const fetchMock = vi.fn()
        .mockResolvedValueOnce(jsonResponse({ _id: "o1", providedBy: "p1" }))
        .mockResolvedValueOnce(jsonResponse(offerings))
        .mockResolvedValueOnce(jsonResponse({ _id: "n1", negotiationStatus: "Requested" }));
      vi.stubGlobal("fetch", fetchMock);
      await tools().get("start_negotiation")!({ offeringId: "o1", consumerId: "c1", purpose: "research" });
      expect(JSON.parse((fetchMock.mock.calls[2][1] as RequestInit).body as string).consumerServiceOffering).toBe("");
    }
  });

  it("start_negotiation returns the existing record with reused: true on a 409", async () => {
    const record = { _id: "n1", negotiationStatus: "SignatureReady" };
    const dup = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ _id: "o1", providedBy: { _id: "p1" } }))
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(jsonResponse({ message: "negotiation already exists", _id: "n1" }, 409))
      .mockResolvedValueOnce(jsonResponse(record));
    vi.stubGlobal("fetch", dup);
    const again = await tools().get("start_negotiation")!({ offeringId: "o1", consumerId: "c1", purpose: "x" });
    expect(again.isError).toBeUndefined();
    expect(JSON.parse(again.content[0].text)).toEqual({ ...record, reused: true });
    expect(String(dup.mock.calls[3][0])).toBe("http://catalog-stub:8200/v1/negotiation/n1");
  });
});
