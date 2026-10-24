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

  it("register_offering validates the entry first, then POSTs and returns created+validation", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse(VALID))
      .mockResolvedValueOnce(jsonResponse({ _id: "new1", name: "Grades", status: "published" }, 201));
    vi.stubGlobal("fetch", fetchMock);
    const out = await tools().get("register_offering")!({
      name: "Grades", description: "Anonymised grades", location: "HU", keywords: "grades, skills",
      dataResources: "bbbbbbbbbbbbbbbbbbbb0001",
    });
    expect(out.isError).toBeUndefined();
    const body = JSON.parse(out.content[0].text);
    expect(body.created._id).toBe("new1");
    expect(body.validation.overallStatus).toBe("VALID");
    const [vUrl, vInit] = fetchMock.mock.calls[0];
    expect(String(vUrl)).toBe("http://validator:8100/validate");
    const sent = JSON.parse((vInit as RequestInit).body as string);
    expect(sent.domainProfile).toBe("ds4s:CatalogueEntry");
    expect(sent.dataResource).toMatchObject({ name: "Grades", keywords: ["grades", "skills"],
      dataResources: ["bbbbbbbbbbbbbbbbbbbb0001"], location: "HU" });
    const [cUrl, cInit] = fetchMock.mock.calls[1];
    expect(String(cUrl)).toBe("http://catalog-stub:8200/v1/serviceofferings");
    expect((cInit as RequestInit).method).toBe("POST");
  });

  it("register_offering refuses an INVALID entry without writing", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(jsonResponse(INVALID));
    vi.stubGlobal("fetch", fetchMock);
    const out = await tools().get("register_offering")!({ name: "x", description: "" });
    expect(out.isError).toBe(true);
    const body = JSON.parse(out.content[0].text);
    expect(body.error).toBe("catalogue-entry-invalid");
    expect(body.validation.feedback.summary).toContain("description");
    expect(fetchMock).toHaveBeenCalledTimes(1);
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
    expect(body.qualityScore).toBe(0.7);
    expect(body.validatedAt).toMatch(/Z$/);
    expect(body.source).toBe("agent");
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

  it("start_negotiation resolves the provider from the offering and reports 409 as isError", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ _id: "o1", providedBy: "p1" }))
      .mockResolvedValueOnce(jsonResponse({ _id: "n1", negotiationStatus: "Requested" }));
    vi.stubGlobal("fetch", fetchMock);
    const out = await tools().get("start_negotiation")!({ offeringId: "o1", consumerId: "c1", purpose: "research" });
    expect(JSON.parse(out.content[0].text).negotiationStatus).toBe("Requested");
    expect(String(fetchMock.mock.calls[0][0])).toBe("http://catalog-stub:8200/v1/serviceofferings/o1");
    const [url, init] = fetchMock.mock.calls[1];
    expect(String(url)).toBe("http://catalog-stub:8200/v1/negotiation");
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({
      provider: "p1", consumer: "c1", providerServiceOffering: "o1", consumerServiceOffering: "", purpose: "research",
    });

    const dup = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ _id: "o1", providedBy: { _id: "p1" } }))
      .mockResolvedValueOnce(jsonResponse({ message: "negotiation already exists", _id: "n1" }, 409));
    vi.stubGlobal("fetch", dup);
    const again = await tools().get("start_negotiation")!({ offeringId: "o1", consumerId: "c1", purpose: "x" });
    expect(again.isError).toBe(true);
    expect(JSON.parse(again.content[0].text)).toMatchObject({ error: "negotiation-exists", _id: "n1" });
  });
});
