import { z } from "zod";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { catalogFetch, jsonResult } from "../catalog-client.js";

export function registerOfferingTools(server: McpServer) {
  server.registerTool(
    "get_service_offering",
    {
      title: "Get service offering",
      description:
        "Egy service offering teljes önleírását adja vissza, beleértve a policy-kat, " +
        "termsAndConditions-t és az aggregationOf-ban szereplő erőforrásokat.",
      inputSchema: {
        id: z.string().describe("ServiceOffering Mongo ObjectId."),
      },
    },
    async ({ id }) => {
      const data = await catalogFetch(`/serviceofferings/${id}`, { populated: true });
      return jsonResult(data);
    }
  );
}
