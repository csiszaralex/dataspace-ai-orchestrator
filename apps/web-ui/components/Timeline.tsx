import type { StageTrace } from "@thesis/shared-types";
import { StageCard } from "./StageCard";

export function Timeline({ trace }: { trace: StageTrace }) {
  if (trace.stages.length === 0) return <p className="muted">Még nem indult el lépcső.</p>;
  return <div className="timeline">{trace.stages.map((s, i) => <StageCard key={`${s.name}-${i}`} record={s} />)}</div>;
}
