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

  it("calls the validator by resourceId (profile optional) and returns its JSON", async () => {
    const result = { overallStatus: "NO_SAMPLE", payloadSource: "none", resourceId: "dr1" };
    const fetchMock = vi.fn().mockImplementation(async () => new Response(JSON.stringify(result), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    vi.stubEnv("VALIDATOR_URL", "http://validator:8100/");

    const out = await captureTool()({ resourceId: "dr1" });
    expect(JSON.parse(out.content[0].text)).toEqual(result);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe("http://validator:8100/validate/dr1");
    expect((init as RequestInit).method).toBe("POST");

    await captureTool()({ resourceId: "dr 2", profile: "edu:EnrollmentRecord" });
    expect(String(fetchMock.mock.calls[1][0])).toBe(
      "http://validator:8100/validate/dr%202?profile=edu%3AEnrollmentRecord",
    );
  });

  it("surfaces validator 404 for an unknown resourceId", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ error: "resource-not-found" }), { status: 404, statusText: "Not Found" }),
    ));
    await expect(captureTool()({ resourceId: "nope" })).rejects.toThrow("Validator 404 Not Found");
  });

  it("rejects when neither input is present", async () => {
    await expect(captureTool()({})).rejects.toThrow("exactly one of");
  });

  it("validates a catalogue entry by offeringId", async () => {
    const result = { offeringId: "o1", overallStatus: "VALID", entry: { overallStatus: "VALID" }, policies: [] };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(result), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    vi.stubEnv("VALIDATOR_URL", "http://validator:8100");
    const out = await captureTool()({ offeringId: "o1" });
    expect(JSON.parse(out.content[0].text)).toEqual(result);
    expect(String(fetchMock.mock.calls[0][0])).toBe("http://validator:8100/validate/offering/o1");
    await expect(captureTool()({ offeringId: "o1", resourceId: "r1" })).rejects.toThrow("exactly one of");
  });

  it("treats blank string arguments as absent", async () => {
    await expect(captureTool()({ offeringId: "" })).rejects.toThrow("exactly one of");
    await expect(captureTool()({ resourceId: " " })).rejects.toThrow("exactly one of");
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ offeringId: "o1" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    vi.stubEnv("VALIDATOR_URL", "http://validator:8100");
    await captureTool()({ resourceId: "", offeringId: "o1" });
    expect(String(fetchMock.mock.calls[0][0])).toBe("http://validator:8100/validate/offering/o1");
  });

  it("surfaces validator HTTP errors with status", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("boom", { status: 500, statusText: "Internal Server Error" }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(captureTool()({ dataResource: { courseName: "X" } })).rejects.toThrow(
      "Validator 500 Internal Server Error",
    );
  });
});
