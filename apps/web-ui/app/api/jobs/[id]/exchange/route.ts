import { proxy } from "../../../_proxy";
export async function POST(_req: Request, ctx: { params: Promise<{ id: string }> }) {
  const { id } = await ctx.params;
  return proxy(`/jobs/${encodeURIComponent(id)}/exchange`, { method: "POST" });
}
