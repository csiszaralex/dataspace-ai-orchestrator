import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ExchangeResult } from "@thesis/shared-types";
import { ExchangePanel } from "../components/ExchangePanel";

const base: ExchangeResult = {
  requested_at: "2026-11-23T10:00:00Z", data_exchange_id: null, verdict: "failed", pdc_status: "", reason: "",
  record_count: null, byte_size: null, sample: [],
};
const DENIED: ExchangeResult = { ...base, data_exchange_id: "de1", verdict: "denied", pdc_status: "Denied", reason: "The policies can't be verified" };
const DELIVERED: ExchangeResult = {
  ...base, data_exchange_id: "de2", verdict: "delivered", pdc_status: "Completed", record_count: 1492, byte_size: 48213,
  sample: [{ courseCode: "A1", courseName: "Algebra" }, { courseCode: "B2", courseName: "Biology" }, { courseCode: "C3", courseName: "Chemistry" }],
};
const PENDING: ExchangeResult = { ...base, data_exchange_id: "de3", verdict: "pending", pdc_status: "InProgress" };
const BLOCKED: ExchangeResult = { ...base, verdict: "blocked", reason: "transfer_data is prohibited by the mandate" };

describe("ExchangePanel", () => {
  it("shows a denied exchange as the provider PDC's refusal, with the reason and no sample", () => {
    render(<ExchangePanel exchanges={[DENIED]} busy={false} onRefresh={() => {}} />);
    expect(screen.getByText("elutasítva (szolgáltató PDC)")).toBeInTheDocument();
    expect(screen.getByText(/The policies can't be verified/)).toBeInTheDocument();
    expect(screen.getByText(/PDC: Denied/)).toBeInTheDocument();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
    expect(screen.queryByRole("button", { name: "Frissítés" })).toBeNull();
  });

  it("joins only the facts it has, without a leading separator", () => {
    const stub: ExchangeResult = { ...DENIED, pdc_status: "IMPORT_SUCCESS", byte_size: 51 };
    const { container } = render(<ExchangePanel exchanges={[stub, DELIVERED]} busy={false} onRefresh={() => {}} />);
    const lines = [...container.querySelectorAll(".exchange-row > p:first-child")].map((p) => p.textContent);
    expect(lines).toEqual([
      "elutasítva (szolgáltató PDC) 51 B · PDC: IMPORT_SUCCESS",
      "átadva 1492 rekord · 47.1 KB · PDC: Completed",
    ]);
  });

  it("shows a delivered exchange with the record count, size and every sample row", () => {
    render(<ExchangePanel exchanges={[DELIVERED]} busy={false} onRefresh={() => {}} />);
    expect(screen.getByText("átadva")).toBeInTheDocument();
    expect(screen.getByText(/1492/)).toBeInTheDocument();
    expect(screen.getByText(/47\.1 KB/)).toBeInTheDocument();
    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent("A1");
    expect(rows[0]).toHaveTextContent("Algebra");
  });

  it("labels a blocked exchange as the mandate's refusal, distinct from a PDC denial", () => {
    render(<ExchangePanel exchanges={[BLOCKED]} busy={false} onRefresh={() => {}} />);
    expect(screen.getByText("megtagadva (mandátum)")).toBeInTheDocument();
    expect(screen.queryByText(/elutasítva/)).toBeNull();
    expect(screen.queryByText(/PDC:/)).toBeNull();
  });

  it("labels failed and pending", () => {
    render(<ExchangePanel exchanges={[base, PENDING]} busy={false} onRefresh={() => {}} />);
    expect(screen.getByText("sikertelen")).toBeInTheDocument();
    expect(screen.getByText("folyamatban")).toBeInTheDocument();
  });

  it("offers a refresh only for a pending exchange with an id, and disables it while busy", () => {
    const onRefresh = vi.fn();
    const { unmount } = render(<ExchangePanel exchanges={[DENIED, DELIVERED, PENDING, { ...PENDING, data_exchange_id: null }]} busy={false} onRefresh={onRefresh} />);
    const buttons = screen.getAllByRole("button", { name: "Frissítés" });
    expect(buttons).toHaveLength(1);
    fireEvent.click(buttons[0]);
    expect(onRefresh).toHaveBeenCalledWith("de3");
    unmount();
    render(<ExchangePanel exchanges={[PENDING]} busy={true} onRefresh={onRefresh} />);
    expect(screen.getByRole("button", { name: "Frissítés" })).toBeDisabled();
  });
});
