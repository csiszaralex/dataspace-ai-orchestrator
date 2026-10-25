export type Tone = "ok" | "warn" | "bad" | "muted" | "info";

export const STAGE_LABELS: Record<string, string> = {
  decompose: "1. Lebontás", search: "2. Keresés", policy: "3. Szabályok és validálás",
  compose: "4. Lánc-javaslat", execute: "5. Végrehajtás", "single-shot": "Egylövetű ágens",
};

export function ms(n: number): string {
  return n >= 1000 ? `${(n / 1000).toFixed(1)} s` : `${n} ms`;
}

export function stageTone(status: string): Tone {
  return status === "ok" ? "ok" : status === "error" ? "bad" : "info";
}

export function validationTone(status: string): Tone {
  if (status === "VALID") return "ok";
  if (status === "VALID_WITH_WARNING") return "warn";
  if (status.startsWith("INVALID_")) return "bad";
  return "muted";   // UNAVAILABLE, NO_SAMPLE, NO_RESOURCES
}
