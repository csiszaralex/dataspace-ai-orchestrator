import { envMillis } from "./catalog-client.js";

/** A fogyasztói PDC-nek csak ezek a hosztnevek elfogadottak: az adatcsere eszközei sosem
 *  mutathatnak élő, idegen connectorra. */
const PDC_HOSTS = new Set(["consumer-pdc", "localhost", "127.0.0.1"]);
/** Olvasó hívások (csererekord, inbox) időkorlátja; a csere indítása a PDC_TIMEOUT_MS-t használja. */
const READ_TIMEOUT_MS = 10000;
/** A bejelentkezés és a csere indításának időkorlátja, ha a PDC_TIMEOUT_MS nincs megadva. */
const DEFAULT_PDC_TIMEOUT_MS = 45000;

function pdcTimeoutMs(): number { return envMillis("PDC_TIMEOUT_MS", DEFAULT_PDC_TIMEOUT_MS); }

/** A connector ezt az üzenetet adja, ha a policyk ellenőrzése elbukik (több helyen is, például az
 *  `exportDataService`, az `importDataService` és a `ProviderExportService` függvényben), és ez
 *  kerül a csererekord `error.message` mezőjébe. A csere ilyenkor is IMPORT_SUCCESS állapotban
 *  zárul, ezért a sikert sosem az állapotból olvassuk. */
export const POLICY_DENIED_MESSAGE = "The policies can't be verified";

export type PdcExchange = { _id: string; status: string; error?: { message?: string } };
export type InboxSummary = {
  dataExchangeId: string; receivedAt: string; contractUrl: string;
  recordCount: number | null; byteSize: number; sample: Record<string, unknown>[];
};
export type Verdict = "delivered" | "denied" | "failed" | "pending";

/** `unreachable`: nincs válasz (hálózat, időkorlát); `rejected`: a PDC hibával válaszolt. */
export class PdcError extends Error {
  constructor(readonly kind: "unreachable" | "rejected", message: string) {
    super(message);
    this.name = "PdcError";
  }
}

function pdcBase(): string { return (process.env.CONSUMER_PDC_URL ?? "").replace(/\/$/, ""); }
function inboxBase(): string { return (process.env.CONSUMER_INBOX_URL ?? "").replace(/\/$/, ""); }

export function pdcConfigured(): boolean {
  let hostOk = false;
  try { hostOk = PDC_HOSTS.has(new URL(process.env.CONSUMER_PDC_URL ?? "").hostname); } catch { /* érvénytelen URL */ }
  return hostOk
    && Boolean(process.env.CONSUMER_PDC_SERVICE_KEY)
    && Boolean(process.env.CONSUMER_PDC_SECRET_KEY)
    && Boolean(process.env.CONSUMER_INBOX_URL);
}

/** A kérés hibáit PdcError-rá fordítja; a hálózati hiba üzenete nem tartalmaz kérést vagy kulcsot. */
async function send(url: string, init: RequestInit, timeoutMs: number): Promise<Response> {
  try {
    return await fetch(url, { ...init, signal: AbortSignal.timeout(timeoutMs) });
  } catch (err) {
    const reason = err instanceof Error ? err.name : "error";
    throw new PdcError("unreachable", `no response from ${new URL(url).host}: ${reason}`);
  }
}

/** A connector minden válasza `{timestamp, code, content}` burkolóban érkezik. */
function contentOf(body: unknown): Record<string, unknown> {
  const content = (body as { content?: unknown } | null)?.content;
  return content !== null && typeof content === "object" ? (content as Record<string, unknown>) : {};
}

async function jsonBody(res: Response): Promise<unknown> {
  return res.json().catch(() => null);
}

async function login(): Promise<string> {
  const res = await send(`${pdcBase()}/login`, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify({
      serviceKey: process.env.CONSUMER_PDC_SERVICE_KEY, secretKey: process.env.CONSUMER_PDC_SECRET_KEY,
    }),
  }, pdcTimeoutMs());
  // A törzset szándékosan nem idézzük: a hibaüzenet nem hordozhat kulcsot vagy tokent.
  if (!res.ok) throw new PdcError("rejected", `PDC login answered HTTP ${res.status}`);
  const token = contentOf(await jsonBody(res)).token;
  if (typeof token !== "string" || token === "") throw new PdcError("rejected", "PDC login answered without a token");
  return token;
}

/** Bejelentkezik, elindítja a cserét a fogyasztói PDC-n, és visszaadja a csere azonosítóját.
 *  A PDC a hibás cserére is 200-zal válaszol, és akár a saját időkorlátjáig blokkol, ezért az
 *  eredményt a `getExchange` és az inbox mutatja meg, nem ez a hívás. */
export async function triggerExchange(
  x: { contract: string; purposeId: string; resourceId: string },
): Promise<string> {
  const token = await login();
  const res = await send(`${pdcBase()}/consumer/exchange`, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json", authorization: `Bearer ${token}` },
    body: JSON.stringify({ contract: x.contract, purposeId: x.purposeId, resourceId: x.resourceId }),
  }, pdcTimeoutMs());
  const content = contentOf(await jsonBody(res));
  if (!res.ok) {
    const message = typeof content.message === "string" ? content.message.slice(0, 200) : `HTTP ${res.status}`;
    throw new PdcError("rejected", message);
  }
  const id = (content.dataExchange as { _id?: unknown } | undefined)?._id;
  if (typeof id !== "string" || id === "") throw new PdcError("rejected", "PDC answered without a data exchange id");
  return id;
}

/** Az egyetlen csererekord (`GET /dataexchanges/:id`, nyilvános útvonal); ismeretlen azonosítóra `null`. */
export async function getExchange(id: string): Promise<PdcExchange | null> {
  const res = await send(`${pdcBase()}/dataexchanges/${encodeURIComponent(id)}`,
    { headers: { accept: "application/json" } }, READ_TIMEOUT_MS);
  if (res.status === 404) return null;
  if (!res.ok) throw new PdcError("rejected", `PDC answered HTTP ${res.status} for the data exchange`);
  const record = contentOf(await jsonBody(res));
  // Állapot nélküli válaszból nem lehet ítéletet mondani, ezért hiba, nem "failed" csere.
  if (typeof record.status !== "string") throw new PdcError("rejected", "PDC answered without a data exchange record");
  return record as unknown as PdcExchange;
}

/** Az inbox összegzése. Csak az `/inbox/{id}` útvonalat kérjük: a teljes törzs (`/inbox/{id}/body`)
 *  sosem halad át az MCP szerveren. */
export async function getInboxSummary(id: string): Promise<InboxSummary | null> {
  const res = await send(`${inboxBase()}/inbox/${encodeURIComponent(id)}`,
    { headers: { accept: "application/json" } }, READ_TIMEOUT_MS);
  if (res.status === 404) return null;
  if (!res.ok) throw new PdcError("rejected", `consumer inbox answered HTTP ${res.status}`);
  return (await res.json()) as InboxSummary;
}

/** A csere még folyamatban van: a connector PENDING, illetve EXPORT_SUCCESS állapotában
 *  (DataExchangeStatusEnum), vagy amíg a rekord még nem létezik. */
const PENDING_STATUSES = new Set(["PENDING", "EXPORT_SUCCESS"]);

/** Az ítélet egyetlen helye. A sikert nem az állapotból olvassuk: az elutasított csere is
 *  IMPORT_SUCCESS, csak `error` mezővel és `recordCount: null` inbox-bejegyzéssel. */
export function verdictOf(
  exchange: PdcExchange | null, inbox: InboxSummary | null,
): { verdict: Verdict; reason: string } {
  if (exchange === null || PENDING_STATUSES.has(exchange.status)) {
    return { verdict: "pending", reason: "the exchange has not finished yet" };
  }
  const message = exchange.error?.message;
  if (message === POLICY_DENIED_MESSAGE) {
    return { verdict: "denied", reason: "the policies of the contract do not permit this exchange" };
  }
  if (message) return { verdict: "failed", reason: message };
  if (inbox !== null && inbox.recordCount !== null && inbox.recordCount >= 1) {
    return { verdict: "delivered", reason: `${inbox.recordCount} record(s) arrived in the consumer inbox` };
  }
  return { verdict: "failed", reason: "the exchange ended without an error but no records arrived" };
}
