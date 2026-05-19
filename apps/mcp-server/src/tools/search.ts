import { z } from "zod";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { catalogFetch, jsonResult } from "../catalog-client.js";

type Rubric = "all" | "data" | "service" | "infrastructure" | "project" | "organization";

type Paged<T> = { limit: number; total: number; page: number; data: T[] };
type SearchResponse = {
  offers: Paged<Record<string, unknown>>;
  organizations: Paged<Record<string, unknown>>;
  projects: Paged<Record<string, unknown>>;
  infrastructureServices: Paged<Record<string, unknown>>;
};

function compact(item: Record<string, unknown>) {
  return {
    _id: item._id,
    name: item.name,
    description: typeof item.description === "string"
      ? (item.description as string).slice(0, 200)
      : undefined,
    providedBy: item.providedBy,
    organizationName:
      (item.associatedOrganisation as { selfDescription?: { hasLegallyBindingName?: string } })
        ?.selfDescription?.hasLegallyBindingName,
  };
}

function compactPage(p: Paged<Record<string, unknown>> | undefined) {
  if (!p) return undefined;
  return {
    total: p.total,
    page: p.page,
    limit: p.limit,
    items: p.data.map(compact),
  };
}

export function registerSearchTool(server: McpServer) {
  server.registerTool(
    "search_catalog",
    {
      title: "Search VisionsTrust catalog",
      description:
        "Keresés a VisionsTrust adattér katalógusban. Visszaad ajánlatokat (offers), " +
        "szervezeteket (organizations), projekteket (projects) és infrastruktúra " +
        "szolgáltatásokat (infrastructureServices). A részletekért használd a get_* eszközöket.",
      inputSchema: {
        search: z.string().optional().describe("Kulcsszó (név/leírás)."),
        rubric: z
          .enum(["all", "data", "service", "infrastructure", "project", "organization"])
          .optional()
          .describe("Szűkítés egy típusra. Default: all."),
        page: z.number().int().min(0).optional().describe("Lapszám, 0-tól. Default: 0."),
        limit: z.number().int().min(1).max(50).optional().describe("Lapméret. Default: 10."),
      },
    },
    async ({ search, rubric, page, limit }) => {
      const r: Rubric = rubric ?? "all";
      const p = page ?? 0;
      const l = limit ?? 10;

      const data = await catalogFetch<SearchResponse>("/catalog/search", {
        rubric: r,
        search: search ?? "",
        offerLimit: l,
        offerPage: p,
        organizationLimit: l,
        organizationPage: p,
        projectLimit: l,
        projectPage: p,
        infrastructureLimit: l,
        infrastructurePage: p,
        populated: true,
      });

      return jsonResult({
        offers: compactPage(data.offers),
        organizations: compactPage(data.organizations),
        projects: compactPage(data.projects),
        infrastructureServices: compactPage(data.infrastructureServices),
      });
    }
  );
}
