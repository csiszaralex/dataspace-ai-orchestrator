import express from "express";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import { catalogBaseUrl, writeEnabled } from "./catalog-client.js";
import { buildServer } from "./server.js";

const PORT = Number(process.env.PORT ?? 4000);

const app = express();
app.use(express.json({ limit: "2mb" }));

app.get("/health", (_req, res) => {
  res.json({ status: "ok", catalog_url: catalogBaseUrl(), write_enabled: writeEnabled() });
});

app.post("/mcp", async (req, res) => {
  const server = buildServer();
  const transport = new StreamableHTTPServerTransport({ sessionIdGenerator: undefined });
  res.on("close", () => {
    void transport.close();
    void server.close();
  });
  try {
    await server.connect(transport);
    await transport.handleRequest(req, res, req.body);
  } catch (err) {
    console.error("[mcp-server] /mcp handler error:", err);
    if (!res.headersSent) {
      res.status(500).json({ jsonrpc: "2.0", error: { code: -32603, message: "Internal error" }, id: null });
    }
    await transport.close().catch(() => {});
    await server.close().catch(() => {});
  }
});

app.listen(PORT, () => {
  console.log(
    `[mcp-server] listening on :${PORT}/mcp (catalog=${catalogBaseUrl()}, write=${writeEnabled()})`,
  );
});
