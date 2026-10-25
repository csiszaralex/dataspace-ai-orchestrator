import type { ExecutionResult } from "@thesis/shared-types";
import type { Tone } from "../lib/format";
import { Badge } from "./Badge";

const TONE: Record<ExecutionResult["status"], Tone> = { done: "ok", denied: "warn", error: "bad", skipped: "muted" };

export function ExecutionResults({ results }: { results: ExecutionResult[] }) {
  if (results.length === 0) return null;
  return (
    <ol className="execution" aria-label="Végrehajtás">
      {results.map((r) => (
        <li key={r.step}>
          <Badge tone={TONE[r.status]}>{r.status}</Badge> <code>{r.tool}</code>
          <span className="muted"> {JSON.stringify(r.arguments)}</span>
          <div className="detail">{r.detail}</div>
        </li>
      ))}
    </ol>
  );
}
