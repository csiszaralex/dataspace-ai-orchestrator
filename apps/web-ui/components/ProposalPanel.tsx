"use client";

import { useState } from "react";
import type { ChainProposal, MandateSummary } from "@thesis/shared-types";
import { Badge } from "./Badge";
import { ChainView } from "./ChainView";
import { Notice } from "./Notice";

type Props = {
  proposal: ChainProposal;
  mandate: MandateSummary | null | undefined;
  executeAllowed: boolean;
  executed: boolean;
  lastExecuteError?: string | null;
  busy: boolean;
  onExecute: (approvedSteps: number[]) => void;
};

export function ProposalPanel({ proposal, mandate, executeAllowed, executed, lastExecuteError = null, busy, onExecute }: Props) {
  const [ticked, setTicked] = useState<boolean[]>(() => proposal.negotiation_plan.map(() => false));
  const approval = mandate?.requiresHumanApproval !== false;
  return (
    <section className="proposal">
      <header>
        <h2>Javasolt lánc</h2>
        <Badge tone="info" title="DS4Skills AI-09: a felhasználót tájékoztatni kell, ha AI járult hozzá a kimenethez">AI-generált javaslat</Badge>
        <Badge tone="warn" title="DS4Skills CAT-07: bizonytalan / tanácsadó kimenet jelölése">Tanácsadó jellegű</Badge>
      </header>
      <ChainView proposal={proposal} />
      <h3>Magyarázat</h3>
      <p className="muted">
        A lánc a Policy-lépcső szabály-eredményeiből és a validátor verdiktjeiből épül (DS4Skills AI-10:
        cél, bemenetek, a kimenet jelentése és korlátai az idővonalon lépcsőnként követhetők).
      </p>
      {proposal.negotiation_plan.length > 0 && !executed && (
        <form onSubmit={(e) => { e.preventDefault(); onExecute(ticked.flatMap((t, i) => (t ? [i] : []))); }}>
          <h3>Végrehajtás</h3>
          {lastExecuteError && (
            <Notice kind="error">A végrehajtás sikertelen: {lastExecuteError} — javítás után újra jóváhagyható.</Notice>
          )}
          {approval && (
            <Notice kind="info">
              Emberi jóváhagyás szükséges (DS4Skills UC-16): az ágens javasol, nem hajt végre.
              {!mandate?.error && (<>{" "}Mandátum:{" "}
                <code>{mandate?.mandateId ?? "ismeretlen"}</code> v{mandate?.version ?? "?"} · {mandate?.status ?? "?"} ·
                max {mandate?.maxWritesPerRun ?? "?"} írás/futás</>)}
            </Notice>
          )}
          {mandate?.error && <Notice kind="warn">Mandátum nem olvasható: {mandate.error}</Notice>}
          <ul className="approve">
            {proposal.negotiation_plan.map((w, i) => (
              <li key={i}>
                <label>
                  <input type="checkbox" checked={ticked[i]} disabled={!executeAllowed || busy}
                    onChange={(e) => setTicked((t) => t.map((v, j) => (j === i ? e.target.checked : v)))} />
                  {" "}<code>{w.tool}</code> <span className="muted">{JSON.stringify(w.arguments)}</span>
                </label>
              </li>
            ))}
          </ul>
          <button type="submit" disabled={!executeAllowed || busy || !ticked.some(Boolean)}>
            Jóváhagyott lépések végrehajtása
          </button>
          {!executeAllowed && (
            <Notice kind="warn">A végrehajtás tiltva (PIPELINE_EXECUTE_ALLOWED=false) vagy az író eszközök nem elérhetők — csak stub-katalógus mellett engedélyezett.</Notice>
          )}
        </form>
      )}
      {executed && <Notice kind="info">A jóváhagyott lépések végrehajtása megtörtént — az eredmények az idővonal 5. lépcsőjében.</Notice>}
    </section>
  );
}
