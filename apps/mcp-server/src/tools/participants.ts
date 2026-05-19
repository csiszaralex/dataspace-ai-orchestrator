import { z } from "zod";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { catalogFetch, jsonResult } from "../catalog-client.js";

export function registerParticipantTools(server: McpServer) {
  server.registerTool(
    "get_participant",
    {
      title: "Get participant",
      description:
        "Egy adattér résztvevő (szervezet) részletes önleírását adja vissza. " +
        "A search_catalog organizations.items[].providedBy vagy organizations.items[]._id azonosítóit használd.",
      inputSchema: {
        id: z.string().describe("Participant Mongo ObjectId."),
      },
    },
    async ({ id }) => {
      const data = await catalogFetch(`/participants/${id}`, { populated: true });
      return jsonResult(data);
    }
  );

  server.registerTool(
    "list_participant_offerings",
    {
      title: "List service offerings of a participant",
      description:
        "Egy résztvevő összes service offering-jét listázza tömör formában. " +
        "A részletekért használd a get_service_offering-et az _id-vel.",
      inputSchema: {
        id: z.string().describe("Participant Mongo ObjectId."),
      },
    },
    async ({ id }) => {
      const data = await catalogFetch<unknown[]>(
        `/serviceofferings/participant/${id}`,
        { populated: true }
      );
      const items = Array.isArray(data) ? data : [];
      const compact = items.map((o) => {
        const item = o as Record<string, unknown>;
        return {
          _id: item._id,
          name: item.name,
          description:
            typeof item.description === "string"
              ? (item.description as string).slice(0, 200)
              : undefined,
          keywords: item.keywords,
          category: item.category,
        };
      });
      return jsonResult({ total: compact.length, items: compact });
    }
  );
}
