import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";

export type ToolResult = { content: { type: string; text: string }[]; isError?: boolean };
export type ToolHandler = (args: Record<string, unknown>) => Promise<ToolResult>;

/** Registers tools through `register` on a throwaway server and captures the handlers by name. */
export function captureTools(register: (server: McpServer) => void): Map<string, ToolHandler> {
  const server = new McpServer({ name: "t", version: "0" });
  const handlers = new Map<string, ToolHandler>();
  const original = server.registerTool.bind(server);
  (server as unknown as { registerTool: unknown }).registerTool = (
    name: string, cfg: unknown, cb: ToolHandler,
  ) => { handlers.set(name, cb); return original(name, cfg as never, cb as never); };
  register(server);
  return handlers;
}

export function jsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), { status, headers: { "content-type": "application/json" } });
}
