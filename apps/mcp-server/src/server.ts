import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { writeEnabled } from "./catalog-client.js";
import { pdcConfigured } from "./pdc-client.js";
import { registerPingTool } from "./tools/ping.js";
import { registerSearchTool } from "./tools/search.js";
import { registerParticipantTools } from "./tools/participants.js";
import { registerOfferingTools } from "./tools/offerings.js";
import { registerEcosystemTools } from "./tools/ecosystems.js";
import { registerInfrastructureTools } from "./tools/infrastructure.js";
import { registerReferenceTools } from "./tools/reference.js";
import { registerValidateTool } from "./tools/validate.js";
import { registerWriteTools } from "./tools/write.js";
import { registerExchangeResultTool, registerNegotiationReadTool, registerRequestExchangeTool } from "./tools/exchange.js";

export const WRITE_TOOLS = new Set(["register_offering", "patch_quality_score", "start_negotiation", "request_data_exchange"]);

export function registerAllTools(server: McpServer): void {
  registerPingTool(server);
  registerSearchTool(server);
  registerParticipantTools(server);
  registerOfferingTools(server);
  registerEcosystemTools(server);
  registerInfrastructureTools(server);
  registerReferenceTools(server);
  registerValidateTool(server);
  registerNegotiationReadTool(server);
  if (writeEnabled()) registerWriteTools(server);
  if (writeEnabled() && pdcConfigured()) registerRequestExchangeTool(server);
  if (pdcConfigured()) registerExchangeResultTool(server);
}

/** Kérésenként új szerver: az SDK 1.30 egy McpServer-példányt csak egy transporthoz enged
 *  („Already connected"), ezért a megosztott példány párhuzamos kérésnél lógott. */
export function buildServer(): McpServer {
  const server = new McpServer({ name: "thesis-mcp-server", version: "0.0.0" });
  registerAllTools(server);
  return server;
}
