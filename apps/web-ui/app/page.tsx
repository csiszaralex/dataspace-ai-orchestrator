"use client";

import { useEffect, useState } from "react";
import type { HealthInfo } from "@thesis/shared-types";
import { ChatPanel } from "../components/ChatPanel";
import { Timeline } from "../components/Timeline";
import { getHealth } from "../lib/api";
import { useJob } from "../lib/useJob";

export default function Page() {
  const { job, error, busy, start } = useJob();
  const [health, setHealth] = useState<HealthInfo | null>(null);
  useEffect(() => { getHealth().then(setHealth).catch(() => setHealth(null)); }, []);
  return (
    <main className="layout">
      <ChatPanel health={health} job={job} busy={busy} error={error} onStart={start} />
      <section className="timeline-panel">
        <h2>Idővonal</h2>
        <Timeline trace={job?.trace ?? { stages: [] }} />
      </section>
    </main>
  );
}
