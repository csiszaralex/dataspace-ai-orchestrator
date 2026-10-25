import { proxy } from "../../../_proxy";
export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }) {
  const { id } = await ctx.params;
  const body = await req.text();
  return proxy(`/jobs/${encodeURIComponent(id)}/execute`, { method: "POST", headers: { "content-type": "application/json" }, body });
}
