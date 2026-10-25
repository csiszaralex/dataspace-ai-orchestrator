"use client";

import { useState } from "react";
import { Notice } from "./Notice";
import type { HealthInfo, JobView, PipelineMode } from "@thesis/shared-types";

type Props = {
  health: HealthInfo | null;
  job: JobView | null;
  busy: boolean;
  error: string | null;
  onStart: (message: string, execute: boolean, mode: PipelineMode) => void;
};

const EXAMPLE = "Egy vállalati képzési (L&D) csapat anonimizált tanulási rekordokat keres EU-s oktatási " +
  "adatszolgáltatótól, hogy belső upskilling irányítópultot építsen belőle, kereskedelmi felhasználás nélkül. " +
  "Javasolj szolgáltatási láncot az adatforrástól a felhasználóig.";

export function ChatPanel({ health, job, busy, error, onStart }: Props) {
  const [message, setMessage] = useState(EXAMPLE);
  const [execute, setExecute] = useState(false);
  const [mode, setMode] = useState<PipelineMode>("4stage");
  const canExecute = health?.execute_allowed === true;
  return (
    <section className="chat">
      <form onSubmit={(e) => { e.preventDefault(); if (message.trim() && !busy) onStart(message, execute && canExecute && mode === "4stage", mode); }}>
        <textarea value={message} onChange={(e) => setMessage(e.target.value)} rows={6} disabled={busy} aria-label="Kérés" />
        <fieldset className="mode" disabled={busy}>
          <legend className="muted">Mód</legend>
          <label><input type="radio" name="mode" checked={mode === "4stage"} onChange={() => setMode("4stage")} /> 4 lépcsős mediátor</label>
          <label><input type="radio" name="mode" checked={mode === "single-shot"} onChange={() => setMode("single-shot")} /> egylövetű ágens (összehasonlítás)</label>
        </fieldset>
        <label className={canExecute ? undefined : "muted"}>
          <input type="checkbox" checked={execute && mode === "4stage"} disabled={!canExecute || busy || mode === "single-shot"} onChange={(e) => setExecute(e.target.checked)} />
          {" "}végrehajtás engedélyezése {canExecute ? "" : health === null ? "(az orchestrator nem elérhető)" : "(a backend tiltja: PIPELINE_EXECUTE_ALLOWED=false)"}
        </label>
        <button type="submit" disabled={busy || !message.trim()}>{busy ? "Fut…" : "Indítás"}</button>
      </form>
      {error && (
        <Notice kind="error">
          {error.startsWith("execution is disabled")
            ? "A backend tiltja a végrehajtást (PIPELINE_EXECUTE_ALLOWED=false vagy nem stub-katalógus)."
            : error}
        </Notice>
      )}
      {job && (
        <p className={job.status === "error" ? "error" : "muted"}>
          job <code>{job.job_id}</code> · {job.status}{job.finished_at ? ` · kész: ${job.finished_at}` : ""}
        </p>
      )}
      {job?.response?.reply && <pre className="reply">{job.response.reply}</pre>}
    </section>
  );
}
