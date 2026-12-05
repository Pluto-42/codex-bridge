import fs from "node:fs";
import path from "node:path";
import { randomBytes } from "node:crypto";
import { fileURLToPath } from "node:url";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";

import {
  NativeDesktopRelayClient,
  NativeRelayError,
  PLATFORM_LABEL,
  codexHome,
  createStandaloneDesktopThread,
  readRelayConfig,
  relayConfigPath,
  relaySocketPath,
  resolveCodexBin,
  resolveCodexDesktopNodeBin,
  threadUrl,
} from "./native-relay-core.mjs";

const VERSION = "1.5.0";
const DESKTOP_EFFORTS = ["none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"];
const SANDBOX_MODES = ["read-only", "workspace-write", "danger-full-access"];

function ensureDirectory(dirPath, { createDir = false } = {}) {
  if (typeof dirPath !== "string" || !path.isAbsolute(dirPath)) {
    throw new NativeRelayError(`项目路径必须是绝对路径：${dirPath}`, "INVALID_CWD");
  }
  const normalizedInput = process.platform === "win32" && dirPath.startsWith("\\\\?\\")
    ? dirPath.slice(4)
    : dirPath;
  let dirCreated = false;
  if (!fs.existsSync(normalizedInput)) {
    if (!createDir) {
      throw new NativeRelayError(`项目目录不存在：${normalizedInput}（如需自动新建目录，请传入 createDir: true）`, "INVALID_CWD");
    }
    fs.mkdirSync(normalizedInput, { recursive: true });
    dirCreated = true;
  }
  return { path: canonicalDirectory(normalizedInput), dirCreated };
}

function canonicalDirectory(dirPath) {
  if (typeof dirPath !== "string" || !path.isAbsolute(dirPath)) {
    throw new NativeRelayError(`项目路径必须是绝对路径：${dirPath}`, "INVALID_CWD");
  }
  const normalizedInput = process.platform === "win32" && dirPath.startsWith("\\\\?\\")
    ? dirPath.slice(4)
    : dirPath;
  const resolved = fs.realpathSync.native(normalizedInput);
  if (!fs.statSync(resolved).isDirectory()) {
    throw new NativeRelayError(`项目路径不是有效目录：${resolved}`, "INVALID_CWD");
  }
  return resolved;
}

function sameDirectory(left, right) {
  try {
    const a = canonicalDirectory(left);
    const b = canonicalDirectory(right);
    if (process.platform === "win32") {
      return a.toLowerCase() === b.toLowerCase();
    }
    return path.relative(a, b) === "";
  } catch {
    return false;
  }
}

class DeliveryStore {
  constructor(directory) {
    this.directory = directory;
    this.inFlight = new Map();
  }

  fileFor(requestId) {
    return path.join(this.directory, `${requestId}.json`);
  }

  read(requestId) {
    const file = this.fileFor(requestId);
    if (!fs.existsSync(file)) return null;
    return JSON.parse(fs.readFileSync(file, "utf8"));
  }

  write(record) {
    fs.mkdirSync(this.directory, { recursive: true, mode: 0o700 });
    const target = this.fileFor(record.requestId);
    const temp = path.join(this.directory, `.${record.requestId}.${process.pid}.${randomBytes(4).toString("hex")}.tmp`);
    try {
      fs.writeFileSync(temp, `${JSON.stringify(record, null, 2)}\n`, { mode: 0o600, flag: "wx" });
      fs.renameSync(temp, target);
    } finally {
      if (fs.existsSync(temp)) fs.rmSync(temp, { force: true });
    }
    return record;
  }

  async dispatch(meta, action) {
    const existing = this.read(meta.requestId);
    if (existing) {
      return { ...existing, deduplicated: true };
    }
    if (this.inFlight.has(meta.requestId)) {
      return this.inFlight.get(meta.requestId);
    }

    const pendingRecord = this.write({
      ...meta,
      status: "pending",
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
    });

    const promise = (async () => {
      try {
        const result = await action();
        return this.write({
          ...pendingRecord,
          status: "accepted",
          updatedAt: new Date().toISOString(),
          result,
        });
      } catch (err) {
        const failed = this.write({
          ...pendingRecord,
          status: err?.reachedCompanion ? "unknown" : "failed",
          updatedAt: new Date().toISOString(),
          error: {
            code: typeof err?.code === "string" ? err.code : "DISPATCH_FAILED",
            message: err?.message ?? String(err),
          },
        });
        const wrapped = new NativeRelayError(failed.error.message, failed.error.code, {
          reachedCompanion: failed.status === "unknown",
        });
        wrapped.receipt = failed;
        throw wrapped;
      } finally {
        this.inFlight.delete(meta.requestId);
      }
    })();

    this.inFlight.set(meta.requestId, promise);
    return promise;
  }
}

function okResponse(payload) {
  return {
    structuredContent: payload,
    content: [{ type: "text", text: JSON.stringify(payload, null, 2) }],
  };
}

function errorResponse(err) {
  const payload = {
    error: err?.message ?? String(err),
    code: typeof err?.code === "string" ? err.code : "CODEX_BRIDGE_ERROR",
    deliveryState: err?.reachedCompanion ? "unknown" : "not_sent",
    ...(err?.receipt ? { receipt: err.receipt } : {}),
  };
  return {
    isError: true,
    structuredContent: payload,
    content: [{ type: "text", text: JSON.stringify(payload, null, 2) }],
  };
}

export function createCodexDesktopMcpServer({
  env = process.env,
  relay = new NativeDesktopRelayClient({ env }),
  createStandaloneThread = (opts) => createStandaloneDesktopThread(resolveCodexBin(undefined, { env }), { ...opts, env }),
  deliveriesDir = env.CODEX_BRIDGE_DATA_DIR
    ? path.join(env.CODEX_BRIDGE_DATA_DIR, "deliveries")
    : path.join(codexHome(env), "codex-bridge-deliveries"),
} = {}) {
  const deliveries = new DeliveryStore(deliveriesDir);
  const server = new McpServer(
    { name: "codex-bridge", version: VERSION },
    {
      instructions:
        "Interact with the local Codex Desktop app through its native tools relay without taking focus or moving the mouse. "
        + "Messages appear live in the Codex Desktop UI. Preserve requestId across retries and check read_codex_delivery "
        + "whenever an outcome is pending or unknown.",
    },
  );

  function register(name, description, inputSchema, readOnly, handler) {
    server.registerTool(
      name,
      {
        description,
        inputSchema,
        annotations: {
          readOnlyHint: readOnly,
          destructiveHint: !readOnly,
          idempotentHint: true,
          openWorldHint: false,
        },
      },
      async (args) => {
        try {
          const data = await handler(args);
          return okResponse(data);
        } catch (err) {
          return errorResponse(err);
        }
      },
    );
  }

  register(
    "codex_bridge_status",
    "Check whether the bundled Codex Desktop native relay is configured, listening, and ready without touching UI or focus.",
    {},
    true,
    async () => {
      const config = readRelayConfig(env);
      const endpointPresent = relay.isEndpointPresent();
      let ping = null;
      let projectsCount = null;
      let probeError = null;

      if (endpointPresent || relay.canUseDirectFallback?.()) {
        try {
          const pingResp = await relay.ping(4000);
          ping = pingResp.result;
          const projResp = await relay.requestDesktop("list_projects", {}, { timeoutMs: 8000 });
          projectsCount = Array.isArray(projResp?.result?.projects) ? projResp.result.projects.length : 0;
        } catch (err) {
          probeError = { code: err?.code ?? "PROBE_FAILED", message: err?.message ?? String(err) };
        }
      }

      const ready = Boolean(ping?.pong && probeError === null);
      const transport = ready ? (relay.transportMode ?? "relay") : null;
      return {
        version: VERSION,
        platform: `${PLATFORM_LABEL} (${process.platform}/${process.arch})`,
        ready,
        transport,
        socketPath: relay.socketPath,
        endpointPresent,
        directPipePath: transport === "windows-direct" ? (relay.directPipePath ?? null) : null,
        relayConfigPath: relayConfigPath(env),
        executorConfigured: Boolean(config?.relayThreadId),
        codexNodeRuntime: resolveCodexDesktopNodeBin(undefined, { env }),
        projectsCount,
        probeError,
        hint: ready
          ? (transport === "windows-direct"
              ? "已通过 Windows Codex 桌面端原生管道直连就绪（免等待伴生中继懒加载），发送消息不会抢占鼠标或窗口焦点。"
              : "原生中继已就绪，发送消息不会抢占鼠标或窗口焦点。")
          : "若刚完成注册，请重启一次 Codex 桌面端以加载 codex-bridge-relay；如尚未初始化，请运行 node <plugin>/mcp/setup-relay.mjs。",
      };
    },
  );

  register(
    "list_codex_projects",
    "List local saved projects registered in Codex Desktop.",
    {},
    true,
    async () => {
      const response = await relay.requestDesktop("list_projects", {});
      const projects = (response?.result?.projects ?? [])
        .filter((item) => item?.projectKind === "local" && item?.hostId === "local")
        .map((item) => ({
          projectId: item.projectId,
          path: item.path,
          name: item.name ?? item.label ?? path.basename(item.path ?? ""),
        }));
      return { count: projects.length, projects };
    },
  );

  register(
    "list_codex_threads",
    "List existing visible chats in Codex Desktop, optionally filtered to a specific local project directory (cwd).",
    {
      cwd: z.string().min(1).optional().describe("Optional absolute local project directory path to filter chats."),
      limit: z.number().int().min(1).max(50).optional().describe("Maximum number of recent chats to query (1-50, default 30)."),
    },
    true,
    async ({ cwd, limit = 30 }) => {
      const targetCwd = cwd ? canonicalDirectory(cwd) : null;
      const response = await relay.requestDesktop("list_threads", { limit });
      const raw = [
        ...(response?.result?.pinnedThreads ?? []).map((item) => ({ ...item, pinned: true })),
        ...(response?.result?.threads ?? []).map((item) => ({ ...item, pinned: false })),
      ];
      const seen = new Set();
      const threads = [];
      for (const item of raw) {
        if (!item?.id || seen.has(item.id) || item.hostId !== "local") continue;
        if (targetCwd && !sameDirectory(item.cwd, targetCwd)) continue;
        seen.add(item.id);
        threads.push({
          threadId: item.id,
          title: item.title ?? null,
          cwd: item.cwd ?? null,
          projectId: item.projectId ?? null,
          status: item.status ?? null,
          pinned: item.pinned,
          chatUrl: threadUrl(item.id),
        });
      }
      return { cwd: targetCwd, count: threads.length, threads };
    },
  );

  register(
    "create_codex_thread",
    "Create a new visible chat in Codex Desktop for any local folder (automatically creating the folder, trusting it, and registering the project when needed) and send the initial prompt without stealing mouse or focus.",
    {
      requestId: z.string().uuid().describe("Unique UUID v4 per logical handoff to prevent duplicate creation."),
      cwd: z.string().min(1).describe("Absolute path of the local folder. Created automatically when createDir is true."),
      prompt: z.string().min(1).max(60000).describe("Initial handoff prompt text."),
      title: z.string().min(1).max(200).optional().describe("Optional chat title."),
      projectName: z.string().min(1).max(200).optional().describe("Optional display name when registering a brand-new folder as a Codex project."),
      createDir: z.boolean().optional().describe("Automatically create the directory on disk if it does not exist yet (default true)."),
      trustFolder: z.boolean().optional().describe("Mark a newly registered folder as trusted in Codex config.toml to avoid Trust folder prompts (default true)."),
      sandbox: z.enum(SANDBOX_MODES).optional().describe("Sandbox mode for newly bootstrapped threads (default workspace-write)."),
      model: z.string().min(1).optional().describe("Optional Codex model override."),
      thinking: z.enum(DESKTOP_EFFORTS).optional().describe("Optional reasoning effort override."),
    },
    false,
    async ({
      requestId,
      cwd,
      prompt,
      title,
      projectName,
      createDir = true,
      trustFolder = true,
      sandbox = "workspace-write",
      model,
      thinking,
    }) => {
      const { path: canonical, dirCreated } = ensureDirectory(cwd, { createDir });
      const projResp = await relay.requestDesktop("list_projects", {});
      const matches = (projResp?.result?.projects ?? []).filter(
        (item) => item?.projectKind === "local" && item?.hostId === "local" && sameDirectory(item.path, canonical),
      );

      if (matches.length === 1) {
        const project = matches[0];
        const createArgs = {
          prompt,
          target: { type: "project", projectId: project.projectId, environment: { type: "local" } },
          ...(title ? { title } : {}),
          ...(model ? { model } : {}),
          ...(thinking ? { thinking } : {}),
        };

        return deliveries.dispatch(
          { requestId, operation: "create_thread", cwd: canonical, projectId: project.projectId, dirCreated },
          async () => {
            const response = await relay.requestDesktop("create_thread", createArgs);
            const createdId = response?.result?.threadId ?? null;
            return {
              threadId: createdId,
              projectId: project.projectId,
              cwd: canonical,
              dirCreated,
              projectCreated: false,
              mode: "desktop-project",
              chatUrl: createdId ? threadUrl(createdId) : null,
              raw: response?.result ?? null,
            };
          },
        );
      }

      // 全新文件夹或尚未在 Codex 桌面端保存的项目：通过官方 app-server 自动信任、注册项目并新建显式聊天，再经原生中继唤醒执行
      return deliveries.dispatch(
        { requestId, operation: "create_thread", cwd: canonical, dirCreated },
        async () => {
          const created = await createStandaloneThread({
            cwd: canonical,
            title,
            projectName,
            sandbox,
            trustFolder,
            model,
          });
          const sendArgs = {
            threadId: created.threadId,
            prompt,
            ...(model ? { model } : {}),
            ...(thinking ? { thinking } : {}),
          };
          const dispatchResp = await relay.requestDesktop("send_message_to_thread", sendArgs);
          return {
            threadId: created.threadId,
            projectId: created.projectId,
            cwd: canonical,
            dirCreated,
            projectCreated: created.projectCreated,
            trusted: created.trusted,
            mode: "standalone-folder",
            chatUrl: threadUrl(created.threadId),
            raw: dispatchResp?.result ?? null,
          };
        },
      );
    },
  );

  register(
    "send_to_codex_thread",
    "Send a handoff prompt to an existing visible chat in Codex Desktop without moving the mouse or stealing window focus. Preserve requestId on retry.",
    {
      requestId: z.string().uuid().describe("Unique UUID v4 per send to prevent duplicate messages."),
      threadId: z.string().uuid().describe("Target Codex Desktop chat UUID."),
      cwd: z.string().min(1).describe("Expected local project directory for safety verification."),
      prompt: z.string().min(1).max(60000).describe("Full UTF-8 handoff message."),
      model: z.string().min(1).optional().describe("Optional Codex model override."),
      thinking: z.enum(DESKTOP_EFFORTS).optional().describe("Optional reasoning effort override."),
    },
    false,
    async ({ requestId, threadId, cwd, prompt, model, thinking }) => {
      const canonical = canonicalDirectory(cwd);
      const readResp = await relay.requestDesktop("read_thread", {
        threadId,
        hostId: "local",
        turnLimit: 1,
        includeOutputs: false,
        maxOutputCharsPerItem: 1,
      });
      const thread = readResp?.result?.thread;
      if (!thread || thread.id !== threadId || !sameDirectory(thread.cwd, canonical)) {
        throw new NativeRelayError(
          `目标聊天 ${threadId} 不属于当前项目目录 ${canonical}，已取消发送。`,
          "THREAD_CWD_MISMATCH",
        );
      }

      const sendArgs = {
        threadId,
        prompt,
        ...(model ? { model } : {}),
        ...(thinking ? { thinking } : {}),
      };

      const record = await deliveries.dispatch(
        { requestId, operation: "send_message_to_thread", cwd: canonical, threadId },
        async () => {
          const response = await relay.requestDesktop("send_message_to_thread", sendArgs);
          return {
            threadId,
            chatUrl: threadUrl(threadId),
            raw: response?.result ?? null,
          };
        },
      );
      return record;
    },
  );

  register(
    "read_codex_thread",
    "Read the current state and latest turns (including user follow-ups and Codex final answers) of a visible Codex Desktop chat.",
    {
      threadId: z.string().uuid().describe("Codex Desktop chat UUID."),
      turnLimit: z.number().int().min(1).max(10).optional().describe("Number of recent turns to fetch (1-10, default 4)."),
      includeOutputs: z.boolean().optional().describe("Whether to include tool execution outputs (default false)."),
      maxOutputCharsPerItem: z.number().int().min(1).max(16000).optional().describe("Max characters per item (default 8000)."),
    },
    true,
    async ({ threadId, turnLimit = 4, includeOutputs = false, maxOutputCharsPerItem = 8000 }) => {
      const response = await relay.requestDesktop("read_thread", {
        threadId,
        hostId: "local",
        turnLimit,
        includeOutputs,
        maxOutputCharsPerItem,
      });
      return {
        threadId,
        chatUrl: threadUrl(threadId),
        ...response.result,
      };
    },
  );

  register(
    "read_codex_delivery",
    "Read the persisted delivery receipt for a previous requestId without resending anything.",
    {
      requestId: z.string().uuid().describe("Original requestId from send_to_codex_thread or create_codex_thread."),
    },
    true,
    async ({ requestId }) => {
      const record = deliveries.read(requestId);
      if (!record) {
        throw new NativeRelayError(`未找到 requestId=${requestId} 的投递记录`, "RECEIPT_NOT_FOUND");
      }
      return record;
    },
  );

  return { server, relay, deliveries };
}

const isEntrypoint = Boolean(process.argv[1]) && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url));
if (isEntrypoint) {
  const { server } = createCodexDesktopMcpServer();
  await server.connect(new StdioServerTransport());
  for (const signal of ["SIGINT", "SIGTERM"]) {
    process.once(signal, () => { void server.close().finally(() => process.exit(0)); });
  }
}
