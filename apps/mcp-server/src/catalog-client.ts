const BASE_URL = process.env.CATALOG_API_URL ?? "https://api.visionstrust.com/v1";
const TOKEN = process.env.CATALOG_API_TOKEN;

export type Query = Record<string, string | number | boolean | undefined>;

export async function catalogFetch<T = unknown>(path: string, query?: Query): Promise<T> {
  const url = new URL(BASE_URL.replace(/\/$/, "") + path);
  if (query) {
    for (const [k, v] of Object.entries(query)) {
      if (v === undefined || v === null || v === "") continue;
      url.searchParams.set(k, String(v));
    }
  }

  const res = await fetch(url, {
    headers: {
      accept: "application/json",
      ...(TOKEN ? { authorization: `Bearer ${TOKEN}` } : {}),
    },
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
