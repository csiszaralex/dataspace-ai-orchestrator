import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ContractView } from "@thesis/shared-types";
import { ContractPanel } from "../components/ContractPanel";

const CONTRACT: ContractView = {
  negotiation_id: "n1", status: "SignatureReady", exchangeable: true, not_exchangeable_reason: "",
  provider_id: "p1", provider_name: "BME Egyetem", consumer_id: "c1", consumer_name: "Acme Learning",
  provider_offering_name: "Kurzusjegyek", consumer_offering_name: "L&D elemzés",
  valid_from: "2026-11-01", valid_until: "2027-11-01", max_access: 2, permitted: ["analytics"], prohibited: ["resale", "profiling"],
  provider_decision_simulated: true, signed_by: null, contract_url: null,
};

type Over = Partial<{ contract: Partial<ContractView>; executeAllowed: boolean; busy: boolean; lastError: string | null;
  signer: string | null; onSign: () => void; onDecline: () => void; onExchange: () => void }>;
function renderPanel(over: Over = {}) {
  const props = {
    contract: { ...CONTRACT, ...over.contract }, signer: over.signer === undefined ? "Approver (L&D lead)" : over.signer,
    executeAllowed: over.executeAllowed ?? true, busy: over.busy ?? false, lastError: over.lastError ?? null,
    onSign: over.onSign ?? (() => {}), onDecline: over.onDecline ?? (() => {}), onExchange: over.onExchange ?? (() => {}),
  };
  return render(<ContractPanel {...props} />);
}

describe("ContractPanel", () => {
  it("shows the heading, the raw status and the contract rows", () => {
    renderPanel();
    expect(screen.getByRole("heading", { name: "Szerződés" })).toBeInTheDocument();
    expect(screen.getByText("SignatureReady")).toBeInTheDocument();
    for (const label of ["Szolgáltató", "Fogyasztó", "Érvényes", "Engedett", "Tiltott"]) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
    expect(screen.getByText(/BME Egyetem/)).toBeInTheDocument();
    expect(screen.getByText(/Acme Learning/)).toBeInTheDocument();
    expect(screen.getByText(/2026-11-01/)).toBeInTheDocument();
    expect(screen.getByText(/analytics/)).toBeInTheDocument();
    expect(screen.getByText(/resale, profiling/)).toBeInTheDocument();
  });

  it("shows the access limit row only when max_access is a number", () => {
    const { unmount } = renderPanel();
    expect(screen.getByText("Lekérések")).toBeInTheDocument();
    expect(screen.getByText("legfeljebb 2")).toBeInTheDocument();
    unmount();
    renderPanel({ contract: { max_access: null } });
    expect(screen.queryByText("Lekérések")).toBeNull();
    expect(screen.queryByText(/legfeljebb/)).toBeNull();
  });

  it("labels the provider's acceptance as simulated, only when it is", () => {
    const { unmount } = renderPanel();
    expect(screen.getByText("Szolgáltatói válasz: elfogadva (szimulált)")).toBeInTheDocument();
    unmount();
    renderPanel({ contract: { provider_decision_simulated: false } });
    expect(screen.queryByText(/szimulált/)).toBeNull();
  });

  it("offers the signature only for SignatureReady, with the agent-cannot-sign sentence and the signer", () => {
    const onSign = vi.fn();
    const { unmount } = renderPanel({ onSign });
    expect(screen.getByText("Az ágens nem írhat alá: az aláírás emberi művelet, a mandátum a sign_contract műveletet tiltja.")).toBeInTheDocument();
    expect(screen.getByText(/Aláíró: Approver \(L&D lead\)/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Szerződés aláírása" }));
    expect(onSign).toHaveBeenCalledTimes(1);
    unmount();
    renderPanel({ contract: { status: "Signed", signed_by: "Approver", contract_url: "http://c/1" } });
    expect(screen.queryByRole("button", { name: "Szerződés aláírása" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Nem írom alá" })).toBeNull();
    expect(screen.queryByText(/nem írhat alá/)).toBeNull();
  });

  it("offers declining beside the signature for SignatureReady, calling onDecline", () => {
    const onDecline = vi.fn();
    const onSign = vi.fn();
    renderPanel({ onDecline, onSign });
    fireEvent.click(screen.getByRole("button", { name: "Nem írom alá" }));
    expect(onDecline).toHaveBeenCalledTimes(1);
    expect(onSign).not.toHaveBeenCalled();
  });

  it("for Declined shows the facts and the declined sentence, with no button and no signer", () => {
    renderPanel({ contract: { status: "Declined" } });
    expect(screen.getByRole("heading", { name: "Szerződés" })).toBeInTheDocument();
    expect(screen.getByText("Declined")).toBeInTheDocument();
    expect(screen.getByText("Szolgáltató")).toBeInTheDocument();
    expect(screen.getByText("Az aláírást megtagadtad, szerződés nem jött létre.")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByText(/Aláíró:/)).toBeNull();
    expect(screen.queryByText(/nem írhat alá/)).toBeNull();
  });

  it("shows the reason and no button for a Requested contract that cannot be exchanged", () => {
    renderPanel({ contract: { status: "Requested", exchangeable: false, not_exchangeable_reason: "nincs PDC" } });
    expect(screen.getByText("Ez az ügylet nem cserélhető: nincs PDC")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("for Signed shows the signer, the URL and the exchange button that calls onExchange", () => {
    const onExchange = vi.fn();
    renderPanel({ contract: { status: "Signed", signed_by: "Approver (signed)", contract_url: "http://contracts/n1" }, onExchange });
    expect(screen.getByText(/Aláíró: Approver \(signed\)/)).toBeInTheDocument();
    expect(screen.getByText(/http:\/\/contracts\/n1/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Adatcsere kérése" }));
    expect(onExchange).toHaveBeenCalledTimes(1);
  });

  it("disables the buttons while busy or when execution is not allowed", () => {
    const { unmount } = renderPanel({ busy: true });
    expect(screen.getByRole("button", { name: "Szerződés aláírása" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Nem írom alá" })).toBeDisabled();
    unmount();
    const { unmount: u1 } = renderPanel({ executeAllowed: false });
    expect(screen.getByRole("button", { name: "Szerződés aláírása" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Nem írom alá" })).toBeDisabled();
    u1();
    const signed = { status: "Signed", signed_by: "A", contract_url: "u" };
    const { unmount: u2 } = renderPanel({ contract: signed, executeAllowed: false });
    expect(screen.getByRole("button", { name: "Adatcsere kérése" })).toBeDisabled();
    u2();
    renderPanel({ contract: signed, busy: true });
    expect(screen.getByRole("button", { name: "Adatcsere kérése" })).toBeDisabled();
  });

  it("shows a placeholder when the validity is unknown and surfaces the last error", () => {
    renderPanel({ contract: { valid_from: null, valid_until: null }, lastError: "contract is Signed" });
    expect(screen.getByText("nincs megadva")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("contract is Signed");
  });
});
