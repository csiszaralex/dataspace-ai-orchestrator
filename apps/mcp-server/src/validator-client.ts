import { envMillis } from "./catalog-client.js";

const VALIDATOR_URL = () => (process.env.VALIDATOR_URL ?? "http://localhost:8100").replace(/\/$/, "");
const timeout = () => AbortSignal.timeout(envMillis("VALIDATOR_TIMEOUT_MS", 120000));

export type ShaclViolation = {
  path: string; message: string; severity: string; value?: string | null; constraint?: string | null;
};
export type ValidationResult = {
  resourceId: string | null;
  domainProfile: string;
  structurallyValid: boolean;
  shaclConforms: boolean;
  shaclViolations: ShaclViolation[];
  aiAssessment: unknown;
  overallStatus: string;
  feedback?: { summary: string; items: unknown[]; aiSuggestions: string[] } | null;
  payloadSource?: string;
  aiError?: string | null;
  qualityScore?: number | null;
  catalogUpdated?: boolean;
};
export type OfferingValidationResult = {
  offeringId: string;
  entry: ValidationResult;
  policies: ValidationResult[];
  overallStatus: string;
};

async function okJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = await res.text().catch(() => "");
    throw new Error(`Validator ${res.status} ${res.statusText}: ${body.slice(0, 200)}`);
  }
  return (await res.json()) as T;
}

export async function validateResource(
  dataResource: Record<string, unknown>, profile: string, resourceId?: string,
): Promise<ValidationResult> {
  const res = await fetch(`${VALIDATOR_URL()}/validate`, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify({ dataResource, domainProfile: profile, resourceId: resourceId ?? null }),
    signal: timeout(),
  });
  return okJson<ValidationResult>(res);
}

export async function validateById(resourceId: string, profile?: string): Promise<ValidationResult> {
  const url = new URL(`${VALIDATOR_URL()}/validate/${encodeURIComponent(resourceId)}`);
  if (profile) url.searchParams.set("profile", profile);
  const res = await fetch(url, { method: "POST", headers: { accept: "application/json" }, signal: timeout() });
  return okJson<ValidationResult>(res);
}

export async function validateOffering(offeringId: string): Promise<OfferingValidationResult> {
  const url = `${VALIDATOR_URL()}/validate/offering/${encodeURIComponent(offeringId)}`;
  const res = await fetch(url, { method: "POST", headers: { accept: "application/json" }, signal: timeout() });
  return okJson<OfferingValidationResult>(res);
}
