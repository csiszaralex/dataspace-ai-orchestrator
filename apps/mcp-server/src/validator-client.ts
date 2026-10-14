const VALIDATOR_URL = () => (process.env.VALIDATOR_URL ?? "http://localhost:8100").replace(/\/$/, "");

export type ShaclViolation = { path: string; message: string; severity: string; value?: string | null };
export type ValidationResult = {
  resourceId: string | null;
  domainProfile: string;
  structurallyValid: boolean;
  shaclConforms: boolean;
  shaclViolations: ShaclViolation[];
  aiAssessment: unknown;
  overallStatus: string;
  feedback?: unknown;
  payloadSource?: string;
  qualityScore?: number | null;
};

export async function validateResource(
  dataResource: Record<string, unknown>,
  profile: string,
  resourceId?: string,
): Promise<ValidationResult> {
  const res = await fetch(`${VALIDATOR_URL()}/validate`, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify({ dataResource, domainProfile: profile, resourceId: resourceId ?? null }),
  });
  if (!res.ok) {
    const body = await res.text().catch(() => "");
    throw new Error(`Validator ${res.status} ${res.statusText}: ${body.slice(0, 200)}`);
  }
  return (await res.json()) as ValidationResult;
}

export async function validateById(
  resourceId: string,
  profile?: string,
): Promise<ValidationResult> {
  const url = new URL(`${VALIDATOR_URL()}/validate/${encodeURIComponent(resourceId)}`);
  if (profile) url.searchParams.set("profile", profile);
  const res = await fetch(url, { method: "POST", headers: { accept: "application/json" } });
  if (!res.ok) {
    const body = await res.text().catch(() => "");
    throw new Error(`Validator ${res.status} ${res.statusText}: ${body.slice(0, 200)}`);
  }
  return (await res.json()) as ValidationResult;
}
