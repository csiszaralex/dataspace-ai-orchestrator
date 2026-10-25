import type { ToolCall } from "@thesis/shared-types";
import { ms } from "../lib/format";

export function ToolCallList({ calls }: { calls: ToolCall[] }) {
  if (calls.length === 0) return null;
  return (
    <ul className="tool-calls" aria-label="Eszközhívások">
      {calls.map((t, i) => (
        <li key={i} className={t.is_error ? "is-error" : undefined}>
          <code>{t.name}</code> <span className="muted">{JSON.stringify(t.arguments)}</span>
          <span className="muted"> · {ms(t.duration_ms)}</span>
          <details><summary>eredmény</summary><pre>{t.result_preview}</pre></details>
        </li>
      ))}
    </ul>
  );
}
