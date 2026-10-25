import { proxy } from "../_proxy";
export async function POST(req: Request) {
  const body = await req.text();
  return proxy("/jobs", { method: "POST", headers: { "content-type": "application/json" }, body });
}
