import assert from "node:assert/strict";
import { randomBytes, randomUUID } from "node:crypto";
import fs from "node:fs";
import net from "node:net";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";

import { parse as parseToml } from "smol-toml";

import {
  NativeDesktopRelayClient,
  NativeToolsClient,
  RelaySocketServer,
  decodeNativeToolResult,
  ensureProjectTrustedInConfig,
  nativeDesktopOperationParams,
  validateDesktopOperation,
} from "../native-relay-core.mjs";

const testDir = path.dirname(fileURLToPath(import.meta.url));
const mcpDir = path.resolve(testDir, "..");
const pluginRoot = path.resolve(mcpDir, "..");

const IS_WINDOWS = process.platform === "win32";

function createTestSocketPath(workDir, label) {
  if (IS_WINDOWS) {
    return `\\\\.\\pipe\\codex-bridge-test-${process.pid}-${randomBytes(3).toString("hex")}-${label}`;
  }
  return path.join(workDir, `${label}.sock`);
}

function createShortWorkDir() {
  const base = path.join(pluginRoot, ".codex-bridge");
  fs.mkdirSync(base, { recursive: true });
  const dir = path.join(base, `t${randomBytes(2).toString("hex")}`);
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

function startNativePipeServer(socketPath, handler) {
  const received = [];
  const server = net.createServer((socket) => {
    let buffer = Buffer.alloc(0);
    socket.on("data", (chunk) => {
      buffer = Buffer.concat([buffer, chunk]);
      while (buffer.length >= 4) {
        const length = buffer.readUInt32LE(0);
        if (buffer.length < length + 4) return;
        const message = JSON.parse(buffer.subarray(4, length + 4).toString("utf8"));
        buffer = buffer.subarray(length + 4);
        received.push(message);
        const result = handler(message);
        const payload = Buffer.from(JSON.stringify({ jsonrpc: "2.0", id: message.id, result }));
        const header = Buffer.alloc(4);
        header.writeUInt32LE(payload.length);
        socket.write(Buffer.concat([header, payload]));
      }
    });
  });

  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(socketPath, () => {
      server.off("error", reject);
      resolve({
        received,
        close: () => new Promise((done) => server.close(() => done())),
      });
    });
  });
}

test("协议校验与结果解码覆盖所有桌面操作", () => {
  assert.doesNotThrow(() => validateDesktopOperation("list_projects", {}));
  assert.doesNotThrow(() => validateDesktopOperation("list_threads", { limit: 10 }));
  assert.doesNotThrow(() => validateDesktopOperation("send_message_to_thread", { threadId: "t-1", prompt: "hello" }));
  assert.throws(() => validateDesktopOperation("send_message_to_thread", { threadId: "t-1", prompt: "" }));
  assert.throws(() => validateDesktopOperation("unknown_op", {}));

  const params = nativeDesktopOperationParams({
    executorThreadId: "exec-1",
    operation: "list_projects",
    arguments: {},
  });
  assert.equal(params.namespace, "codex_app");
  assert.equal(params.tool, "list_projects");
  assert.equal(params.threadId, "exec-1");

  const decoded = decodeNativeToolResult({
    success: true,
    contentItems: [{ type: "text", text: JSON.stringify({ projects: [{ projectId: "p1" }] }) }],
  });
  assert.deepEqual(decoded, { projects: [{ projectId: "p1" }] });
});

test("原生管道、伴生中继服务与内置 MCP 服务器全链路端到端测试", async () => {
  const workDir = createShortWorkDir();
  const projectDir = path.join(workDir, "proj");
  const codexHomeDir = path.join(workDir, "codex");
  const dataDir = path.join(workDir, "data");
  fs.mkdirSync(projectDir, { recursive: true });
  fs.mkdirSync(codexHomeDir, { recursive: true });
  fs.mkdirSync(dataDir, { recursive: true });

  const nativePipePath = createTestSocketPath(workDir, "n");
  const relaySockPath = createTestSocketPath(workDir, "r");
  const executorThreadId = randomUUID();
  const existingThreadId = randomUUID();
  const createdThreadId = randomUUID();

  fs.writeFileSync(
    path.join(codexHomeDir, "codex-bridge-relay.json"),
    JSON.stringify({ relayThreadId: executorThreadId }, null, 2),
    { mode: 0o600 },
  );

  let sendCount = 0;
  let createCount = 0;
  const canonicalProject = fs.realpathSync(projectDir);

  const pipeServer = await startNativePipeServer(nativePipePath, (rpc) => {
    const tool = rpc.params.tool;
    const args = rpc.params.arguments;
    if (tool === "list_projects") {
      return {
        success: true,
        structuredContent: {
          projects: [
            { projectId: "proj-1", projectKind: "local", hostId: "local", path: canonicalProject, name: "proj" },
          ],
        },
      };
    }
    if (tool === "list_threads") {
      return {
        success: true,
        structuredContent: {
          pinnedThreads: [],
          threads: [
            {
              id: existingThreadId,
              kind: "codex",
              hostId: "local",
              projectId: "proj-1",
              cwd: canonicalProject,
              title: "测试聊天",
              status: "idle",
            },
          ],
        },
      };
    }
    if (tool === "read_thread") {
      return {
        success: true,
        structuredContent: {
          thread: {
            id: args.threadId,
            kind: "codex",
            hostId: "local",
            projectId: "proj-1",
            cwd: canonicalProject,
            title: "测试聊天",
            status: "idle",
          },
          turns: [{ id: "turn-1", status: "completed", assistantText: "已收到并完成核查" }],
        },
      };
    }
    if (tool === "send_message_to_thread") {
      sendCount += 1;
      return {
        success: true,
        structuredContent: { accepted: true, threadId: args.threadId, promptLength: args.prompt.length },
      };
    }
    if (tool === "create_thread") {
      createCount += 1;
      return {
        success: true,
        structuredContent: { threadId: createdThreadId, hostId: "local" },
      };
    }
    return { success: false, isError: true, content: [{ type: "text", text: `unexpected tool ${tool}` }] };
  });

  const nativeTools = new NativeToolsClient({ socketPath: nativePipePath });
  const relayServer = new RelaySocketServer({
    socketPath: relaySockPath,
    dispatchDesktop: (args) => nativeTools.dispatchDesktop(args),
    resolveExecutor: () => ({ threadId: executorThreadId, source: "test" }),
  });

  await relayServer.start();

  if (!IS_WINDOWS) {
    const sockMode = fs.statSync(relaySockPath).mode & 0o777;
    assert.equal(sockMode, 0o600);
  }

  const directClient = new NativeDesktopRelayClient({ socketPath: relaySockPath });
  const ping = await directClient.ping();
  assert.equal(ping.result.pong, true);

  const transport = new StdioClientTransport({
    command: process.execPath,
    args: [path.join(mcpDir, "codex-desktop-mcp.mjs")],
    env: {
      ...process.env,
      CODEX_HOME: codexHomeDir,
      CODEX_BRIDGE_RELAY_SOCKET: relaySockPath,
      CODEX_BRIDGE_DATA_DIR: dataDir,
    },
  });

  const mcpClient = new Client({ name: "test-client", version: "1.0.0" });
  try {
    await mcpClient.connect(transport);
    const { tools } = await mcpClient.listTools();
    const names = tools.map((item) => item.name).sort();
    assert.deepEqual(names, [
      "codex_bridge_status",
      "create_codex_thread",
      "list_codex_projects",
      "list_codex_threads",
      "read_codex_delivery",
      "read_codex_thread",
      "send_to_codex_thread",
    ]);

    const status = await mcpClient.callTool({ name: "codex_bridge_status", arguments: {} });
    const statusJson = JSON.parse(status.content[0].text);
    assert.equal(statusJson.ready, true);
    assert.equal(statusJson.projectsCount, 1);

    const listed = await mcpClient.callTool({ name: "list_codex_threads", arguments: { cwd: canonicalProject } });
    const listedJson = JSON.parse(listed.content[0].text);
    assert.equal(listedJson.count, 1);
    assert.equal(listedJson.threads[0].threadId, existingThreadId);

    const sendReqId = randomUUID();
    const sent1 = await mcpClient.callTool({
      name: "send_to_codex_thread",
      arguments: {
        requestId: sendReqId,
        threadId: existingThreadId,
        cwd: canonicalProject,
        prompt: "请检查模块接口",
      },
    });
    const sent1Json = JSON.parse(sent1.content[0].text);
    assert.equal(sent1Json.status, "accepted");
    assert.equal(sendCount, 1);

    // 相同 requestId 重试必须命中去重缓存，绝不二次投递
    const sent2 = await mcpClient.callTool({
      name: "send_to_codex_thread",
      arguments: {
        requestId: sendReqId,
        threadId: existingThreadId,
        cwd: canonicalProject,
        prompt: "请检查模块接口",
      },
    });
    const sent2Json = JSON.parse(sent2.content[0].text);
    assert.equal(sent2Json.deduplicated, true);
    assert.equal(sendCount, 1);

    const receipt = await mcpClient.callTool({ name: "read_codex_delivery", arguments: { requestId: sendReqId } });
    const receiptJson = JSON.parse(receipt.content[0].text);
    assert.equal(receiptJson.requestId, sendReqId);
    assert.equal(receiptJson.status, "accepted");

    const createReqId = randomUUID();
    const created = await mcpClient.callTool({
      name: "create_codex_thread",
      arguments: {
        requestId: createReqId,
        cwd: canonicalProject,
        title: "新任务",
        prompt: "初始化项目审查",
      },
    });
    const createdJson = JSON.parse(created.content[0].text);
    assert.equal(createdJson.status, "accepted");
    assert.equal(createdJson.result.threadId, createdThreadId);
    assert.equal(createCount, 1);

    const readBack = await mcpClient.callTool({
      name: "read_codex_thread",
      arguments: { threadId: existingThreadId, turnLimit: 2 },
    });
    const readBackJson = JSON.parse(readBack.content[0].text);
    assert.equal(readBackJson.turns[0].assistantText, "已收到并完成核查");

    // 目录不匹配时必须拒绝发送，不触发底层原生管道
    const otherDir = path.join(workDir, "other");
    fs.mkdirSync(otherDir, { recursive: true });
    const mismatch = await mcpClient.callTool({
      name: "send_to_codex_thread",
      arguments: {
        requestId: randomUUID(),
        threadId: existingThreadId,
        cwd: otherDir,
        prompt: "不应当被发送",
      },
    });
    assert.equal(mismatch.isError, true);
    assert.equal(JSON.parse(mismatch.content[0].text).code, "THREAD_CWD_MISMATCH");
    assert.equal(sendCount, 1);

    // 禁止自动创建目录时，不存在的目录必须拒绝
    const forbiddenNewDir = path.join(workDir, "must-not-exist");
    const denied = await mcpClient.callTool({
      name: "create_codex_thread",
      arguments: {
        requestId: randomUUID(),
        cwd: forbiddenNewDir,
        createDir: false,
        prompt: "不应创建目录",
      },
    });
    assert.equal(denied.isError, true);
    assert.equal(JSON.parse(denied.content[0].text).code, "INVALID_CWD");
    assert.equal(fs.existsSync(forbiddenNewDir), false);

    // 全新未在 Codex 桌面端打开过的目录：自动建目录 + 信任 + 真实 app-server 建线程 + 中继投递首条消息
    const brandNewDir = path.join(workDir, "brand-new-project");
    const standaloneReqId = randomUUID();
    const standaloneRes = await mcpClient.callTool({
      name: "create_codex_thread",
      arguments: {
        requestId: standaloneReqId,
        cwd: brandNewDir,
        title: "全新目录首轮任务",
        prompt: "请初始化全新目录工作区",
      },
    });
    assert.equal(standaloneRes.isError ?? false, false);
    const standaloneJson = JSON.parse(standaloneRes.content[0].text);
    assert.equal(standaloneJson.status, "accepted");
    assert.equal(standaloneJson.result.mode, "standalone-folder");
    assert.equal(standaloneJson.result.dirCreated, true);
    assert.equal(standaloneJson.result.trusted, true);
    assert.match(standaloneJson.result.threadId, /^[0-9a-f-]{36}$/i);
    assert.equal(fs.existsSync(brandNewDir), true);
    assert.equal(sendCount, 2);

    const parsedConfig = parseToml(fs.readFileSync(path.join(codexHomeDir, "config.toml"), "utf8"));
    assert.equal(parsedConfig.projects[fs.realpathSync(brandNewDir)].trust_level, "trusted");

    // 相同 requestId 重试全新目录创建必须命中去重缓存
    const standaloneRetry = await mcpClient.callTool({
      name: "create_codex_thread",
      arguments: {
        requestId: standaloneReqId,
        cwd: brandNewDir,
        title: "全新目录首轮任务",
        prompt: "请初始化全新目录工作区",
      },
    });
    const standaloneRetryJson = JSON.parse(standaloneRetry.content[0].text);
    assert.equal(standaloneRetryJson.deduplicated, true);
    assert.equal(sendCount, 2);
  } finally {
    await mcpClient.close();
    await relayServer.stop();
    nativeTools.close();
    await pipeServer.close();
    fs.rmSync(workDir, { recursive: true, force: true });
  }
});

test("ensureProjectTrustedInConfig 安全写入并保留已有 TOML 配置", () => {
  const workDir = createShortWorkDir();
  const codexHomeDir = path.join(workDir, "codex-cfg");
  const targetDir = path.join(workDir, "new-workspace");
  fs.mkdirSync(codexHomeDir, { recursive: true });
  fs.mkdirSync(targetDir, { recursive: true });
  const configPath = path.join(codexHomeDir, "config.toml");
  fs.writeFileSync(configPath, 'model = "gpt-5.4"\n\n[projects."/existing/demo"]\ntrust_level = "trusted"\n', "utf8");

  try {
    const first = ensureProjectTrustedInConfig(targetDir, { env: { CODEX_HOME: codexHomeDir } });
    assert.equal(first.updated, true);
    const parsed = parseToml(fs.readFileSync(configPath, "utf8"));
    assert.equal(parsed.model, "gpt-5.4");
    assert.equal(parsed.projects["/existing/demo"].trust_level, "trusted");
    assert.equal(parsed.projects[fs.realpathSync(targetDir)].trust_level, "trusted");

    const second = ensureProjectTrustedInConfig(targetDir, { env: { CODEX_HOME: codexHomeDir } });
    assert.equal(second.updated, false);
  } finally {
    fs.rmSync(workDir, { recursive: true, force: true });
  }
});

test("伴生中继进程 native-relay-companion.mjs 真实子进程集成测试", async () => {
  const workDir = createShortWorkDir();
  const codexHomeDir = path.join(workDir, "codex");
  fs.mkdirSync(codexHomeDir, { recursive: true });
  const nativePipePath = createTestSocketPath(workDir, "np");
  const relaySockPath = createTestSocketPath(workDir, "rp");
  const executorThreadId = randomUUID();

  fs.writeFileSync(
    path.join(codexHomeDir, "codex-bridge-relay.json"),
    JSON.stringify({ relayThreadId: executorThreadId }, null, 2),
    { mode: 0o600 },
  );

  const pipeServer = await startNativePipeServer(nativePipePath, (rpc) => {
    if (rpc.params.tool === "list_projects") {
      return {
        success: true,
        structuredContent: { projects: [{ projectId: "p-demo", projectKind: "local", hostId: "local", path: workDir }] },
      };
    }
    return { success: false, isError: true, content: [{ type: "text", text: "unexpected" }] };
  });

  const bundledNode = "/Applications/ChatGPT.app/Contents/Resources/cua_node/bin/node";
  const nodeExec = fs.existsSync(bundledNode) ? bundledNode : process.execPath;

  const transport = new StdioClientTransport({
    command: nodeExec,
    args: [path.join(mcpDir, "native-relay-companion.mjs")],
    env: {
      ...process.env,
      CODEX_HOME: codexHomeDir,
      CODEX_APP_TOOLS_PIPE_PATH: nativePipePath,
      CODEX_BRIDGE_RELAY_SOCKET: relaySockPath,
    },
  });

  const client = new Client({ name: "companion-test-client", version: "1.0.0" });
  try {
    await client.connect(transport);
    // 等待伴生进程完成与模拟原生管道连接并创建本地 socket / 命名管道
    const probeClient = new NativeDesktopRelayClient({ socketPath: relaySockPath });
    const deadline = Date.now() + 5000;
    while (!probeClient.isEndpointPresent() && Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 50));
    }
    assert.equal(probeClient.isEndpointPresent(), true);

    const status = await client.callTool({ name: "codex_bridge_relay_status", arguments: {} });
    const parsed = JSON.parse(status.content[0].text);
    assert.equal(parsed.listening, true);
    assert.equal(parsed.probe.ready, true);
    assert.equal(parsed.probe.projectCount, 1);
  } finally {
    await client.close();
    await pipeServer.close();
    fs.rmSync(workDir, { recursive: true, force: true });
  }
});

test("Windows 原生管道直连回退（伴生中继未懒加载时直接命中 Codex 桌面管道）", async () => {
  const workDir = createShortWorkDir();
  const codexHomeDir = path.join(workDir, "codex");
  fs.mkdirSync(codexHomeDir, { recursive: true });
  const nativePipePath = createTestSocketPath(workDir, "direct-np");
  const missingRelaySock = createTestSocketPath(workDir, "missing-rp");
  const executorThreadId = randomUUID();
  const createdThreadId = randomUUID();

  fs.writeFileSync(
    path.join(codexHomeDir, "codex-bridge-relay.json"),
    JSON.stringify({ relayThreadId: executorThreadId }, null, 2),
    { mode: 0o600 },
  );

  const pipeServer = await startNativePipeServer(nativePipePath, (rpc) => {
    if (rpc.params.tool === "list_projects") {
      return {
        success: true,
        structuredContent: {
          projects: [{ projectId: "p-direct", projectKind: "local", hostId: "local", path: workDir, label: "direct" }],
        },
      };
    }
    if (rpc.params.tool === "create_thread") {
      return {
        success: true,
        structuredContent: { threadId: createdThreadId, hostId: "local" },
      };
    }
    return { success: false, isError: true, content: [{ type: "text", text: "unexpected" }] };
  });

  try {
    const relayClient = new NativeDesktopRelayClient({
      env: { ...process.env, CODEX_HOME: codexHomeDir },
      socketPath: missingRelaySock,
      allowWindowsDirectFallback: true,
      discoverDirectPipe: async () => nativePipePath,
    });
    assert.equal(relayClient.isEndpointPresent(), false);

    const ping = await relayClient.ping();
    assert.equal(ping.result.pong, true);
    assert.equal(relayClient.transportMode, "windows-direct");
    assert.equal(relayClient.directPipePath, nativePipePath);

    const created = await relayClient.requestDesktop("create_thread", {
      prompt: "直接新建桌面聊天",
      title: "直连测试",
      target: { type: "project", projectId: "p-direct", environment: { type: "local" } },
    });
    assert.equal(created.result.threadId, createdThreadId);
  } finally {
    await pipeServer.close();
    fs.rmSync(workDir, { recursive: true, force: true });
  }
});
