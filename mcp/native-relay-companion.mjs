import path from "node:path";
import { fileURLToPath } from "node:url";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";

import {
  NATIVE_DISPATCH_METHOD,
  NativeDesktopRelayClient,
  NativeToolsClient,
  PLATFORM_LABEL,
  RelaySocketServer,
  relaySocketPath,
  resolveRelayThreadId,
} from "./native-relay-core.mjs";

const VERSION = "1.3.0";
const log = (message) => process.stderr.write(`[codex-bridge-relay] ${message}\n`);

function startWithRetry({ nativeTools, relayServer, retryDelayMs = 300, maxRetryDelayMs = 15000 }) {
  let stopped = false;
  let timer = null;
  let delayMs = retryDelayMs;
  let connected = false;

  const attempt = async () => {
    if (stopped) return;
    connected = false;
    try {
      await nativeTools.connect();
      connected = true;
      if (stopped) {
        nativeTools.close();
        return;
      }
      await relayServer.start();
      log(`native relay ready at ${relayServer.socketPath}`);
    } catch (err) {
      if (stopped) return;
      if (!connected) nativeTools.close();
      log(`native relay waiting (${err.message}); retry in ${delayMs}ms`);
      timer = globalThis.setTimeout(() => {
        timer = null;
        void attempt();
      }, delayMs);
      timer.unref();
      delayMs = Math.min(delayMs * 2, maxRetryDelayMs);
    }
  };

  void attempt();
  return {
    get connected() {
      return connected;
    },
    async stop() {
      stopped = true;
      if (timer) globalThis.clearTimeout(timer);
      await relayServer.stop();
      nativeTools.close();
    },
  };
}

export async function runCompanion() {
  const mcp = new McpServer(
    { name: "codex-bridge-relay", version: VERSION },
    {
      instructions:
        "Codex Desktop companion relay for the codex-bridge Antigravity plugin. "
        + "Bridges local private socket requests to the Codex Desktop native tools pipe.",
    },
  );

  const nativeTools = new NativeToolsClient();
  const relayServer = new RelaySocketServer({
    socketPath: relaySocketPath(),
    dispatchDesktop: (args) => nativeTools.dispatchDesktop(args),
    resolveExecutor: () => resolveRelayThreadId(),
    log,
  });

  const lifecycle = startWithRetry({ nativeTools, relayServer });

  mcp.registerTool(
    "codex_bridge_relay_status",
    {
      title: "Codex Bridge Native Relay Status",
      description: "Inspect the local socket, executor thread, and native Codex Desktop pipe connectivity.",
      inputSchema: {},
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    async () => {
      let executor = null;
      let executorError = null;
      try {
        executor = resolveRelayThreadId();
      } catch (err) {
        executorError = err.message;
      }

      let probe = { ready: false, reason: "Relay socket is not listening" };
      if (relayServer.started) {
        try {
          const client = new NativeDesktopRelayClient({ socketPath: relayServer.socketPath, timeoutMs: 5000 });
          const response = await client.requestDesktop("list_projects", {});
          probe = { ready: Array.isArray(response?.result?.projects), projectCount: response?.result?.projects?.length ?? 0 };
        } catch (err) {
          probe = { ready: false, code: err.code ?? "PROBE_FAILED", reason: err.message };
        }
      }

      const payload = {
        version: VERSION,
        platform: `${PLATFORM_LABEL} (${process.platform}/${process.arch})`,
        pid: process.pid,
        relaySocket: relayServer.socketPath,
        listening: relayServer.started,
        nativePipe: nativeTools.socketPath ?? null,
        dispatchMethod: process.env.CODEX_NATIVE_RELAY_METHOD ?? NATIVE_DISPATCH_METHOD,
        executor,
        executorError,
        probe,
      };
      return {
        structuredContent: payload,
        content: [{ type: "text", text: JSON.stringify(payload, null, 2) }],
      };
    },
  );

  await mcp.connect(new StdioServerTransport());

  let stopping = false;
  const shutdown = async () => {
    if (stopping) return;
    stopping = true;
    await lifecycle.stop();
    await mcp.close();
  };

  mcp.server.onclose = () => { void shutdown(); };
  for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"]) {
    process.once(signal, () => { void shutdown().finally(() => process.exit(0)); });
  }
}

const isEntrypoint = Boolean(process.argv[1]) && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url));
if (isEntrypoint) {
  await runCompanion();
}
