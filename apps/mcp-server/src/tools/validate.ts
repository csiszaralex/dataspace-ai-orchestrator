import { z } from "zod";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { jsonResult } from "../catalog-client.js";
import { validateById, validateResource } from "../validator-client.js";

const DEFAULT_PROFILE = "edu:CourseGradeRecord";

export function registerValidateTool(server: McpServer) {
  server.registerTool(
    "validate_offering",
    {
      title: "Validate a data resource against a domain profile",
      description:
        "Szemantikus domain-validáció (struktúra + SHACL + AI). Adj meg VAGY egy dataResource " +
        "JSON-rekordot (inline validálás a profile szerint, default " + DEFAULT_PROFILE + "), " +
        "VAGY egy resourceId-t: a katalógus DataResource azonosítóját (a service offering " +
        "dataResources listájának eleme) — ekkor a validátor a katalógusból lekéri az erőforrást " +
        "és annak anonimizált mintáját (anonymized_extract) validálja; profile nélkül a " +
        "legjobban illeszkedő profilt választja. Visszaadja az overallStatus-t (VALID, " +
        "VALID_WITH_WARNING, INVALID_*, NO_SAMPLE ha nincs minta), a shaclViolations-t és a " +
        "providernek szóló feedback-et.",
      inputSchema: {
        dataResource: z.record(z.unknown()).optional().describe("A validálandó JSON rekord."),
        resourceId: z.string().optional().describe("Katalógus DataResource Mongo ObjectId."),
        profile: z.string().optional().describe(
          `Domain-profil IRI. Inline esetén default: ${DEFAULT_PROFILE}; resourceId esetén üresen auto-felismerés.`,
        ),
      },
    },
    async ({ dataResource, resourceId, profile }) => {
      if (dataResource) {
        return jsonResult(await validateResource(dataResource, profile ?? DEFAULT_PROFILE));
      }
      if (resourceId) {
        return jsonResult(await validateById(resourceId, profile));
      }
      throw new Error("validate_offering: dataResource or resourceId is required");
    },
  );
}
