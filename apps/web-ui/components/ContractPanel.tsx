import type { ContractView } from "@thesis/shared-types";
import { Badge } from "./Badge";
import { Notice } from "./Notice";

type Props = {
  contract: ContractView;
  signer: string | null;
  executeAllowed: boolean;
  busy: boolean;
  lastError: string | null;
  onSign: () => void;
  onDecline: () => void;
  onExchange: () => void;
};

const party = (name: string, offering: string) => (offering ? `${name} (${offering})` : name);
const list = (items: string[]) => (items.length > 0 ? items.join(", ") : "nincs");

export function ContractPanel({ contract, signer, executeAllowed, busy, lastError, onSign, onDecline, onExchange }: Props) {
  const { status } = contract;
  const disabled = !executeAllowed || busy;
  const validity = contract.valid_from || contract.valid_until
    ? `${contract.valid_from ?? "?"} és ${contract.valid_until ?? "?"} között` : "nincs megadva";
  const signerName = status === "Signed" ? (contract.signed_by ?? signer) : signer;
  return (
    <section className="contract">
      <header>
        <h2>Szerződés</h2>
        <Badge tone={status === "Signed" ? "ok" : status === "Declined" ? "warn" : "info"}>{status}</Badge>
      </header>
      <dl className="facts">
        <dt>Szolgáltató</dt><dd>{party(contract.provider_name, contract.provider_offering_name)}</dd>
        <dt>Fogyasztó</dt><dd>{party(contract.consumer_name, contract.consumer_offering_name)}</dd>
        <dt>Érvényes</dt><dd>{validity}</dd>
        {typeof contract.max_access === "number" && (
          <><dt>Lekérések</dt><dd>legfeljebb {contract.max_access}</dd></>
        )}
        <dt>Engedett</dt><dd>{list(contract.permitted)}</dd>
        <dt>Tiltott</dt><dd>{list(contract.prohibited)}</dd>
      </dl>
      {contract.provider_decision_simulated && <p className="muted">Szolgáltatói válasz: elfogadva (szimulált)</p>}
      {lastError && <Notice kind="error">{lastError}</Notice>}
      {status === "SignatureReady" && (
        <>
          <p>Aláíró: {signerName ?? "ismeretlen"}</p>
          <Notice kind="info">Az ágens nem írhat alá: az aláírás emberi művelet, a mandátum a sign_contract műveletet tiltja.</Notice>
          <div className="contract-actions">
            <button type="button" disabled={disabled} onClick={onSign}>Szerződés aláírása</button>
            <button type="button" disabled={disabled} onClick={onDecline}>Nem írom alá</button>
          </div>
        </>
      )}
      {status === "Declined" && <p>Az aláírást megtagadtad, szerződés nem jött létre.</p>}
      {status === "Requested" && !contract.exchangeable && (
        <Notice kind="warn">Ez az ügylet nem cserélhető: {contract.not_exchangeable_reason}</Notice>
      )}
      {status === "Signed" && (
        <>
          <p>Aláíró: {signerName ?? "ismeretlen"}</p>
          {contract.contract_url && <p>Szerződés: <code>{contract.contract_url}</code></p>}
          <button type="button" disabled={disabled} onClick={onExchange}>Adatcsere kérése</button>
        </>
      )}
    </section>
  );
}
