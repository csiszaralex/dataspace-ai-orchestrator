"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { JobStatus, JobView, PipelineMode } from "@thesis/shared-types";
import { ApiError, getJob, startJob } from "./api";

const POLL_MS = 2000;
const MAX_FAILURES = 5;

export function useJob() {
  const [job, setJob] = useState<JobView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const jobId = useRef<string | null>(null);
  const startSeq = useRef(0);
  const failures = useRef(0);
  const lastStatus = useRef<JobStatus | null>(null);

  // Poll one specific job; a response that no longer belongs to the current job is ignored.
  const poll = useCallback(async (id: string | null) => {
    if (!id) return;
    try {
      const view = await getJob(id);
      if (jobId.current !== id) return;
      failures.current = 0;
      lastStatus.current = view.status;
      setError(null);
      setJob(view);
      if (view.status !== "running") setBusy(false);
    } catch (err) {
      if (jobId.current !== id) return;
      failures.current += 1;
      const transient = (lastStatus.current === null || lastStatus.current === "running") && failures.current < MAX_FAILURES;
      if (transient) return;
      setError(err instanceof ApiError ? err.message : String(err));
      setBusy(false);
    }
  }, []);

  const refresh = useCallback(() => poll(jobId.current), [poll]);

  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(refresh, POLL_MS);
    return () => clearInterval(timer);
  }, [busy, refresh]);

  const start = useCallback(async (message: string, execute: boolean, mode: PipelineMode = "4stage") => {
    const seq = ++startSeq.current;
    jobId.current = null;
    failures.current = 0;
    lastStatus.current = null;
    setError(null);
    setJob(null);
    setBusy(true);
    try {
      const accepted = await startJob(message, execute, mode);
      if (seq !== startSeq.current) return;
      jobId.current = accepted.job_id;
      await poll(accepted.job_id);
    } catch (err) {
      if (seq !== startSeq.current) return;
      setError(err instanceof ApiError ? err.message : String(err));
      setBusy(false);
    }
  }, [poll]);

  return { job, error, busy, start, refresh, setJob };
}
