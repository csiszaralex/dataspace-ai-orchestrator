import { z } from "zod";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { catalogFetch, jsonResult } from "../catalog-client.js";

export function registerInfrastructureTools(server: McpServer) {
  server.registerTool(
    "get_infrastructure_service",
    {
      title: "Get infrastructure service",
      description:
        "Egy infrastruktúra szolgáltatás (pl. data aggregation, anonymization) önleírása. " +
        "A search_catalog infrastructureServices találatainak _id-jét használd.",
      inputSchema: {
        id: z.string().describe("InfrastructureService Mongo ObjectId."),
      },
    },
    async ({ id }) => {
      const data = await catalogFetch(`/infrastructureServices/${id}`);
      return jsonResult(data);
    }
  );
}
