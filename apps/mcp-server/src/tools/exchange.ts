import { z } from "zod";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { catalogFetch, errorResult, jsonResult } from "../catalog-client.js";
import {
  PdcError, getExchange, getInboxSummary, triggerExchange, verdictOf,
} from "../pdc-client.js";

const DEFAULT_WAIT_SECONDS = 20;
const MAX_WAIT_SECONDS = 60;
const POLL_INTERVAL_MS = 2000;

type Negotiation = {
  negotiationStatus?: string;
  exchange?: { contract?: string; purposeId?: string; resourceId?: string } | null;
};

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/** Egy tárgyalás olvasása. Mindig regisztrálódik, mert csak olvas. */
export function registerNegotiationReadTool(server: McpServer) {
  server.registerTool(
    "get_negotiation",
    {
      title: "Get a negotiation",
      description:
        "Egy tárgyalás (exchange configuration) rekordja a katalógusból: negotiationStatus " +
        "(Requested, SignatureReady vagy Signed), a szerződés és az exchange mező. Az exchange csak " +
        "aláírás után töltődik ki.",
      inputSchema: { negotiationId: z.string().describe("A tárgyalás azonosítója.") },
    },
    async ({ negotiationId }) =>
      jsonResult(await catalogFetch(`/negotiation/${encodeURIComponent(negotiationId)}`)),
  );
}

/** Az adatcsere eszközei. A szerződést az ügynök sosem írja alá, az adat pedig sosem halad át az
 *  MCP szerveren: a csere a két PDC között megy, az eszközök csak az eredmény összegzését olvassák.
 *  A két eszköz külön kapu mögött van (server.ts), ezért külön is regisztrálhatók. */
export function registerExchangeTools(server: McpServer) {
  registerRequestExchangeTool(server);
  registerExchangeResultTool(server);
}

export function registerRequestExchangeTool(server: McpServer) {
  server.registerTool(
    "request_data_exchange",
    {
      title: "Request the data exchange of a signed negotiation (stub only)",
      description:
        "Elindítja az adatcserét a fogyasztói PDC-n egy ALÁÍRT tárgyalás (negotiationStatus=Signed) " +
        "szerződésével. A három URL (contract, purposeId, resourceId) a tárgyalás exchange mezőjéből " +
        "származik, változtatás nélkül. Eredmény: a csere azonosítója; a kimenetet a " +
        "get_exchange_result mutatja meg. Nem aláírt tárgyalásra negotiation-not-signed hibát ad.",
      inputSchema: { negotiationId: z.string().describe("Az aláírt tárgyalás azonosítója.") },
    },
    async ({ negotiationId }) => {
      const negotiation = await catalogFetch<Negotiation>(`/negotiation/${encodeURIComponent(negotiationId)}`);
      const x = negotiation.exchange;
      if (negotiation.negotiationStatus !== "Signed" || !x?.contract || !x.purposeId || !x.resourceId) {
        return errorResult({
          error: "negotiation-not-signed",
          message: `a tárgyalás állapota ${negotiation.negotiationStatus ?? "ismeretlen"}, az adatcseréhez Signed kell`,
        });
      }
      try {
        const dataExchangeId = await triggerExchange({
          contract: x.contract, purposeId: x.purposeId, resourceId: x.resourceId,
        });
        return jsonResult({ dataExchangeId, contract: x.contract });
      } catch (err) {
        if (err instanceof PdcError) return errorResult({ error: `pdc-${err.kind}`, message: err.message });
        throw err;
      }
    },
  );
}

export function registerExchangeResultTool(server: McpServer) {
  server.registerTool(
    "get_exchange_result",
    {
      title: "Get the result of a data exchange",
      description:
        "Egy adatcsere eredménye: verdict (delivered, denied, failed vagy pending), a PDC állapota, " +
        "az indoklás és az inbox összegzése (rekordszám, bájtméret, minta). Pending esetén legfeljebb " +
        "waitSeconds másodpercig, 2 másodpercenként újra olvas. A nyers adat nem jön vissza, csak a minta.",
      inputSchema: {
        dataExchangeId: z.string().describe("A request_data_exchange által adott csere-azonosító."),
        waitSeconds: z.number().optional().describe("Meddig várjon pending esetén (alap 20, 0 és 60 közé szorítva)."),
      },
    },
    async ({ dataExchangeId, waitSeconds }) => {
      const wait = Math.min(MAX_WAIT_SECONDS, Math.max(0, Number.isFinite(waitSeconds) ? waitSeconds! : DEFAULT_WAIT_SECONDS));
      const deadline = Date.now() + wait * 1000;
      try {
        for (;;) {
          const [exchange, inbox] = await Promise.all([getExchange(dataExchangeId), getInboxSummary(dataExchangeId)]);
          const { verdict, reason } = verdictOf(exchange, inbox);
          const remaining = deadline - Date.now();
          if (verdict !== "pending" || remaining <= 0) {
            return jsonResult({
              verdict, pdcStatus: exchange?.status ?? null, reason,
              recordCount: inbox?.recordCount ?? null, byteSize: inbox?.byteSize ?? null, sample: inbox?.sample ?? [],
            });
          }
          await sleep(Math.min(POLL_INTERVAL_MS, remaining));
        }
      } catch (err) {
        if (err instanceof PdcError) return errorResult({ error: `pdc-${err.kind}`, message: err.message });
        throw err;
      }
    },
  );
}
