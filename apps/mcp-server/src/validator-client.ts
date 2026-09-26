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
