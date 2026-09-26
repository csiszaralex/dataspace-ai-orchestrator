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
