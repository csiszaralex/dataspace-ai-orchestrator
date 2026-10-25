import type { ScoredCandidate } from "@thesis/shared-types";
import { validationTone } from "../lib/format";
import { Badge } from "./Badge";

export function CandidateTable({ items }: { items: ScoredCandidate[] }) {
  return (
    <table className="candidates" aria-label="Jelöltek">
      <thead>
        <tr><th>réteg</th><th>jelölt</th><th>szabályok</th><th>validátor</th><th>pont</th><th>indoklás</th></tr>
      </thead>
      <tbody>
        {items.map((s) => (
          <tr key={`${s.layer_role}:${s.candidate.id}`} className={s.excluded ? "excluded" : undefined}>
            <td>{s.layer_role}</td>
            <td>{s.candidate.name}<br /><span className="muted">{s.candidate.kind} · {s.candidate.id}</span></td>
            <td>
              {s.rule_results.map((r) => (
                <Badge key={r.rule} tone={r.passed ? "ok" : r.severity === "hard" ? "bad" : "warn"} title={r.detail}>{r.rule}</Badge>
              ))}
            </td>
            <td>
              {s.validation ? (
                <Badge tone={validationTone(s.validation.overall_status)} title={s.validation.feedback_summary}>
                  {s.validation.overall_status}
                </Badge>
              ) : <span className="muted">–</span>}
            </td>
            <td>{s.excluded ? <Badge tone="bad">kizárva</Badge> : s.score.toFixed(2)}</td>
            <td>{s.rationale}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
