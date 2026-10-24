import { z } from "zod";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { catalogFetch, errorResult, jsonResult } from "../catalog-client.js";
import { validateResource } from "../validator-client.js";

const ENTRY_PROFILE = "ds4s:CatalogueEntry";

function splitList(value?: string): string[] {
  return (value ?? "").split(",").map((s) => s.trim()).filter(Boolean);
}

function parseScore(value: string | number): number {
  if (typeof value === "string" && value.trim() === "") {
    throw new Error("score must be a number between 0 and 1");
  }
  const n = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(n) || n < 0 || n > 1) throw new Error("score must be a number between 0 and 1");
  return n;
}

/** Író eszközök. Csak a `writeEnabled()` kapu mögött regisztrálódnak (server.ts), így az élő
 *  VisionsTrust-katalógus felé sosem érhetők el. Minden argumentum string is lehet, mert a
 *  Compose lépcső `negotiation_plan`-je string-értékű. */
export function registerWriteTools(server: McpServer) {
  server.registerTool(
    "register_offering",
    {
      title: "Register a service offering (stub only)",
      description:
        "Új service offering bejegyzése a katalógus-stubba. Írás előtt a validátor ellenőrzi a " +
        "bejegyzést a ds4s:CatalogueEntry profil szerint (DS4Skills CAT-02/03/06); INVALID " +
        "bejegyzés nem íródik be, a hiba a provider-feedbackkel tér vissza.",
      inputSchema: {
        name: z.string().describe("Az ajánlat neve."),
        description: z.string().describe("Rövid leírás (kötelező, nem üres)."),
        location: z.string().optional().describe("Ország/régió kód, pl. HU, EU."),
        keywords: z.string().optional().describe("Kulcsszavak vesszővel elválasztva."),
        dataResources: z.string().optional().describe("DataResource azonosítók vesszővel elválasztva."),
      },
    },
    async ({ name, description, location, keywords, dataResources }) => {
      const doc = {
        name, description, location: location ?? "", keywords: splitList(keywords),
        dataResources: splitList(dataResources), policy: [], dataProtectionRegime: ["GDPR"],
        termsAndConditions: "", category: [], softwareResources: [],
      };
      const validation = await validateResource(doc, ENTRY_PROFILE);
      if (validation.overallStatus.startsWith("INVALID_")) {
        return errorResult({ error: "catalogue-entry-invalid", validation });
      }
      const created = await catalogFetch("/serviceofferings", undefined, { method: "POST", body: doc });
      return jsonResult({
        created,
        validation: { overallStatus: validation.overallStatus, feedback: validation.feedback ?? null },
      });
    },
  );

  server.registerTool(
    "patch_quality_score",
    {
      title: "Patch a data resource's quality score (stub only)",
      description: "A DataResource qualityScore mezőjének írása (0–1) a katalógus-stubba, időbélyeggel.",
      inputSchema: {
        resourceId: z.string().describe("DataResource azonosító."),
        score: z.union([z.string(), z.number()]).describe("0 és 1 közötti szám (string is lehet)."),
      },
    },
    async ({ resourceId, score }) => {
      const qualityScore = parseScore(score);
      const patched = await catalogFetch(`/dataresources/${encodeURIComponent(resourceId)}`, undefined, {
        method: "PATCH",
        body: { qualityScore, validatedAt: new Date().toISOString(), source: "agent" },
      });
      return jsonResult(patched);
    },
  );

  server.registerTool(
    "start_negotiation",
    {
      title: "Start a negotiation for an offering (stub only)",
      description:
        "Tárgyalás (exchange configuration) indítása egy ajánlatra egy consumer nevében; a provider " +
        "az ajánlatból oldódik fel. Eredmény: negotiationStatus=Requested.",
      inputSchema: {
        offeringId: z.string().describe("A provider ServiceOffering azonosítója."),
        consumerId: z.string().describe("A consumer participant azonosítója."),
        purpose: z.string().describe("A felhasználás célja (szabad szöveg)."),
      },
    },
    async ({ offeringId, consumerId, purpose }) => {
      const offering = await catalogFetch<{ providedBy?: string | { _id?: string } }>(
        `/serviceofferings/${encodeURIComponent(offeringId)}`,
      );
      const provider = typeof offering.providedBy === "string"
        ? offering.providedBy : offering.providedBy?._id ?? "";
      const body = { provider, consumer: consumerId, providerServiceOffering: offeringId,
        consumerServiceOffering: "", purpose };
      try {
        return jsonResult(await catalogFetch("/negotiation", undefined, { method: "POST", body }));
      } catch (err) {
        const msg = (err as Error).message;
        if (msg.includes("Catalog API 409")) {
          const idMatch = msg.match(/"_id":\s*"([^"]+)"/);
          return errorResult({ error: "negotiation-exists", _id: idMatch?.[1] ?? null, message: msg });
        }
        throw err;
      }
    },
  );
}
