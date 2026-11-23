import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ChainProposal, ExecutionResult } from "@thesis/shared-types";
import { ExecutionResults } from "../components/ExecutionResults";
import { ProposalPanel } from "../components/ProposalPanel";

const PROPOSAL: ChainProposal = {
  chain: [{ layer_role: "data_source", candidate_id: "o1", name: "BME kurzusjegyek", why: "valid" }],
  justification: "EU-s, anonimizált lánc.",
  negotiation_plan: [
    { tool: "start_negotiation", arguments: { offeringId: "o1", consumerId: "c1", purpose: "L&D" } },
    { tool: "patch_quality_score", arguments: { resourceId: "dr1", score: "0.7" } },
  ],
  rejected: [{ candidate_id: "o4", name: "Legacy export", reason: "validator: INVALID_MISSING_REQUIRED" }],
};
const MANDATE = { mandateId: "thesis-orchestrator-mandate-2026-11", version: "1.1", status: "active", requiresHumanApproval: true, maxWritesPerRun: 6 };

describe("ProposalPanel", () => {
  it("labels the proposal as AI-generated and advisory, and explains it", () => {
    render(<ProposalPanel proposal={PROPOSAL} mandate={MANDATE} executeAllowed={false} executed={false} busy={false} onExecute={() => {}} />);
    expect(screen.getByText(/AI-generált javaslat/)).toBeInTheDocument();
    expect(screen.getByText(/Tanácsadó jellegű/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Magyarázat/ })).toBeInTheDocument();
    expect(screen.getByText(/EU-s, anonimizált lánc/)).toBeInTheDocument();
    expect(screen.getByText(/Emberi jóváhagyás szükséges/)).toBeInTheDocument();
    expect(screen.getByText(/thesis-orchestrator-mandate-2026-11/)).toBeInTheDocument();
  });

  it("disables execution when the backend forbids it, and explains why", () => {
    render(<ProposalPanel proposal={PROPOSAL} mandate={MANDATE} executeAllowed={false} executed={false} busy={false} onExecute={() => {}} />);
    const button = screen.getByRole("button", { name: /végrehajtása/i });
    expect(button).toBeDisabled();
    expect(screen.getByText(/PIPELINE_EXECUTE_ALLOWED/)).toBeInTheDocument();
  });

  it("sends only the ticked steps", () => {
    const onExecute = vi.fn();
    render(<ProposalPanel proposal={PROPOSAL} mandate={MANDATE} executeAllowed={true} executed={false} busy={false} onExecute={onExecute} />);
    const boxes = screen.getAllByRole("checkbox");
    expect(boxes).toHaveLength(2);
    fireEvent.click(boxes[0]);
    fireEvent.click(screen.getByRole("button", { name: /végrehajtása/i }));
    expect(onExecute).toHaveBeenCalledWith([0]);
  });

  it("hides the form once executed and renders results", () => {
    const results: ExecutionResult[] = [
      { step: 0, tool: "start_negotiation", arguments: {}, status: "done", detail: "{\"negotiationStatus\": \"Requested\"}" },
      { step: 1, tool: "patch_quality_score", arguments: {}, status: "denied", detail: "action patch_quality_score is not in allowedActions" },
    ];
    render(<>
      <ProposalPanel proposal={PROPOSAL} mandate={MANDATE} executeAllowed={true} executed={true} busy={false} onExecute={() => {}} />
      <ExecutionResults results={results} />
    </>);
    expect(screen.queryByRole("button", { name: /végrehajtása/i })).toBeNull();
    expect(screen.getByText("done")).toBeInTheDocument();
    expect(screen.getByText("denied")).toBeInTheDocument();
    expect(screen.getByText(/not in allowedActions/)).toBeInTheDocument();
  });
});
