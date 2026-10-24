import { z } from "zod";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { jsonResult } from "../catalog-client.js";
import { validateById, validateOffering, validateResource } from "../validator-client.js";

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
        "providernek szóló feedback-et. " +
        "offeringId-vel a katalógus-bejegyzés minőségét (DS4Skills CAT-02/03/06) és usage-feltételeit ellenőrzi.",
      inputSchema: {
        dataResource: z.record(z.unknown()).optional().describe("A validálandó JSON rekord."),
        resourceId: z.string().optional().describe("Katalógus DataResource Mongo ObjectId."),
        offeringId: z.string().optional().describe(
          "Katalógus ServiceOffering ObjectId: a bejegyzést (ds4s:CatalogueEntry) és a policy-jait (ds4s:UsageConditions) ellenőrzi.",
        ),
        profile: z.string().optional().describe(
          `Domain-profil IRI. Inline esetén default: ${DEFAULT_PROFILE}; resourceId esetén üresen auto-felismerés.`,
        ),
      },
    },
    async ({ dataResource, resourceId, offeringId, profile }) => {
      const hasText = (v: string | undefined): v is string => v !== undefined && v.trim() !== "";
      const present = [dataResource !== undefined, hasText(resourceId), hasText(offeringId)].filter(Boolean).length;
      if (present !== 1) throw new Error("validate_offering: exactly one of dataResource, resourceId, offeringId is required");
      if (dataResource) return jsonResult(await validateResource(dataResource, profile ?? DEFAULT_PROFILE));
      if (hasText(resourceId)) return jsonResult(await validateById(resourceId, profile));
      return jsonResult(await validateOffering(offeringId as string));
    },
  );
}
