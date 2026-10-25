import type { LlmCall } from "@thesis/shared-types";
import { ms } from "../lib/format";

export function LlmCallTable({ calls }: { calls: LlmCall[] }) {
  if (calls.length === 0) return null;
  return (
    <table className="mini" aria-label="LLM-hívások">
      <thead><tr><th>modell</th><th>be</th><th>ki</th><th>idő</th><th>stop</th></tr></thead>
      <tbody>
        {calls.map((c, i) => (
          <tr key={i}>
            <td>{c.model}{c.fallback_used ? " (fallback)" : ""}</td>
            <td>{c.input_tokens}</td><td>{c.output_tokens}</td><td>{ms(c.duration_ms)}</td><td>{c.stop_reason}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
