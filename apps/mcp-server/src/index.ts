import express from "express";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import { registerPingTool } from "./tools/ping.js";
import { registerSearchTool } from "./tools/search.js";
import { registerParticipantTools } from "./tools/participants.js";
import { registerOfferingTools } from "./tools/offerings.js";
import { registerEcosystemTools } from "./tools/ecosystems.js";
import { registerInfrastructureTools } from "./tools/infrastructure.js";
import { registerReferenceTools } from "./tools/reference.js";
import { registerValidateTool } from "./tools/validate.js";

const PORT = Number(process.env.PORT ?? 4000);

const server = new McpServer({
  name: "thesis-mcp-server",
  version: "0.0.0",
});

registerPingTool(server);
registerSearchTool(server);
registerParticipantTools(server);
registerOfferingTools(server);
registerEcosystemTools(server);
registerInfrastructureTools(server);
registerReferenceTools(server);
registerValidateTool(server);

const app = express();
app.use(express.json());

app.get("/health", (_req, res) => {
  res.json({ status: "ok" });
});

app.post("/mcp", async (req, res) => {
  const transport = new StreamableHTTPServerTransport({
    sessionIdGenerator: undefined,
  });

  res.on("close", () => {
    transport.close();
    server.close();
  });

  await server.connect(transport);
  await transport.handleRequest(req, res, req.body);
});

app.listen(PORT, () => {
  console.log(`[mcp-server] listening on :${PORT}/mcp`);
});
