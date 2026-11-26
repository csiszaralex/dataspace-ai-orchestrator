import type { ExchangeResult, ExchangeVerdict } from "@thesis/shared-types";
import { formatBytes, type Tone } from "../lib/format";
import { Badge } from "./Badge";

type Props = {
  exchanges: ExchangeResult[];
  busy: boolean;
  onRefresh: (dataExchangeId: string) => void;
};

// "denied" is the provider's PDC refusing; "blocked" is the agent's own mandate refusing before anything was sent.
const VERDICTS: Record<ExchangeVerdict, { label: string; tone: Tone }> = {
  delivered: { label: "átadva", tone: "ok" },
  denied: { label: "elutasítva (szolgáltató PDC)", tone: "bad" },
  blocked: { label: "megtagadva (mandátum)", tone: "warn" },
  failed: { label: "sikertelen", tone: "bad" },
  pending: { label: "folyamatban", tone: "info" },
};

export function ExchangePanel({ exchanges, busy, onRefresh }: Props) {
  return (
    <section className="exchange">
      <h2>Adatcsere</h2>
      {exchanges.map((e, i) => {
        const verdict = VERDICTS[e.verdict];
        const facts = [
          e.record_count !== null ? `${e.record_count} rekord` : null,
          e.byte_size !== null ? formatBytes(e.byte_size) : null,
          e.pdc_status ? `PDC: ${e.pdc_status}` : null,
        ].filter((fact): fact is string => fact !== null);
        return (
          <div className="exchange-row" key={e.data_exchange_id ?? `${e.requested_at}-${i}`}>
            <p>
              <Badge tone={verdict.tone}>{verdict.label}</Badge> {facts.join(" · ")}
            </p>
            {e.reason && <p className="muted">{e.reason}</p>}
            {e.sample.length > 0 && (
              <ul className="sample">
                {e.sample.map((row, j) => (
                  <li key={j}><code>{Object.values(row).map((v) => (typeof v === "string" ? v : JSON.stringify(v))).join(" · ")}</code></li>
                ))}
              </ul>
            )}
            {e.verdict === "pending" && e.data_exchange_id && (
              <button type="button" disabled={busy} onClick={() => onRefresh(e.data_exchange_id as string)}>Frissítés</button>
            )}
          </div>
        );
      })}
    </section>
  );
}
