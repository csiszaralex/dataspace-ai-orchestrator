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

  it("registers ping + the 9 read tools + validate_offering + get_negotiation without the write flag", () => {
    vi.stubEnv("CATALOG_WRITE_ENABLED", "false");
    const n = names();
    expect(n).toHaveLength(12);
    expect(n).toContain("get_negotiation");
    expect(n).toContain("search_catalog");
    expect(n).toContain("validate_offering");
    expect(n.filter((x) => WRITE_TOOLS.has(x))).toEqual([]);
  });

  it("adds the catalogue write tools only with the flag AND a stub catalogue URL", () => {
    vi.stubEnv("CATALOG_WRITE_ENABLED", "true");
    vi.stubEnv("CATALOG_API_URL", "https://api.visionstrust.com/v1");
    expect(names().filter((x) => WRITE_TOOLS.has(x))).toEqual([]);
    vi.stubEnv("CATALOG_API_URL", "http://catalog-stub:8200/v1");
    expect(names().filter((x) => WRITE_TOOLS.has(x)).sort()).toEqual(
      ["patch_quality_score", "register_offering", "start_negotiation"],
    );
    expect(names()).toHaveLength(15);
  });

  describe("data exchange tools", () => {
    function pdcEnv() {
      vi.stubEnv("CONSUMER_PDC_URL", "http://consumer-pdc:3000");
      vi.stubEnv("CONSUMER_PDC_SERVICE_KEY", "sk");
      vi.stubEnv("CONSUMER_PDC_SECRET_KEY", "xk");
      vi.stubEnv("CONSUMER_INBOX_URL", "http://consumer-inbox:8300");
    }

    it("never registers a sign* or decline* tool, in any configuration (signing and declining are human actions)", () => {
      for (const withPdc of [false, true]) {
        if (withPdc) pdcEnv();
        for (const write of ["false", "true"]) {
          vi.stubEnv("CATALOG_WRITE_ENABLED", write);
          for (const url of ["https://api.visionstrust.com/v1", "http://catalog-stub:8200/v1"]) {
            vi.stubEnv("CATALOG_API_URL", url);
            const n = names();
            expect(n.length).toBeGreaterThan(0);
            expect(n.filter((x) => x.startsWith("sign") || x.startsWith("decline"))).toEqual([]);
          }
        }
      }
    });

    it("request_data_exchange needs the write gate and the PDC variables; get_exchange_result only the PDC variables", () => {
      vi.stubEnv("CATALOG_WRITE_ENABLED", "true");
      vi.stubEnv("CATALOG_API_URL", "https://api.visionstrust.com/v1");
      pdcEnv();
      expect(names()).not.toContain("request_data_exchange");
      expect(names()).toContain("get_exchange_result");

      vi.stubEnv("CATALOG_API_URL", "http://catalog-stub:8200/v1");
      expect(names()).toContain("request_data_exchange");
      expect(WRITE_TOOLS.has("request_data_exchange")).toBe(true);

      vi.stubEnv("CONSUMER_PDC_SECRET_KEY", "");
      expect(names()).not.toContain("request_data_exchange");
      expect(names()).not.toContain("get_exchange_result");
    });
  });
});
