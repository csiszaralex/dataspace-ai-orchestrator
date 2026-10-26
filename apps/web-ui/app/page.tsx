"use client";

import { useEffect, useState } from "react";
import type { HealthInfo } from "@thesis/shared-types";
import { Header } from "../components/Header";
import { ChatPanel } from "../components/ChatPanel";
import { ProposalPanel } from "../components/ProposalPanel";
import { Timeline } from "../components/Timeline";
import { getHealth } from "../lib/api";
import { isExecuted, lastExecuteError } from "../lib/format";
import { useJob } from "../lib/useJob";

export default function Page() {
  const { job, error, busy, start, execute } = useJob();
  const [health, setHealth] = useState<HealthInfo | null>(null);
  useEffect(() => { getHealth().then(setHealth).catch(() => setHealth(null)); }, []);
  return (
    <>
    <Header health={health} />
    <main className="layout">
      <ChatPanel health={health} job={job} busy={busy} error={error} onStart={start} />
      <section className="timeline-panel">
        <h2>Idővonal</h2>
        <Timeline trace={job?.trace ?? { stages: [] }} />
        {job?.response?.proposal && (
          <ProposalPanel
            key={job.job_id}
            proposal={job.response.proposal}
            mandate={health?.mandate}
            executeAllowed={health?.execute_allowed === true}
            executed={isExecuted(job)}
            lastExecuteError={lastExecuteError(job)}
            busy={busy}
            onExecute={execute}
          />
        )}
      </section>
    </main>
    </>
  );
}
