import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Header } from "../components/Header";

describe("Header", () => {
  it("shows the connection and execution state as chips", () => {
    render(<Header health={{ status: "ok", execute_allowed: true, mandate: { mandateId: "m", status: "active", requiresHumanApproval: true } }} />);
    expect(screen.getByText(/orchestrator: elérhető/i)).toBeInTheDocument();
    expect(screen.getByText(/végrehajtás: engedélyezett/i)).toBeInTheDocument();
    expect(screen.getByText(/mandátum: active/i)).toBeInTheDocument();
  });
  it("degrades when the orchestrator is unreachable", () => {
    render(<Header health={null} />);
    expect(screen.getByText(/orchestrator: nem elérhető/i)).toBeInTheDocument();
    expect(screen.getByText(/végrehajtás: tiltva/i)).toBeInTheDocument();
  });
});
