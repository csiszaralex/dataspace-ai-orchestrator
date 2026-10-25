import type { StageRecord } from "@thesis/shared-types";
import { ms, STAGE_LABELS, stageTone } from "../lib/format";
import { Badge } from "./Badge";
import { LlmCallTable } from "./LlmCallTable";
import { StageOutput } from "./StageOutput";
import { ToolCallList } from "./ToolCallList";

export function StageCard({ record }: { record: StageRecord }) {
  return (
    <section className={`stage stage-${record.status}`} data-testid={`stage-${record.name}`}>
      <header>
        <h3>{STAGE_LABELS[record.name] ?? record.name}</h3>
        {record.status === "running"
          ? <span role="status" className="spinner">fut…</span>
          : <Badge tone={stageTone(record.status)}>{record.status}</Badge>}
        {record.duration_ms > 0 && <span className="muted">{ms(record.duration_ms)}</span>}
      </header>
      {record.input_summary && <p className="muted">{record.input_summary}</p>}
      {record.error && <p className="error">{record.error}</p>}
      <StageOutput record={record} />
      <LlmCallTable calls={record.llm_calls} />
      <ToolCallList calls={record.tool_calls} />
    </section>
  );
}
