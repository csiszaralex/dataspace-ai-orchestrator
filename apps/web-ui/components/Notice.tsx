import type { ReactNode } from "react";
export function Notice({ kind, children }: { kind: "info" | "warn" | "error"; children: ReactNode }) {
  return <p className={`notice notice-${kind}`} role={kind === "error" ? "alert" : undefined}>{children}</p>;
}
