import type { CandidatePool, ChainProposal, ChainSchema, ExecutionResult, ScoredCandidates, StageRecord } from "@thesis/shared-types";
import { CandidateTable } from "./CandidateTable";
import { ChainView } from "./ChainView";
import { ExecutionResults } from "./ExecutionResults";

export function StageOutput({ record }: { record: StageRecord }) {
  const out = record.output;
  if (!out) return null;
  switch (record.name) {
    case "decompose": {
      const schema = out as unknown as ChainSchema;
      return (
        <div>
          <ul>{schema.layers.map((l) => <li key={l.role}><strong>{l.role}</strong>: {l.description} <span className="muted">[{l.required_capabilities.join(", ")}]</span></li>)}</ul>
          <p className="muted">policy: {JSON.stringify(schema.policy)}</p>
        </div>
      );
    }
    case "search": {
      const pool = out as unknown as CandidatePool;
      return (
        <div>
          {Object.entries(pool.by_layer).map(([layer, cands]) => (
            <div key={layer}><strong>{layer}</strong> ({cands.length})
              <ul>{cands.map((c) => <li key={c.id}>{c.name} <span className="muted">{c.kind} — {c.summary}</span></li>)}</ul>
            </div>
          ))}
        </div>
      );
    }
    case "policy":
      return <CandidateTable items={(out as unknown as ScoredCandidates).items} />;
    case "compose":
      return <ChainView proposal={out as unknown as ChainProposal} />;
    case "execute": {
      const results = (out as unknown as { results?: ExecutionResult[] }).results ?? [];
      return <ExecutionResults results={results} />;
    }
    default:
      return <pre>{JSON.stringify(out, null, 2)}</pre>;
  }
}
