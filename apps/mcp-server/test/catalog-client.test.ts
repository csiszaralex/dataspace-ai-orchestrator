import { afterEach, describe, expect, it, vi } from "vitest";
import { catalogFetch, jsonResult } from "../src/catalog-client.js";

describe("catalogFetch", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("builds the URL with non-empty query params and returns JSON", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const data = await catalogFetch<{ ok: boolean }>("/catalog/search", {
      search: "x", rubric: "", page: 0,
    });

    expect(data).toEqual({ ok: true });
    const url = String(fetchMock.mock.calls[0][0]);
    expect(url).toContain("/catalog/search?search=x&page=0");
    expect(url).not.toContain("rubric=");
  });

  it("throws with status on non-2xx", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("nope", { status: 404, statusText: "Not Found" })));
    await expect(catalogFetch("/participants/1")).rejects.toThrow("Catalog API 404 Not Found on /participants/1");
  });
});

describe("jsonResult", () => {
  it("wraps payload as MCP text content", () => {
    expect(jsonResult({ a: 1 })).toEqual({
      content: [{ type: "text", text: JSON.stringify({ a: 1 }, null, 2) }],
    });
  });
});

describe("catalogFetch writes and stub gate", () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

  it("sends JSON body with method and returns the created document", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ _id: "n1" }), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    vi.stubEnv("CATALOG_API_URL", "http://catalog-stub:8200/v1");
    const { catalogFetch } = await import("../src/catalog-client.js");
    const doc = await catalogFetch<{ _id: string }>("/serviceofferings", undefined, { method: "POST", body: { name: "x" } });
    expect(doc).toEqual({ _id: "n1" });
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe("http://catalog-stub:8200/v1/serviceofferings");
    expect((init as RequestInit).method).toBe("POST");
    expect((init as RequestInit).headers).toMatchObject({ "content-type": "application/json" });
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({ name: "x" });
  });

  it("isStubUrl / writeEnabled follow the validator's rule", async () => {
    const { isStubUrl, writeEnabled } = await import("../src/catalog-client.js");
    expect(isStubUrl("http://localhost:8200/v1")).toBe(true);
    expect(isStubUrl("http://catalog-stub:8200/v1")).toBe(true);
    expect(isStubUrl("https://api.visionstrust.com/v1")).toBe(false);
    expect(isStubUrl("not a url")).toBe(false);
    vi.stubEnv("CATALOG_WRITE_ENABLED", "true");
    vi.stubEnv("CATALOG_API_URL", "https://api.visionstrust.com/v1");
    expect(writeEnabled()).toBe(false);
    vi.stubEnv("CATALOG_API_URL", "http://catalog-stub:8200/v1");
    expect(writeEnabled()).toBe(true);
    vi.stubEnv("CATALOG_WRITE_ENABLED", "0");
    expect(writeEnabled()).toBe(false);
  });
});

describe("envMillis", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("falls back unless the env value is a finite number > 0", async () => {
    const { envMillis } = await import("../src/catalog-client.js");
    for (const bad of ["", "abc", "0", "-5"]) {
      vi.stubEnv("CATALOG_TIMEOUT_MS", bad);
      expect(envMillis("CATALOG_TIMEOUT_MS", 30000)).toBe(30000);
    }
    vi.stubEnv("CATALOG_TIMEOUT_MS", "2500");
    expect(envMillis("CATALOG_TIMEOUT_MS", 30000)).toBe(2500);
  });
});
