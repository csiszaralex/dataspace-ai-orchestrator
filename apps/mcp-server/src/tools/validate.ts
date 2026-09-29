import { z } from "zod";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { catalogFetch, jsonResult } from "../catalog-client.js";
import { validateResource } from "../validator-client.js";

const DEFAULT_PROFILE = "edu:CourseGradeRecord";

export function registerValidateTool(server: McpServer) {
  server.registerTool(
    "validate_offering",
    {
      title: "Validate a data resource against a domain profile",
      description:
        "Szemantikus domain-validáció: eldönti, hogy egy adatleírás (JSON) tartalmilag helyes-e " +
        "a megadott domain-profilhoz képest (struktúra + SHACL). Adj meg VAGY egy dataResource " +
        "JSON-t, VAGY egy offeringId-t (ekkor a service offering önleírását validálja). " +
        "Visszaadja az overallStatus-t és a megsértett kötöttségeket (shaclViolations). " +
        "Megjegyzés: offeringId esetén ideiglenesen magát a service offering dokumentumot " +
        "validálja (nem a mögöttes DataResource-t); az eredmény ilyenkor tájékoztató jellegű.",
      inputSchema: {
        dataResource: z.record(z.unknown()).optional().describe("A validálandó JSON rekord."),
        offeringId: z.string().optional().describe("ServiceOffering Mongo ObjectId a katalógusból."),
        profile: z.string().optional().describe(`Domain-profil IRI. Default: ${DEFAULT_PROFILE}.`),
      },
    },
    async ({ dataResource, offeringId, profile }) => {
      const p = profile ?? DEFAULT_PROFILE;
      if (dataResource) {
        return jsonResult(await validateResource(dataResource, p, offeringId));
      }
      if (offeringId) {
        // Interim: validates the ServiceOffering document itself as the payload.
        // To be replaced with resourceId + validator /validate/{id}; a Policy stage
        // must treat this proxy verdict as not-applicable, not as INVALID.
        const offering = await catalogFetch<Record<string, unknown>>(
          `/serviceofferings/${encodeURIComponent(offeringId)}`, { populated: true },
        );
        return jsonResult(await validateResource(offering, p, offeringId));
      }
      throw new Error("validate_offering: dataResource or offeringId is required");
    },
  );
}
