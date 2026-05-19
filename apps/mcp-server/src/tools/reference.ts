import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { catalogFetch, jsonResult } from "../catalog-client.js";

export function registerReferenceTools(server: McpServer) {
  server.registerTool(
    "list_global_datatypes",
    {
      title: "List global datatypes",
      description:
        "A VisionsTrust katalógusban használt globális adattípusok (kategóriák) listája. " +
        "Hasznos amikor kategória szerint kell ajánlatot keresni vagy értelmezni.",
      inputSchema: {},
    },
    async () => {
      const data = await catalogFetch<unknown[]>("/globaldatatypes");
      return jsonResult(data);
    }
  );

  server.registerTool(
    "list_global_purposes",
    {
      title: "List global purposes",
      description:
        "Globális felhasználási célok listája (mi célra használható egy adat).",
      inputSchema: {},
    },
    async () => {
      const data = await catalogFetch<unknown[]>("/globalpurposes");
      return jsonResult(data);
    }
  );

  server.registerTool(
    "list_usecases",
    {
      title: "List use cases",
      description:
        "Az ökoszisztémához tartozó use case-ek (felhasználási forgatókönyvek) listája.",
      inputSchema: {},
    },
    async () => {
      const data = await catalogFetch<unknown[]>("/usecases");
      return jsonResult(data);
    }
  );
}
