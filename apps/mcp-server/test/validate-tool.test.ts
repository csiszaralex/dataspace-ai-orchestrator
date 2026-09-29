import { afterEach, describe, expect, it, vi } from "vitest";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { registerValidateTool } from "../src/tools/validate.js";

type ToolHandler = (args: Record<string, unknown>) => Promise<{ content: { type: string; text: string }[] }>;

function captureTool(): ToolHandler {
  const server = new McpServer({ name: "t", version: "0" });
  let handler: ToolHandler | undefined;
  const original = server.registerTool.bind(server);
  (server as unknown as { registerTool: unknown }).registerTool = (
    name: string, cfg: unknown, cb: ToolHandler,
  ) => { if (name === "validate_offering") handler = cb; return original(name, cfg as never, cb as never); };
  registerValidateTool(server);
  if (!handler) throw new Error("tool not registered");
  return handler;
}

describe("validate_offering", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it("posts inline dataResource to the validator and returns its JSON", async () => {
    const result = { overallStatus: "INVALID_MISSING_REQUIRED", shaclViolations: [{ path: "edu:courseCode" }] };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(result), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    vi.stubEnv("VALIDATOR_URL", "http://validator:8100");

    const out = await captureTool()({ dataResource: { courseName: "Adatbazisok" } });

    expect(JSON.parse(out.content[0].text)).toEqual(result);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe("http://validator:8100/validate");
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({
      dataResource: { courseName: "Adatbazisok" },
      domainProfile: "edu:CourseGradeRecord",
      resourceId: null,
    });
  });

  it("fetches the offering when only offeringId is given", async () => {
    const offering = { _id: "abc", name: "X", courseCode: "VIMIAC20" };
    const result = { overallStatus: "VALID" };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(offering), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(result), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    const out = await captureTool()({ offeringId: "abc", profile: "edu:CourseGradeRecord" });

    expect(JSON.parse(out.content[0].text)).toEqual(result);
    expect(String(fetchMock.mock.calls[0][0])).toContain("/serviceofferings/abc");
    const body = JSON.parse((fetchMock.mock.calls[1][1] as RequestInit).body as string);
    expect(body.resourceId).toBe("abc");
  });

  it("rejects when neither input is present", async () => {
    await expect(captureTool()({})).rejects.toThrow("dataResource or offeringId");
  });

  it("surfaces validator HTTP errors with status", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("boom", { status: 500, statusText: "Internal Server Error" }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(captureTool()({ dataResource: { courseName: "X" } })).rejects.toThrow(
      "Validator 500 Internal Server Error",
    );
  });
});
