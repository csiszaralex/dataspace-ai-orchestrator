import { afterEach, describe, expect, it, vi } from "vitest";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { registerAllTools, WRITE_TOOLS } from "../src/server.js";

function names(): string[] {
  const server = new McpServer({ name: "t", version: "0" });
  const seen: string[] = [];
  const original = server.registerTool.bind(server);
  (server as unknown as { registerTool: unknown }).registerTool = (name: string, cfg: unknown, cb: unknown) => {
    seen.push(name); return original(name, cfg as never, cb as never);
  };
  registerAllTools(server);
  return seen;
}

describe("registerAllTools", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("registers ping + the 9 read tools + validate_offering without the write flag", () => {
    vi.stubEnv("CATALOG_WRITE_ENABLED", "false");
    const n = names();
    expect(n).toHaveLength(11);
    expect(n).toContain("search_catalog");
    expect(n).toContain("validate_offering");
    expect(n.filter((x) => WRITE_TOOLS.has(x))).toEqual([]);
  });

  it("adds the 3 write tools only with the flag AND a stub catalogue URL", () => {
    vi.stubEnv("CATALOG_WRITE_ENABLED", "true");
    vi.stubEnv("CATALOG_API_URL", "https://api.visionstrust.com/v1");
    expect(names().filter((x) => WRITE_TOOLS.has(x))).toEqual([]);
    vi.stubEnv("CATALOG_API_URL", "http://catalog-stub:8200/v1");
    expect(names().filter((x) => WRITE_TOOLS.has(x)).sort()).toEqual(
      ["patch_quality_score", "register_offering", "start_negotiation"],
    );
    expect(names()).toHaveLength(14);
  });
});
