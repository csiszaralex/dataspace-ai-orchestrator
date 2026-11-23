import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { StageRecord, StageTrace } from "@thesis/shared-types";
import { Timeline } from "../components/Timeline";
import trace from "./fixtures/trace.json";

const TRACE = trace as StageTrace;

describe("Timeline", () => {
  it("renders every stage with its Hungarian label, status and duration", () => {
    render(<Timeline trace={TRACE} />);
    for (const label of ["1. Lebontás", "2. Keresés", "3. Szabályok és validálás", "4. Lánc-javaslat"]) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
    expect(screen.getAllByText("ok")).toHaveLength(4);
    expect(screen.getByText("61.0 s")).toBeInTheDocument();
  });

  it("shows tool calls, LLM calls and the policy candidate table", () => {
    render(<Timeline trace={TRACE} />);
    const search = screen.getByTestId("stage-search");
    expect(within(search).getByText("search_catalog")).toBeInTheDocument();
    expect(within(search).getByText("claude-opus-5-5")).toBeInTheDocument();
    const policy = screen.getByTestId("stage-policy");
    const table = within(policy).getByRole("table", { name: /jelöltek/i });
    expect(within(table).getByText("BME kurzusjegyek (anonimizált)")).toBeInTheDocument();
    expect(within(table).getByText("VALID")).toBeInTheDocument();
    expect(within(table).getByText("catalogue_entry")).toBeInTheDocument();
    expect(within(table).getByText("0.90")).toBeInTheDocument();
  });

  it("renders the proposed chain and planned writes from the compose output", () => {
    render(<Timeline trace={TRACE} />);
    const compose = screen.getByTestId("stage-compose");
    expect(within(compose).getByText(/A lánc EU-s és anonimizált/)).toBeInTheDocument();
    expect(within(compose).getByText("start_negotiation")).toBeInTheDocument();
    expect(within(compose).getAllByRole("listitem").length).toBeGreaterThanOrEqual(3);
  });

  it("marks a failed stage with its error and a running stage with a spinner", () => {
    const failed: StageRecord = { ...TRACE.stages[0], status: "error", error: "LlmError: refused", output: null };
    const running: StageRecord = { ...TRACE.stages[1], status: "running", output: null, duration_ms: 0 };
    render(<Timeline trace={{ stages: [failed, running] }} />);
    expect(screen.getByText("LlmError: refused")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/fut/i);
  });
});
