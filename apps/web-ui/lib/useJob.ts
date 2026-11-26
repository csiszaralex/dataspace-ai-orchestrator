"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { JobStatus, JobView, PipelineMode } from "@thesis/shared-types";
import {
  ApiError, declineJob, executeJob, getJob, refreshExchange as refreshExchangeCall, requestExchange, signJob, startJob,
} from "./api";

const POLL_MS = 2000;
const MAX_FAILURES = 5;

export function useJob() {
  const [job, setJob] = useState<JobView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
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
    // Poll while the job runs (or while start() waits for its first view); never during execute().
    if (!busy || (job !== null && job.status !== "running")) return;
    const timer = setInterval(refresh, POLL_MS);
    return () => clearInterval(timer);
  }, [busy, job, refresh]);

  const start = useCallback(async (message: string, execute: boolean, mode: PipelineMode = "4stage") => {
    const seq = ++startSeq.current;
    jobId.current = null;
    failures.current = 0;
    lastStatus.current = null;
    setError(null);
    setActionError(null);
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

  // A 502 from the backend still carries the JobView (failed execute stage), so it replaces `job` too.
  const execute = useCallback(async (steps: number[]) => {
    const id = jobId.current;
    if (!id) return;
    setError(null);
    setBusy(true);
    try {
      const view = await executeJob(id, steps);
      if (jobId.current !== id) return;
      lastStatus.current = view.status;
      setJob(view);
      setBusy(false);
    } catch (err) {
      if (jobId.current !== id) return;
      setError(err instanceof ApiError ? err.message : String(err));
      setBusy(false);
    }
  }, []);

  // Sign, decline and exchange actions: like execute(), but their error is kept apart (`actionError`) for the contract panel.
  const runAction = useCallback(async (call: (id: string) => Promise<JobView>) => {
    const id = jobId.current;
    if (!id) return;
    setActionError(null);
    setBusy(true);
    try {
      const view = await call(id);
      if (jobId.current !== id) return;
      lastStatus.current = view.status;
      setJob(view);
      setBusy(false);
    } catch (err) {
      if (jobId.current !== id) return;
      setActionError(err instanceof ApiError ? err.message : String(err));
      setBusy(false);
    }
  }, []);

  const sign = useCallback(() => runAction(signJob), [runAction]);
  const decline = useCallback(() => runAction(declineJob), [runAction]);
  const exchange = useCallback(() => runAction(requestExchange), [runAction]);
  const refreshExchange = useCallback(
    (dataExchangeId: string) => runAction((id) => refreshExchangeCall(id, dataExchangeId)), [runAction]);

  return { job, error, actionError, busy, start, execute, sign, decline, exchange, refreshExchange, refresh, setJob };
}
