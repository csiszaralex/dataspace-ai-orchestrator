import { NextResponse } from "next/server";

const ORCHESTRATOR_URL = (process.env.ORCHESTRATOR_URL ?? "http://localhost:8000").replace(/\/$/, "");

/** Forward a request to the orchestrator, passing status and JSON body through unchanged. */
export async function proxy(path: string, init?: RequestInit): Promise<NextResponse> {
  try {
    const res = await fetch(`${ORCHESTRATOR_URL}${path}`, { ...init, cache: "no-store" });
    const text = await res.text();
    try {
      return NextResponse.json(JSON.parse(text), { status: res.status });
    } catch {
      return NextResponse.json({ detail: text || res.statusText }, { status: res.status });
    }
  } catch (err) {
    return NextResponse.json({ detail: `orchestrator unreachable: ${(err as Error).message}` }, { status: 502 });
  }
}
