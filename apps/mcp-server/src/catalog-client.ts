export type Query = Record<string, string | number | boolean | undefined>;
export type FetchInit = { method?: "GET" | "POST" | "PUT" | "PATCH"; body?: unknown };

const STUB_HOSTS = new Set(["localhost", "127.0.0.1", "catalog-stub"]);
const TRUE_VALUES = new Set(["1", "true", "yes", "on"]);

/** Pozitív, véges ezredmásodperc env-ből; hibás/üres érték esetén a fallback. */
export function envMillis(name: string, fallback: number): number {
  const n = Number(process.env[name]);
  return Number.isFinite(n) && n > 0 ? n : fallback;
}

export function catalogBaseUrl(): string {
  return (process.env.CATALOG_API_URL ?? "https://api.visionstrust.com/v1").replace(/\/$/, "");
}

export function isStubUrl(url: string): boolean {
  try {
    return STUB_HOSTS.has(new URL(url).hostname);
  } catch {
    return false;
  }
}

/** Írás csak a flag ÉS stub-host együttállásakor — ugyanaz a szabály, mint a validátorban. */
export function writeEnabled(): boolean {
  const flag = (process.env.CATALOG_WRITE_ENABLED ?? "").trim().toLowerCase();
  return TRUE_VALUES.has(flag) && isStubUrl(catalogBaseUrl());
}

export async function catalogFetch<T = unknown>(
  path: string, query?: Query, init: FetchInit = {},
): Promise<T> {
  const url = new URL(catalogBaseUrl() + path);
  if (query) {
    for (const [k, v] of Object.entries(query)) {
      if (v === undefined || v === null || v === "") continue;
      url.searchParams.set(k, String(v));
    }
  }
  const token = process.env.CATALOG_API_TOKEN;
  const headers: Record<string, string> = {
    accept: "application/json",
    ...(token ? { authorization: `Bearer ${token}` } : {}),
    ...(init.body !== undefined ? { "content-type": "application/json" } : {}),
  };
  const timeoutMs = envMillis("CATALOG_TIMEOUT_MS", 30000);

  const res = await fetch(url, {
    method: init.method ?? "GET",
    headers,
    body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
    signal: AbortSignal.timeout(timeoutMs),
  });

  if (!res.ok) {
    const body = await res.text().catch(() => "");
    throw new Error(`Catalog API ${res.status} ${res.statusText} on ${path}: ${body.slice(0, 200)}`);
  }
  return (await res.json()) as T;
}

export function jsonResult(payload: unknown) {
  return {
    content: [{ type: "text" as const, text: JSON.stringify(payload, null, 2) }],
  };
}

export function errorResult(payload: unknown) {
  return {
    content: [{ type: "text" as const, text: JSON.stringify(payload, null, 2) }],
    isError: true as const,
  };
}
