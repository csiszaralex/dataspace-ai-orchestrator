import type { HealthInfo } from "@thesis/shared-types";
import { Badge } from "./Badge";

export function Header({ health }: { health: HealthInfo | null }) {
  const up = health?.status === "ok";
  return (
    <header className="app-header">
      <div>
        <h1>PTX AI Orchestrator</h1>
        <p className="muted">Adattér-orkesztrációs mediátor ágens — Decompose → Search → Policy → Compose (→ Execute)</p>
      </div>
      <div className="chips">
        <Badge tone={up ? "ok" : "bad"}>orchestrator: {up ? "elérhető" : "nem elérhető"}</Badge>
        <Badge tone={health?.execute_allowed ? "warn" : "muted"}>végrehajtás: {health?.execute_allowed ? "engedélyezett" : "tiltva"}</Badge>
        {health?.mandate?.mandateId && <Badge tone="info">mandátum: {health.mandate.status ?? "?"}</Badge>}
      </div>
    </header>
  );
}
