import { proxy } from "../../../../_proxy";
export async function GET(_req: Request, ctx: { params: Promise<{ id: string; dataExchangeId: string }> }) {
  const { id, dataExchangeId } = await ctx.params;
  return proxy(`/jobs/${encodeURIComponent(id)}/exchange/${encodeURIComponent(dataExchangeId)}`, { method: "GET" });
}
