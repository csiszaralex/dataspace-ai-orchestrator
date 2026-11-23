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
        "Új service offering bejegyzése a katalógus-stubba: a komponált lánc ajánlata, amely a " +
        "basedOnOfferingId ajánlat policy/category/location értékeit örökli. Írás előtt a validátor " +
        "ellenőrzi a bejegyzést a ds4s:CatalogueEntry profil szerint (DS4Skills CAT-02/03/06); " +
        "INVALID bejegyzés nem íródik be, a hiba a provider-feedbackkel tér vissza.",
      inputSchema: {
        name: z.string().describe("Az ajánlat neve."),
        description: z.string().describe("Rövid leírás (kötelező, nem üres)."),
        basedOnOfferingId: z.string().describe("A választott data_source ajánlat azonosítója; ebből öröklődik a policy/category/location."),
        location: z.string().optional().describe("Ország/régió kód, pl. HU, EU."),
        keywords: z.string().optional().describe("Kulcsszavak vesszővel elválasztva."),
        dataResources: z.string().optional().describe("DataResource azonosítók vesszővel elválasztva."),
      },
    },
    async ({ name, description, basedOnOfferingId, location, keywords, dataResources }) => {
      const base = await catalogFetch<{
        location?: string; keywords?: string[]; category?: unknown[]; policy?: unknown[];
        dataProtectionRegime?: string[]; termsAndConditions?: string; dataResources?: unknown[];
        providedBy?: string | { _id?: string };
      }>(`/serviceofferings/${encodeURIComponent(basedOnOfferingId)}`);
      const providedBy = typeof base.providedBy === "string" ? base.providedBy : base.providedBy?._id ?? "";
      const doc = {
        name, description, location: location ?? base.location,
        ...(providedBy ? { providedBy } : {}),
        keywords: keywords ? splitList(keywords) : (base.keywords ?? []),
        category: base.category ?? [], policy: base.policy ?? [],
        dataProtectionRegime: base.dataProtectionRegime ?? ["GDPR"],
        termsAndConditions: base.termsAndConditions ?? "",
        dataResources: dataResources ? splitList(dataResources) : (base.dataResources ?? []),
        softwareResources: [],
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
      description: "A DataResource agentQualityScore mezőjének írása (0–1) a katalógus-stubba, időbélyeggel; a validátor qualityScore/qualityDeclaration mezőit nem írja felül.",
      inputSchema: {
        resourceId: z.string().describe("DataResource azonosító."),
        score: z.union([z.string(), z.number()]).describe("0 és 1 közötti szám (string is lehet)."),
      },
    },
    async ({ resourceId, score }) => {
      const agentQualityScore = parseScore(score);
      const patched = await catalogFetch(`/dataresources/${encodeURIComponent(resourceId)}`, undefined, {
        method: "PATCH",
        body: { agentQualityScore, agentScoredAt: new Date().toISOString(), agentScoreSource: "agent" },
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
        "az ajánlatból oldódik fel. Csereképes ajánlatnál az eredmény negotiationStatus=SignatureReady " +
        "(a szerződés aláírásra kész), egyébként Requested. A consumerOfferingId a consumer saját " +
        "ajánlata (a cserében ez a purpose); ha hiányzik vagy üres, a consumer egyetlen szoftvererőforrásos " +
        "ajánlata kerül be, több vagy nulla találatnál üres. Ha ugyanerre már van nyitott tárgyalás, " +
        "azt adja vissza reused: true jelzéssel.",
      inputSchema: {
        offeringId: z.string().describe("A provider ServiceOffering azonosítója."),
        consumerId: z.string().describe("A consumer participant azonosítója."),
        purpose: z.string().describe("A felhasználás célja (szabad szöveg)."),
        consumerOfferingId: z.string().optional().describe("A consumer ServiceOffering azonosítója (opcionális)."),
      },
    },
    async ({ offeringId, consumerId, purpose, consumerOfferingId }) => {
      const offering = await catalogFetch<{ providedBy?: string | { _id?: string } }>(
        `/serviceofferings/${encodeURIComponent(offeringId)}`,
      );
      const provider = typeof offering.providedBy === "string"
        ? offering.providedBy : offering.providedBy?._id ?? "";
      const body = { provider, consumer: consumerId, providerServiceOffering: offeringId,
        consumerServiceOffering: consumerOfferingId?.trim() || await soleSoftwareOffering(consumerId), purpose };
      try {
        return jsonResult(await catalogFetch("/negotiation", undefined, { method: "POST", body }));
      } catch (err) {
        const msg = (err as Error).message;
        if (msg.includes("Catalog API 409")) {
          const existingId = msg.match(/"_id":\s*"([^"]+)"/)?.[1];
          if (existingId) {
            const record = await catalogFetch<Record<string, unknown>>(`/negotiation/${encodeURIComponent(existingId)}`);
            return jsonResult({ ...record, reused: true });
          }
        }
        throw err;
      }
    },
  );
}

/** A consumer egyetlen szoftvererőforrásos ajánlatának azonosítója; ha nincs vagy több van, üres. */
async function soleSoftwareOffering(consumerId: string): Promise<string> {
  const offerings = await catalogFetch<{ _id: string; softwareResources?: unknown[] }[]>(
    `/serviceofferings/participant/${encodeURIComponent(consumerId)}`,
  );
  const withSoftware = offerings.filter((o) => (o.softwareResources ?? []).length > 0);
  return withSoftware.length === 1 ? withSoftware[0]._id : "";
}
