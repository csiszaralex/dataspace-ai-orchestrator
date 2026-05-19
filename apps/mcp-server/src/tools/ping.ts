import { z } from "zod";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";

export function registerPingTool(server: McpServer) {
  server.registerTool(
    "ping",
    {
      title: "Ping",
      description:
        "Health-check eszköz. Visszaadja a szerver állapotát és az opcionális üzenetet.",
      inputSchema: {
        message: z.string().optional().describe("Opcionális üzenet, amit visszhangoz."),
      },
    },
    async ({ message }) => ({
      content: [
        {
          type: "text",
          text: JSON.stringify({
            status: "ok",
            echo: message ?? null,
            timestamp: new Date().toISOString(),
          }),
        },
      ],
    })
  );
}
