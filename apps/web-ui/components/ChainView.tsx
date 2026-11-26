import type { ChainProposal } from "@thesis/shared-types";
import { Notice } from "./Notice";

export function ChainView({ proposal }: { proposal: ChainProposal }) {
  return (
    <div className="chain">
      {proposal.chain.length > 0 ? (
        <>
          <ol className="chain-links">
            {proposal.chain.map((l) => (
              <li key={`${l.layer_role}:${l.candidate_id}`}><strong>{l.layer_role}</strong>: {l.name} <span className="muted">— {l.why}</span></li>
            ))}
          </ol>
          <p>{proposal.justification}</p>
        </>
      ) : (
        <Notice kind="warn">Nincs a feltételeknek megfelelő adatforrás.</Notice>
      )}
      {proposal.negotiation_plan.length > 0 && (
        <>
          <h4>Tervezett lépések (nem hajtódtak végre)</h4>
          <ul className="plan">
            {proposal.negotiation_plan.map((w, i) => (
              <li key={i}><code>{w.tool}</code> <span className="muted">{JSON.stringify(w.arguments)}</span></li>
            ))}
          </ul>
        </>
      )}
      {proposal.rejected.length > 0 && (
        <>
          <h4>Elutasítva</h4>
          <ul className="rejected">
            {proposal.rejected.map((r) => <li key={r.candidate_id}>{r.name} <span className="muted">— {r.reason}</span></li>)}
          </ul>
        </>
      )}
    </div>
  );
}
