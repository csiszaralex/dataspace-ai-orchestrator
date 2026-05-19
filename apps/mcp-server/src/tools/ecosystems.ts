import { z } from "zod";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { catalogFetch, jsonResult } from "../catalog-client.js";

export function registerEcosystemTools(server: McpServer) {
  server.registerTool(
    "get_ecosystem",
    {
      title: "Get ecosystem",
      description:
        "Egy ökoszisztéma részleteit adja vissza — résztvevők, orchestrator, " +
        "ajánlatok, business logic, contract status. " +
        "withOfferings=true esetén az összes hozzátartozó offering is benne van.",
      inputSchema: {
        id: z.string().describe("Ecosystem Mongo ObjectId."),
        withOfferings: z
          .boolean()
          .optional()
          .describe("Ha true, az ökoszisztémához tartozó offering-eket is visszaadja."),
      },
    },
    async ({ id, withOfferings }) => {
      const data = await catalogFetch(`/ecosystems/${id}`, {
        populated: true,
        withOfferings: withOfferings ?? false,
      });
      return jsonResult(data);
    }
  );
}
