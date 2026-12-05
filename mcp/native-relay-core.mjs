import { execFile, spawn } from "node:child_process";
import { randomBytes, randomUUID } from "node:crypto";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { promisify } from "node:util";
import { parse as parseToml, stringify as stringifyToml } from "smol-toml";

const execFileAsync = promisify(execFile);

export const IS_MACOS = process.platform === "darwin";
export const IS_WINDOWS = process.platform === "win32";
export const IS_LINUX = process.platform === "linux";
export const PLATFORM_LABEL = IS_MACOS ? "macOS" : IS_WINDOWS ? "Windows" : IS_LINUX ? "Linux" : process.platform;

export const NATIVE_DISPATCH_METHOD = "tools/call";
export const RELAY_PROTOCOL_VERSION = 1;
export const MAX_REQUEST_FRAME_BYTES = 128 * 1024;
export const MAX_RESPONSE_FRAME_BYTES = 8 * 1024 * 1024;
export const DEFAULT_TIMEOUT_MS = 30000;

const CODEX_DESKTOP_APP_MACOS = "/Applications/ChatGPT.app";
const CODEX_DESKTOP_RESOURCES_MACOS = `${CODEX_DESKTOP_APP_MACOS}/Contents/Resources`;
const RELAY_SOCKET_NAME = "codex-bridge-relay.sock";
const WINDOWS_RELAY_SOCKET = "\\\\.\\pipe\\LOCAL\\codex-bridge-relay";
const RELAY_CONFIG_NAME = "codex-bridge-relay.json";
const LEGACY_UPSTREAM_RELAY_CONFIG_NAME = "native-relay.json";

const DESKTOP_EFFORTS = new Set(["none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"]);

export class NativeRelayError extends Error {
  constructor(message, code, { reachedCompanion = false, boundary, bytes, limit } = {}) {
    super(message);
    this.name = "NativeRelayError";
    this.code = code;
    this.reachedCompanion = reachedCompanion;
    if (boundary !== undefined) this.boundary = boundary;
    if (bytes !== undefined) this.bytes = bytes;
    if (limit !== undefined) this.limit = limit;
  }
}

export function homeDir(env = process.env) {
  return env.HOME ?? env.USERPROFILE ?? os.homedir();
}

export function codexHome(env = process.env) {
  return env.CODEX_HOME ?? path.join(homeDir(env), ".codex");
}

export function relaySocketPath(env = process.env) {
  return env.CODEX_BRIDGE_RELAY_SOCKET ?? (IS_WINDOWS ? WINDOWS_RELAY_SOCKET : path.join(codexHome(env), RELAY_SOCKET_NAME));
}

export function relayConfigPath(env = process.env) {
  return path.join(codexHome(env), RELAY_CONFIG_NAME);
}

export function threadUrl(threadId) {
  return `codex://threads/${encodeURIComponent(threadId)}`;
}

function isRunnable(candidate) {
  if (typeof candidate !== "string" || !candidate || candidate.includes("\0")) return false;
  try {
    if (!fs.existsSync(candidate) || !fs.statSync(candidate).isFile()) return false;
    if (IS_WINDOWS) return true;
    fs.accessSync(candidate, fs.constants.X_OK);
    return true;
  } catch {
    return false;
  }
}

export function hasCodexDesktopApp() {
  return IS_MACOS && fs.existsSync(CODEX_DESKTOP_APP_MACOS);
}

export function resolveCodexBin(explicit, { env = process.env, platform = process.platform, runnable = isRunnable } = {}) {
  const home = homeDir(env);
  const candidates = [explicit, env.CODEX_BRIDGE_BIN, env.CODEX_CLI_PATH, env.CODEX_BIN];

  if (platform === "darwin") {
    candidates.push(
      "/Applications/Codex.app/Contents/Resources/codex",
      "/Applications/Codex.app/Contents/Resources/codex-cli/bin/codex",
      path.join(home, "Applications", "Codex.app", "Contents", "Resources", "codex"),
      `${CODEX_DESKTOP_RESOURCES_MACOS}/codex-cli/CodexCLI.app/Contents/MacOS/codex`,
      `${CODEX_DESKTOP_RESOURCES_MACOS}/codex-cli/bin/codex`,
      `${CODEX_DESKTOP_RESOURCES_MACOS}/codex`,
      path.join(home, "Applications", "ChatGPT.app", "Contents", "Resources", "codex-cli", "bin", "codex"),
      path.join(home, ".codex", ".sandbox-bin", "codex"),
    );
  } else if (platform === "win32") {
    const local = env.LOCALAPPDATA;
    const roaming = env.APPDATA;
    if (local) {
      const versionedRoot = path.join(local, "OpenAI", "Codex", "bin");
      if (fs.existsSync(versionedRoot)) {
        const entries = fs.readdirSync(versionedRoot, { withFileTypes: true })
          .filter((entry) => entry.isDirectory())
          .map((entry) => path.join(versionedRoot, entry.name, "codex.exe"))
          .filter((item) => runnable(item))
          .sort((left, right) => fs.statSync(path.dirname(right)).mtimeMs - fs.statSync(path.dirname(left)).mtimeMs);
        candidates.push(...entries);
      }
      candidates.push(path.join(local, "Programs", "OpenAI", "Codex", "bin", "codex.exe"));
    }
    if (roaming) candidates.push(path.join(roaming, "npm", "codex.cmd"));
    candidates.push(path.join(home, ".codex", ".sandbox-bin", "codex.exe"));
  }

  if (platform !== "win32") {
    candidates.push(
      path.join(home, ".local", "bin", "codex"),
      path.join(home, ".npm-global", "bin", "codex"),
      "/opt/homebrew/bin/codex",
      "/usr/local/bin/codex",
      path.join(home, ".volta", "bin", "codex"),
      path.join(home, ".bun", "bin", "codex"),
      path.join(home, ".cargo", "bin", "codex"),
    );
  }

  const separator = platform === "win32" ? ";" : ":";
  const names = platform === "win32" ? ["codex.exe", "codex.cmd"] : ["codex"];
  for (const dir of (env.PATH ?? "").split(separator).filter(Boolean)) {
    for (const name of names) candidates.push(path.join(dir, name));
  }

  const deferredShim = (candidate) => platform === "win32" && /\.(?:cmd|bat)$/i.test(candidate);
  for (const candidate of candidates) {
    if (candidate && !deferredShim(candidate) && runnable(candidate)) return fs.realpathSync(candidate);
  }
  for (const candidate of candidates) {
    if (candidate && deferredShim(candidate) && runnable(candidate)) return candidate;
  }
  throw new NativeRelayError("未找到本地 codex 可执行文件，请安装 Codex 桌面端或设置 CODEX_BRIDGE_BIN", "CODEX_BIN_NOT_FOUND");
}

/**
 * macOS 上 Codex 桌面端会校验连接其原生管道的进程代码签名，
 * 必须使用 OpenAI 随桌面端一起打包签名的 cua_node 运行伴生中继进程。
 */
export function resolveCodexDesktopNodeBin(
  explicit,
  { env = process.env, platform = process.platform, resourcesDir = CODEX_DESKTOP_RESOURCES_MACOS, runnable = isRunnable } = {},
) {
  const bundledNode = (dir) => path.join(dir, "cua_node", "bin", platform === "win32" ? "node.exe" : "node");
  const vendorRungs = platform === "darwin"
    ? [
        [env.CODEX_MCP_NODE_PATH, "CODEX_MCP_NODE_PATH"],
        [env.CODEX_BROWSER_USE_NODE_PATH, "CODEX_BROWSER_USE_NODE_PATH"],
        [env.CODEX_ELECTRON_RESOURCES_PATH && bundledNode(env.CODEX_ELECTRON_RESOURCES_PATH), "CODEX_ELECTRON_RESOURCES_PATH"],
        [bundledNode(resourcesDir), "Codex Desktop bundle"],
      ]
    : [];

  for (const [candidate, source] of [
    [explicit, "explicit"],
    [env.CODEX_BRIDGE_RELAY_NODE, "CODEX_BRIDGE_RELAY_NODE"],
    [env.CODEX_NATIVE_RELAY_NODE, "CODEX_NATIVE_RELAY_NODE"],
    ...vendorRungs,
  ]) {
    if (candidate && runnable(candidate)) return { path: candidate, source };
  }
  return { path: process.execPath, source: "process.execPath" };
}

export function readRelayConfig(env = process.env) {
  const primary = relayConfigPath(env);
  if (fs.existsSync(primary)) {
    const parsed = JSON.parse(fs.readFileSync(primary, "utf8"));
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed;
  }
  return null;
}

export function writeRelayConfig(config, env = process.env) {
  const file = relayConfigPath(env);
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const temp = path.join(path.dirname(file), `.${RELAY_CONFIG_NAME}.${process.pid}.${randomBytes(4).toString("hex")}.tmp`);
  try {
    fs.writeFileSync(temp, `${JSON.stringify(config, null, 2)}\n`, { mode: 0o600, flag: "wx" });
    fs.renameSync(temp, file);
  } finally {
    if (fs.existsSync(temp)) fs.rmSync(temp, { force: true });
  }
  return file;
}

export function resolveRelayThreadId(env = process.env) {
  const explicit = env.CODEX_BRIDGE_RELAY_ID?.trim() || env.CODEX_RELAY_ID?.trim();
  if (explicit) return { threadId: explicit, source: "env" };

  const ownConfig = readRelayConfig(env);
  if (typeof ownConfig?.relayThreadId === "string" && ownConfig.relayThreadId.trim()) {
    return { threadId: ownConfig.relayThreadId.trim(), source: relayConfigPath(env) };
  }

  const legacyPath = path.join(codexHome(env), LEGACY_UPSTREAM_RELAY_CONFIG_NAME);
  if (fs.existsSync(legacyPath)) {
    const parsed = JSON.parse(fs.readFileSync(legacyPath, "utf8"));
    if (typeof parsed?.relayThreadId === "string" && parsed.relayThreadId.trim()) {
      return { threadId: parsed.relayThreadId.trim(), source: legacyPath };
    }
  }

  throw new NativeRelayError(
    `未配置 Codex 原生中继执行线程，请先运行 node mcp/setup-relay.mjs 完成初始化（配置文件：${relayConfigPath(env)}）`,
    "RELAY_THREAD_UNCONFIGURED",
  );
}

function exactObject(value, keys) {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    && Object.keys(value).every((key) => keys.includes(key));
}

function nonempty(value) {
  return typeof value === "string" && value.trim().length > 0;
}

function optionalText(value) {
  return value === undefined || nonempty(value);
}

function optionalInteger(value, min, max) {
  return value === undefined || (Number.isSafeInteger(value) && value >= min && value <= max);
}

export function validateDesktopOperation(operation, args) {
  let valid = false;
  const modelSettings = () => optionalText(args.model) && (args.thinking === undefined || DESKTOP_EFFORTS.has(args.thinking));
  switch (operation) {
    case "list_projects":
      valid = exactObject(args, []);
      break;
    case "list_threads":
      valid = exactObject(args, ["limit"]) && optionalInteger(args.limit, 1, 50);
      break;
    case "create_thread":
      valid = exactObject(args, ["prompt", "target", "model", "thinking", "title"])
        && nonempty(args.prompt) && optionalText(args.title) && modelSettings()
        && exactObject(args.target, ["type", "projectId", "environment"])
        && args.target.type === "project" && nonempty(args.target.projectId)
        && exactObject(args.target.environment, ["type"]) && args.target.environment.type === "local";
      break;
    case "send_message_to_thread":
      valid = exactObject(args, ["threadId", "prompt", "model", "thinking"])
        && nonempty(args.threadId) && nonempty(args.prompt) && modelSettings();
      break;
    case "read_thread":
      valid = exactObject(args, ["threadId", "hostId", "cursor", "turnLimit", "includeOutputs", "maxOutputCharsPerItem"])
        && nonempty(args.threadId) && (args.hostId === undefined || args.hostId === "local")
        && optionalText(args.cursor) && optionalInteger(args.turnLimit, 1, 10)
        && (args.includeOutputs === undefined || typeof args.includeOutputs === "boolean")
        && optionalInteger(args.maxOutputCharsPerItem, 1, 16000);
      break;
    case "wait_threads":
      valid = exactObject(args, ["targets", "timeoutMs"]) && optionalInteger(args.timeoutMs, 0, 30000)
        && Array.isArray(args.targets) && args.targets.length >= 1 && args.targets.length <= 8
        && args.targets.every((target) => exactObject(target, ["threadId", "hostId", "afterCursor"])
          && nonempty(target.threadId) && (target.hostId === undefined || target.hostId === "local")
          && optionalText(target.afterCursor));
      break;
    case "set_thread_title":
      valid = exactObject(args, ["threadId", "title"]) && nonempty(args.threadId) && nonempty(args.title);
      break;
  }
  if (!valid) throw new NativeRelayError(`不支持或参数无效的 Codex 桌面操作：${operation}`, "RELAY_BAD_REQUEST");
  return args;
}

export function nativeDesktopOperationParams({ executorThreadId, operation, arguments: args }) {
  validateDesktopOperation(operation, args);
  return {
    arguments: args,
    callerSource: "codex",
    callId: `codex-bridge-relay-${randomUUID()}`,
    namespace: "codex_app",
    threadId: executorThreadId,
    tool: operation,
    turnId: `codex-bridge-relay-turn-${randomUUID()}`,
  };
}

export function decodeNativeToolResult(result) {
  if (result?.success !== true || result?.isError === true) {
    const detail = (result?.contentItems ?? result?.content ?? [])
      .filter((item) => typeof item?.text === "string")
      .map((item) => item.text)
      .join("\n")
      .slice(0, 2000);
    throw new NativeRelayError(detail || "Codex 桌面端未确认所请求的原生操作", "NATIVE_DISPATCH_FAILED");
  }
  let decoded = result.structuredContent;
  if (decoded === undefined) {
    const items = result.contentItems ?? result.content;
    if (Array.isArray(items)) {
      const text = items
        .filter((item) => item?.type === "inputText" || item?.type === "text")
        .map((item) => item.text)
        .filter((value) => typeof value === "string")
        .join("\n");
      if (text) {
        try {
          decoded = JSON.parse(text);
        } catch {
          decoded = { text };
        }
      }
    }
  }
  decoded ??= result;
  if (decoded?.isError === true || decoded?.success === false) {
    throw new NativeRelayError("Codex 桌面端拒绝了所请求的原生操作", "NATIVE_DISPATCH_FAILED");
  }
  return decoded;
}

async function readWindowsNativePipeSnapshot(parentPid) {
  if (!Number.isSafeInteger(parentPid) || parentPid <= 0) return null;
  const powershell = path.win32.join(process.env.SystemRoot ?? "C:\\Windows", "System32", "WindowsPowerShell", "v1.0", "powershell.exe");
  const script = String.raw`
$ErrorActionPreference = 'Stop'
$ancestors = @()
$nextProcessId = ${parentPid}
$desktopPids = @()
for ($depth = 0; $depth -lt 5; $depth++) {
  $ancestor = Get-CimInstance Win32_Process -Filter "ProcessId=$nextProcessId"
  if (!$ancestor) { break }
  $ancestors += @{ pid = [int]$ancestor.ProcessId; parentPid = [int]$ancestor.ParentProcessId; executablePath = $ancestor.ExecutablePath }
  if ($ancestor.Name -ieq 'ChatGPT.exe') {
    $desktopPids += [int]$ancestor.ProcessId
    if ($desktopPids.Count -ge 2) { break }
  } elseif ($ancestor.Name -ine 'node.exe' -and $ancestor.Name -ine 'codex.exe') { break }
  $nextProcessId = [int]$ancestor.ParentProcessId
}
$pipes = @()
if ($ancestors.Count -ge 2 -and $desktopPids.Count -gt 0) {
  Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
public static class CodexNativePipeOwner {
  [DllImport("kernel32.dll", SetLastError = true)]
  public static extern bool GetNamedPipeServerProcessId(SafePipeHandle pipe, out uint serverProcessId);
}
'@
  $names = @([System.IO.Directory]::GetFiles('\\.\pipe\') | Where-Object { $_ -match '^\\\\\.\\pipe\\codex-(?:app-tools|browser-use)-[a-zA-Z0-9-]+$' } | Sort-Object | Select-Object -First 128)
  foreach ($pipePath in $names) {
    $client = $null
    try {
      $client = [System.IO.Pipes.NamedPipeClientStream]::new('.', $pipePath.Substring(9), [System.IO.Pipes.PipeDirection]::InOut, [System.IO.Pipes.PipeOptions]::Asynchronous)
      $client.Connect(30)
      $serverProcessId = [uint32]0
      if ([CodexNativePipeOwner]::GetNamedPipeServerProcessId($client.SafePipeHandle, [ref]$serverProcessId) -and $desktopPids -contains [int]$serverProcessId) {
        $pipes += @{ path = $pipePath; serverPid = [int]$serverProcessId }
      }
    } catch {} finally { if ($client) { $client.Dispose() } }
  }
}
@{ pipes = @($pipes) } | ConvertTo-Json -Depth 4 -Compress
`;
  const { stdout } = await execFileAsync(powershell, ["-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script], {
    timeout: 5000, maxBuffer: 128 * 1024, windowsHide: true,
  });
  return stdout.trim() ? JSON.parse(stdout.trim()) : null;
}

async function probeWindowsNativeToolsPipe(socketPath, { env, timeoutMs }) {
  const executorThreadId = resolveRelayThreadId(env).threadId;
  const client = new NativeToolsClient({ env, socketPath, timeoutMs });
  const timer = globalThis.setTimeout(() => client.close(), timeoutMs);
  try {
    const nativeResult = await client.dispatchDesktop({ executorThreadId, operation: "list_projects", arguments: {} });
    return Array.isArray(decodeNativeToolResult(nativeResult)?.projects);
  } finally {
    globalThis.clearTimeout(timer);
    client.close();
  }
}

export async function resolveNativeToolsPipePath({
  env = process.env,
  parentPid = process.ppid,
  platform = process.platform,
  readWindowsSnapshot = readWindowsNativePipeSnapshot,
  probeWindowsPipe = probeWindowsNativeToolsPipe,
  windowsDiscoveryTimeoutMs = 7000,
} = {}) {
  if (env.CODEX_APP_TOOLS_PIPE_PATH) return env.CODEX_APP_TOOLS_PIPE_PATH;
  if (platform !== "win32") return null;

  const deadline = Date.now() + Math.max(1, Math.min(7000, Number(windowsDiscoveryTimeoutMs) || 7000));
  const snapshot = await readWindowsSnapshot(parentPid);
  const candidates = [...new Set((snapshot?.pipes ?? []).map((item) => item?.path).filter(Boolean))].sort();
  for (const candidate of candidates) {
    const remaining = deadline - Date.now();
    if (remaining <= 0) break;
    try {
      if (await probeWindowsPipe(candidate, { env, timeoutMs: Math.min(3000, remaining) })) return candidate;
    } catch {}
  }
  return null;
}

async function readWindowsDesktopAppToolsPipes() {
  const powershell = path.win32.join(process.env.SystemRoot ?? "C:\\Windows", "System32", "WindowsPowerShell", "v1.0", "powershell.exe");
  const script = String.raw`
$ErrorActionPreference = 'Stop'
$desktopPids = @(Get-CimInstance Win32_Process -Filter "Name='ChatGPT.exe' OR Name='Codex.exe'" | ForEach-Object { [int]$_.ProcessId } | Select-Object -Unique)
$pipes = @()
if ($desktopPids.Count -gt 0) {
  Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
public static class CodexDesktopPipeOwner {
  [DllImport("kernel32.dll", SetLastError = true)]
  public static extern bool GetNamedPipeServerProcessId(SafePipeHandle pipe, out uint serverProcessId);
}
'@
  $names = @([System.IO.Directory]::GetFiles('\\.\pipe\') | Where-Object { $_ -match '^\\\\\.\\pipe\\codex-app-tools-[a-zA-Z0-9-]+$' } | Sort-Object | Select-Object -First 64)
  foreach ($pipePath in $names) {
    $client = $null
    try {
      $client = [System.IO.Pipes.NamedPipeClientStream]::new('.', $pipePath.Substring(9), [System.IO.Pipes.PipeDirection]::InOut, [System.IO.Pipes.PipeOptions]::Asynchronous)
      $client.Connect(50)
      $serverProcessId = [uint32]0
      if ([CodexDesktopPipeOwner]::GetNamedPipeServerProcessId($client.SafePipeHandle, [ref]$serverProcessId) -and $desktopPids -contains [int]$serverProcessId) {
        $pipes += @{ path = $pipePath; serverPid = [int]$serverProcessId }
      }
    } catch {} finally { if ($client) { $client.Dispose() } }
  }
}
@{ pipes = @($pipes) } | ConvertTo-Json -Depth 4 -Compress
`;
  const { stdout } = await execFileAsync(powershell, ["-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script], {
    timeout: 5000, maxBuffer: 128 * 1024, windowsHide: true,
  });
  return stdout.trim() ? JSON.parse(stdout.trim()) : null;
}

export async function discoverWindowsDirectNativeToolsPipe({
  env = process.env,
  platform = process.platform,
  readDesktopPipes = readWindowsDesktopAppToolsPipes,
  probeWindowsPipe = probeWindowsNativeToolsPipe,
  timeoutMs = 7000,
} = {}) {
  if (platform !== "win32") return null;
  if (env.CODEX_APP_TOOLS_PIPE_PATH) return env.CODEX_APP_TOOLS_PIPE_PATH;

  const deadline = Date.now() + Math.max(1000, Math.min(7000, Number(timeoutMs) || 7000));
  const snapshot = await readDesktopPipes();
  const candidates = [...new Set((snapshot?.pipes ?? []).map((item) => item?.path).filter(Boolean))].sort();
  for (const candidate of candidates) {
    const remaining = deadline - Date.now();
    if (remaining <= 0) break;
    try {
      if (await probeWindowsPipe(candidate, { env, timeoutMs: Math.min(3000, remaining) })) return candidate;
    } catch {}
  }
  return null;
}

export class NativeToolsClient {
  constructor({
    env = process.env,
    socketPath,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    resolveSocketPath = () => resolveNativeToolsPipePath({ env }),
  } = {}) {
    this.env = env;
    this.socketPath = socketPath ?? env.CODEX_APP_TOOLS_PIPE_PATH ?? null;
    this.explicitSocketPath = socketPath || null;
    this.timeoutMs = timeoutMs;
    this.resolveSocketPath = resolveSocketPath;
    this.socket = null;
    this.connecting = null;
    this.pending = new Map();
    this.nextId = 1;
  }

  async connect() {
    if (this.connecting) return this.connecting;
    if (this.socket && !this.socket.destroyed) return;
    this.connecting = (async () => {
      const targetPath = this.socketPath || await this.resolveSocketPath() || this.env.CODEX_APP_TOOLS_PIPE_PATH;
      this.socketPath = targetPath || null;
      if (!this.socketPath) {
        throw new NativeRelayError(
          "未检测到 CODEX_APP_TOOLS_PIPE_PATH，请确认已通过 Codex 桌面端启动 codex-bridge-relay",
          "NATIVE_PIPE_UNAVAILABLE",
        );
      }
      return new Promise((resolve, reject) => {
        const socket = net.connect({ path: this.socketPath });
        let buffer = Buffer.alloc(0);
        let connected = false;
        let failed = false;

        const fail = (err) => {
          if (failed) return;
          failed = true;
          globalThis.clearTimeout(timer);
          if (!connected) reject(err);
          if (this.socket === socket) this.socket = null;
          if (!this.explicitSocketPath) this.socketPath = null;
          for (const entry of this.pending.values()) {
            if (entry.socket === socket) entry.reject(err);
          }
          socket.destroy();
        };

        const timer = globalThis.setTimeout(() => {
          fail(new NativeRelayError("连接 Codex 桌面原生管道超时", "NATIVE_PIPE_UNAVAILABLE"));
        }, this.timeoutMs);

        socket.on("connect", () => {
          connected = true;
          globalThis.clearTimeout(timer);
          this.socket = socket;
          resolve();
        });

        socket.on("data", (chunk) => {
          buffer = Buffer.concat([buffer, chunk]);
          while (buffer.length >= 4) {
            const length = buffer.readUInt32LE(0);
            if (!length || length > MAX_RESPONSE_FRAME_BYTES) {
              fail(new NativeRelayError(`原生管道返回帧长度异常：${length}`, "NATIVE_BAD_RESPONSE"));
              return;
            }
            if (buffer.length < length + 4) return;
            const raw = buffer.subarray(4, length + 4).toString("utf8");
            buffer = buffer.subarray(length + 4);
            let response;
            try {
              response = JSON.parse(raw);
            } catch {
              fail(new NativeRelayError("Codex 桌面原生管道返回非法 JSON", "NATIVE_BAD_RESPONSE"));
              return;
            }
            const entry = this.pending.get(response?.id);
            if (!entry) continue;
            if (response.error) {
              entry.reject(new NativeRelayError(response.error.message ?? "Codex 桌面原生管道拒绝执行", "NATIVE_DISPATCH_FAILED"));
            } else if (Object.hasOwn(response, "result")) {
              entry.resolve(response.result);
            } else {
              entry.reject(new NativeRelayError("Codex 桌面原生管道缺少 result 字段", "NATIVE_BAD_RESPONSE"));
            }
          }
        });

        socket.on("error", (err) => {
          fail(new NativeRelayError(`Codex 桌面原生管道错误：${err.message}`, connected ? "NATIVE_DELIVERY_UNCONFIRMED" : "NATIVE_PIPE_UNAVAILABLE"));
        });
        socket.on("close", () => {
          fail(new NativeRelayError("Codex 桌面原生管道在确认前关闭", connected ? "NATIVE_DELIVERY_UNCONFIRMED" : "NATIVE_PIPE_UNAVAILABLE"));
        });
      });
    })();
    try {
      await this.connecting;
    } finally {
      this.connecting = null;
    }
  }

  async dispatchDesktop({ executorThreadId, operation, arguments: args }) {
    const params = nativeDesktopOperationParams({ executorThreadId, operation, arguments: args });
    const id = this.nextId++;
    const payload = Buffer.from(JSON.stringify({
      jsonrpc: "2.0",
      id,
      method: this.env.CODEX_NATIVE_RELAY_METHOD ?? NATIVE_DISPATCH_METHOD,
      params,
    }));
    if (payload.length > MAX_REQUEST_FRAME_BYTES) {
      throw new NativeRelayError("请求体超过原生管道帧大小上限", "RELAY_MESSAGE_TOO_LARGE");
    }
    await this.connect();
    const header = Buffer.alloc(4);
    header.writeUInt32LE(payload.length);

    return new Promise((resolve, reject) => {
      const socket = this.socket;
      const finish = (fn, value) => {
        if (!this.pending.delete(id)) return;
        globalThis.clearTimeout(timer);
        fn(value);
      };
      const timer = globalThis.setTimeout(() => {
        finish(reject, new NativeRelayError("Codex 桌面原生操作等待响应超时，消息可能已送达", "NATIVE_DELIVERY_UNCONFIRMED", { reachedCompanion: true }));
      }, this.timeoutMs);

      this.pending.set(id, {
        socket,
        resolve: (value) => finish(resolve, value),
        reject: (err) => finish(reject, err),
      });
      socket.write(Buffer.concat([header, payload]), (err) => {
        if (err) finish(reject, new NativeRelayError(`写入原生管道失败：${err.message}`, "NATIVE_DELIVERY_UNCONFIRMED", { reachedCompanion: true }));
      });
    });
  }

  close() {
    const socket = this.socket;
    this.socket = null;
    if (!this.explicitSocketPath) this.socketPath = null;
    for (const entry of this.pending.values()) {
      entry.reject(new NativeRelayError("原生管道客户端已关闭", "NATIVE_DELIVERY_UNCONFIRMED"));
    }
    this.pending.clear();
    socket?.destroy();
  }
}

function isSocketLive(targetPath) {
  return new Promise((resolve) => {
    const probe = net.connect({ path: targetPath });
    const timer = globalThis.setTimeout(() => done(false), 1000);
    const done = (value) => {
      globalThis.clearTimeout(timer);
      probe.destroy();
      resolve(value);
    };
    probe.on("connect", () => done(true));
    probe.on("error", () => done(false));
  });
}

export class RelaySocketServer {
  constructor({ socketPath, dispatchDesktop, resolveExecutor = () => resolveRelayThreadId(), log = () => {} }) {
    this.socketPath = socketPath;
    this.dispatchDesktop = dispatchDesktop;
    this.resolveExecutor = resolveExecutor;
    this.log = log;
    this.server = null;
    this.started = false;
    this.connections = new Set();
  }

  async start() {
    if (this.started) return this.socketPath;
    if (!IS_WINDOWS) {
      fs.mkdirSync(path.dirname(this.socketPath), { recursive: true });
      if (fs.existsSync(this.socketPath)) {
        if (await isSocketLive(this.socketPath)) {
          throw new NativeRelayError(`另一个中继进程已在监听 ${this.socketPath}`, "RELAY_ALREADY_LISTENING");
        }
        fs.rmSync(this.socketPath, { force: true });
      }
    }

    this.server = net.createServer((socket) => this.#handleConnection(socket));
    await new Promise((resolve, reject) => {
      this.server.once("error", reject);
      const prevMask = IS_WINDOWS ? null : process.umask(0o177);
      try {
        this.server.listen(this.socketPath, () => {
          this.server.off("error", reject);
          resolve();
        });
      } finally {
        if (prevMask !== null) process.umask(prevMask);
      }
    });

    if (!IS_WINDOWS) {
      fs.chmodSync(this.socketPath, 0o600);
    }
    this.started = true;
    this.log(`listening on ${this.socketPath}`);
    return this.socketPath;
  }

  #handleConnection(socket) {
    this.connections.add(socket);
    socket.on("close", () => this.connections.delete(socket));
    socket.setTimeout(DEFAULT_TIMEOUT_MS, () => socket.destroy());
    socket.on("error", (err) => this.log(`socket error: ${err.message}`));

    let buffer = Buffer.alloc(0);
    let handled = false;
    socket.on("data", (chunk) => {
      if (handled) return;
      buffer = Buffer.concat([buffer, chunk]);
      if (buffer.length > MAX_REQUEST_FRAME_BYTES) {
        handled = true;
        this.#reply(socket, { ok: false, v: RELAY_PROTOCOL_VERSION, error: { code: "RELAY_MESSAGE_TOO_LARGE", message: "请求超过长度限制", sent: false } });
        return;
      }
      const index = buffer.indexOf(10);
      if (index < 0) return;
      handled = true;
      const line = buffer.subarray(0, index).toString("utf8");
      buffer = Buffer.alloc(0);
      void this.#handleLine(socket, line);
    });
  }

  async #handleLine(socket, line) {
    let payload;
    try {
      payload = JSON.parse(line);
    } catch (err) {
      this.#reply(socket, { ok: false, v: RELAY_PROTOCOL_VERSION, error: { code: "RELAY_BAD_REQUEST", message: `非法 JSON：${err.message}`, sent: false } });
      return;
    }

    try {
      if (payload?.operation === "ping") {
        const executor = this.resolveExecutor();
        this.#reply(socket, { ok: true, v: RELAY_PROTOCOL_VERSION, operation: "ping", executorThreadId: executor.threadId, result: { pong: true } });
        return;
      }
      validateDesktopOperation(payload?.operation, payload?.arguments ?? {});
      const executor = this.resolveExecutor();
      if (payload.operation === "send_message_to_thread" && payload.arguments.threadId === executor.threadId) {
        throw new NativeRelayError("不能向中继专用执行线程发送用户消息", "RELAY_BAD_REQUEST");
      }
      const nativeResult = await this.dispatchDesktop({
        executorThreadId: executor.threadId,
        operation: payload.operation,
        arguments: payload.arguments ?? {},
      });
      const decoded = decodeNativeToolResult(nativeResult);
      this.#reply(socket, {
        ok: true,
        v: RELAY_PROTOCOL_VERSION,
        operation: payload.operation,
        executorThreadId: executor.threadId,
        result: decoded,
      });
    } catch (err) {
      this.#reply(socket, {
        ok: false,
        v: RELAY_PROTOCOL_VERSION,
        error: {
          code: typeof err?.code === "string" ? err.code : "NATIVE_DISPATCH_FAILED",
          message: err?.message ?? String(err),
          sent: err?.reachedCompanion ? undefined : false,
        },
      });
    }
  }

  #reply(socket, response) {
    if (socket.destroyed) return;
    socket.end(`${JSON.stringify(response)}\n`);
  }

  async stop() {
    for (const socket of this.connections) socket.destroy();
    this.connections.clear();
    const server = this.server;
    this.server = null;
    if (server) {
      await new Promise((resolve) => server.close(() => resolve()));
    }
    if (this.started && !IS_WINDOWS && fs.existsSync(this.socketPath)) {
      fs.rmSync(this.socketPath, { force: true });
    }
    this.started = false;
  }
}

export function isWindowsPipePresent(socketPath) {
  if (typeof socketPath !== "string" || !socketPath.toLowerCase().startsWith("\\\\.\\pipe\\")) return false;
  const target = socketPath.slice("\\\\.\\pipe\\".length).toLowerCase();
  try {
    return fs.readdirSync("\\\\.\\pipe\\").some((entry) => entry.toLowerCase() === target);
  } catch {
    return false;
  }
}

export class NativeDesktopRelayClient {
  constructor({
    env = process.env,
    socketPath = null,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    allowWindowsDirectFallback,
    discoverDirectPipe = (opts) => discoverWindowsDirectNativeToolsPipe(opts),
  } = {}) {
    this.env = env;
    this.socketPath = socketPath ?? relaySocketPath(env);
    this.timeoutMs = timeoutMs;
    this.allowWindowsDirectFallback = allowWindowsDirectFallback
      ?? (IS_WINDOWS && !socketPath && !env.CODEX_BRIDGE_RELAY_SOCKET && env.CODEX_BRIDGE_DIRECT_NATIVE_PIPE !== "0");
    this.discoverDirectPipe = discoverDirectPipe;
    this.directPipePath = null;
    this.transportMode = "relay";
  }

  canUseDirectFallback() {
    return Boolean(this.allowWindowsDirectFallback);
  }

  isEndpointPresent() {
    if (IS_WINDOWS) {
      return isWindowsPipePresent(this.socketPath);
    }
    try {
      return fs.statSync(this.socketPath).isSocket();
    } catch {
      return false;
    }
  }

  async ping(timeoutMs = 5000) {
    if (this.isEndpointPresent()) {
      this.transportMode = "relay";
      return this.#roundTrip({ v: RELAY_PROTOCOL_VERSION, operation: "ping", arguments: {} }, timeoutMs);
    }
    if (this.allowWindowsDirectFallback) {
      return this.#directWindowsRequest("ping", {}, timeoutMs);
    }
    return this.#roundTrip({ v: RELAY_PROTOCOL_VERSION, operation: "ping", arguments: {} }, timeoutMs);
  }

  async requestDesktop(operation, args = {}, { timeoutMs = this.timeoutMs } = {}) {
    validateDesktopOperation(operation, args);
    if (this.isEndpointPresent()) {
      this.transportMode = "relay";
      return this.#roundTrip({ v: RELAY_PROTOCOL_VERSION, operation, arguments: args }, timeoutMs);
    }
    if (this.allowWindowsDirectFallback) {
      return this.#directWindowsRequest(operation, args, timeoutMs);
    }
    return this.#roundTrip({ v: RELAY_PROTOCOL_VERSION, operation, arguments: args }, timeoutMs);
  }

  async #directWindowsRequest(operation, args, timeoutMs) {
    const executor = resolveRelayThreadId(this.env);
    if (operation === "send_message_to_thread" && args.threadId === executor.threadId) {
      throw new NativeRelayError("不能向中继专用执行线程发送用户消息", "RELAY_BAD_REQUEST");
    }

    const attempt = async (allowRediscover) => {
      let pipePath = this.directPipePath;
      if (pipePath && IS_WINDOWS && !isWindowsPipePresent(pipePath)) {
        pipePath = null;
        this.directPipePath = null;
      }
      if (!pipePath) {
        pipePath = await this.discoverDirectPipe({ env: this.env, timeoutMs: Math.min(7000, timeoutMs) });
      }
      if (!pipePath) {
        throw new NativeRelayError(
          `无法连接 Codex 原生中继 ${this.socketPath}，且未检测到运行中的 Codex 桌面端原生管道（codex-app-tools-*）。请确认 Codex 桌面端已启动。`,
          "RELAY_UNREACHABLE",
        );
      }

      const client = new NativeToolsClient({ env: this.env, socketPath: pipePath, timeoutMs });
      try {
        const nativeOp = operation === "ping" ? "list_projects" : operation;
        const nativeArgs = operation === "ping" ? {} : args;
        const nativeResult = await client.dispatchDesktop({
          executorThreadId: executor.threadId,
          operation: nativeOp,
          arguments: nativeArgs,
        });
        const decoded = decodeNativeToolResult(nativeResult);
        this.directPipePath = pipePath;
        this.transportMode = "windows-direct";
        if (operation === "ping") {
          if (!Array.isArray(decoded?.projects)) {
            throw new NativeRelayError("Codex 桌面原生管道探测返回异常", "NATIVE_BAD_RESPONSE");
          }
          return {
            ok: true,
            v: RELAY_PROTOCOL_VERSION,
            operation: "ping",
            executorThreadId: executor.threadId,
            transport: "windows-direct",
            result: { pong: true },
          };
        }
        return {
          ok: true,
          v: RELAY_PROTOCOL_VERSION,
          operation,
          executorThreadId: executor.threadId,
          transport: "windows-direct",
          result: decoded,
        };
      } catch (err) {
        if (allowRediscover && !err?.reachedCompanion && err?.code === "NATIVE_PIPE_UNAVAILABLE") {
          this.directPipePath = null;
          return attempt(false);
        }
        throw err;
      } finally {
        client.close();
      }
    };

    return attempt(true);
  }

  #roundTrip(request, timeoutMs) {
    const line = `${JSON.stringify(request)}\n`;
    if (Buffer.byteLength(line, "utf8") > MAX_REQUEST_FRAME_BYTES) {
      return Promise.reject(new NativeRelayError("消息超过中继帧大小上限", "RELAY_MESSAGE_TOO_LARGE"));
    }
    return new Promise((resolve, reject) => {
      let buffer = Buffer.alloc(0);
      let settled = false;
      let dispatched = false;
      const socket = net.connect({ path: this.socketPath });

      const finish = (fn, value) => {
        if (settled) return;
        settled = true;
        globalThis.clearTimeout(timer);
        socket.destroy();
        fn(value);
      };

      const timer = globalThis.setTimeout(() => {
        finish(
          reject,
          new NativeRelayError(
            dispatched ? `等待 Codex 原生中继响应超时（${timeoutMs}ms）` : `连接 Codex 原生中继超时：${this.socketPath}`,
            dispatched ? "RELAY_TIMEOUT" : "RELAY_UNREACHABLE",
            { reachedCompanion: dispatched },
          ),
        );
      }, timeoutMs);

      socket.on("connect", () => {
        dispatched = true;
        socket.write(line);
      });

      socket.on("data", (chunk) => {
        buffer = Buffer.concat([buffer, chunk]);
        if (buffer.length > MAX_RESPONSE_FRAME_BYTES) {
          finish(reject, new NativeRelayError("中继返回响应超过大小上限", "RESPONSE_TOO_LARGE", { reachedCompanion: true }));
          return;
        }
        const index = buffer.indexOf(10);
        if (index < 0) return;
        let response;
        try {
          response = JSON.parse(buffer.subarray(0, index).toString("utf8"));
        } catch (err) {
          finish(reject, new NativeRelayError(`中继返回非法 JSON：${err.message}`, "RELAY_BAD_RESPONSE", { reachedCompanion: true }));
          return;
        }
        if (response?.ok === true) {
          finish(resolve, response);
          return;
        }
        const err = new NativeRelayError(
          response?.error?.message ?? "Codex 原生中继执行失败",
          response?.error?.code ?? "NATIVE_DISPATCH_FAILED",
          { reachedCompanion: response?.error?.sent !== false },
        );
        finish(reject, err);
      });

      socket.on("error", (err) => {
        finish(
          reject,
          new NativeRelayError(
            `无法连接 Codex 原生中继 ${this.socketPath}：${err.message}。请确认 Codex 桌面端已启动并加载了 codex-bridge-relay`,
            dispatched ? "RELAY_DELIVERY_UNCONFIRMED" : "RELAY_UNREACHABLE",
            { reachedCompanion: dispatched },
          ),
        );
      });

      socket.on("close", () => {
        finish(
          reject,
          new NativeRelayError(
            `Codex 原生中继连接提前关闭：${this.socketPath}`,
            dispatched ? "RELAY_DELIVERY_UNCONFIRMED" : "RELAY_UNREACHABLE",
            { reachedCompanion: dispatched },
          ),
        );
      });
    });
  }
}

async function withAppServerSession(codexBin, { cwd = homeDir(), env = process.env, clientName = "codex-bridge", clientVersion = "1.5.0" } = {}, fn) {
  const proc = spawn(codexBin, ["app-server", "--listen", "stdio://"], {
    cwd,
    env,
    stdio: ["pipe", "pipe", "ignore"],
    windowsHide: true,
  });

  let nextId = 0;
  let buffer = "";
  const pending = new Map();

  proc.stdout.setEncoding("utf8");
  proc.stdout.on("data", (chunk) => {
    buffer += chunk;
    let idx;
    while ((idx = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, idx).trim();
      buffer = buffer.slice(idx + 1);
      if (!line) continue;
      let msg;
      try {
        msg = JSON.parse(line);
      } catch {
        continue;
      }
      if (msg.id !== undefined && pending.has(msg.id)) {
        const entry = pending.get(msg.id);
        pending.delete(msg.id);
        globalThis.clearTimeout(entry.timer);
        if (msg.error) entry.reject(new NativeRelayError(msg.error.message ?? "codex app-server 调用失败", "APP_SERVER_CALL_FAILED"));
        else entry.resolve(msg.result);
      }
    }
  });

  const call = (method, params) => new Promise((resolve, reject) => {
    const id = ++nextId;
    const timer = globalThis.setTimeout(() => {
      pending.delete(id);
      reject(new NativeRelayError(`codex app-server ${method} 超时`, "APP_SERVER_TIMEOUT"));
    }, 20000);
    pending.set(id, { resolve, reject, timer });
    proc.stdin.write(`${JSON.stringify({ id, method, params })}\n`);
  });

  try {
    await call("initialize", {
      clientInfo: { name: clientName, title: "Codex Bridge", version: clientVersion },
      capabilities: { experimentalApi: true },
    });
    proc.stdin.write(`${JSON.stringify({ method: "initialized" })}\n`);
    return await fn(call);
  } finally {
    proc.stdin.end();
    await new Promise((resolve) => {
      const killTimer = globalThis.setTimeout(() => {
        proc.kill("SIGKILL");
        resolve();
      }, 3000);
      proc.once("exit", () => {
        globalThis.clearTimeout(killTimer);
        resolve();
      });
    });
  }
}

function canonicalLocalPath(targetPath) {
  const normalized = IS_WINDOWS && typeof targetPath === "string" && targetPath.startsWith("\\\\?\\")
    ? targetPath.slice(4)
    : targetPath;
  return fs.realpathSync.native(normalized);
}

export function ensureProjectTrustedInConfig(projectPath, { env = process.env } = {}) {
  const canonical = canonicalLocalPath(projectPath);
  const configPath = path.join(codexHome(env), "config.toml");
  fs.mkdirSync(path.dirname(configPath), { recursive: true });

  const original = fs.existsSync(configPath) ? fs.readFileSync(configPath, "utf8") : "";
  const parsed = original.trim() ? parseToml(original) : {};
  parsed.projects ??= {};
  const existing = parsed.projects[canonical];
  if (existing && typeof existing === "object" && existing.trust_level === "trusted") {
    return { configPath, updated: false, projectPath: canonical };
  }

  parsed.projects[canonical] = { ...(existing && typeof existing === "object" ? existing : {}), trust_level: "trusted" };
  const updatedText = `${stringifyToml(parsed).trimEnd()}\n`;
  const verified = parseToml(updatedText);
  if (verified?.projects?.[canonical]?.trust_level !== "trusted") {
    throw new NativeRelayError(`写入受信任项目配置校验失败：${canonical}`, "CONFIG_WRITE_FAILED");
  }

  const backupPath = fs.existsSync(configPath) ? `${configPath}.backup-${randomUUID().slice(0, 8)}` : null;
  if (backupPath) fs.copyFileSync(configPath, backupPath);
  const tempPath = `${configPath}.tmp-${process.pid}-${randomBytes(4).toString("hex")}`;
  try {
    fs.writeFileSync(tempPath, updatedText, { encoding: "utf8", mode: 0o600, flag: "wx" });
    fs.renameSync(tempPath, configPath);
  } catch (err) {
    if (fs.existsSync(tempPath)) fs.rmSync(tempPath, { force: true });
    if (backupPath && fs.existsSync(backupPath)) fs.copyFileSync(backupPath, configPath);
    throw err;
  } finally {
    if (backupPath && fs.existsSync(backupPath)) fs.rmSync(backupPath, { force: true });
  }
  return { configPath, updated: true, projectPath: canonical };
}

function sameNormalizedPath(left, right) {
  try {
    const a = canonicalLocalPath(left);
    const b = canonicalLocalPath(right);
    if (IS_WINDOWS) return a.toLowerCase() === b.toLowerCase();
    return path.relative(a, b) === "";
  } catch {
    return false;
  }
}

export async function createStandaloneDesktopThread(
  codexBin,
  {
    cwd,
    title,
    projectName,
    sandbox = "workspace-write",
    approvalPolicy = "never",
    model,
    trustFolder = true,
    env = process.env,
  },
) {
  const canonical = canonicalLocalPath(cwd);
  let trusted = false;
  if (trustFolder) {
    ensureProjectTrustedInConfig(canonical, { env });
    trusted = true;
  }

  return withAppServerSession(codexBin, { cwd: canonical, env, clientName: "codex-bridge-create", clientVersion: "1.5.0" }, async (call) => {
    let projectId = null;
    let projectCreated = false;
    try {
      const listed = await call("project/list", { limit: 200 });
      const projects = listed?.data ?? listed?.projects ?? [];
      const matched = projects.find((item) =>
        Array.isArray(item?.roots) && item.roots.some((root) => typeof root?.path === "string" && sameNormalizedPath(root.path, canonical)),
      );
      if (matched?.id) {
        projectId = matched.id;
      } else {
        const created = await call("project/create", {
          idempotencyKey: randomUUID(),
          name: projectName || path.basename(canonical),
          roots: [{ path: canonical }],
        });
        projectId = created?.project?.id ?? null;
        projectCreated = Boolean(projectId);
      }
    } catch {
      projectId = null;
    }

    const started = await call("thread/start", {
      cwd: canonical,
      ...(projectId ? { projectId } : {}),
      approvalPolicy,
      sandbox,
      ...(model ? { model } : {}),
    });
    const threadId = started?.thread?.id;
    if (!threadId) {
      throw new NativeRelayError("codex app-server 未返回新建线程 ID", "THREAD_CREATE_FAILED");
    }
    if (title) {
      await call("thread/name/set", { threadId, name: title });
    }
    try {
      await call("thread/unsubscribe", { threadId });
    } catch {}
    return { threadId, projectId, cwd: canonical, projectCreated, trusted };
  });
}

export async function bootstrapRelayThread(codexBin, { cwd = homeDir(), env = process.env, name = "Codex Bridge Relay (internal executor, do not open)" } = {}) {
  return withAppServerSession(codexBin, { cwd, env, clientName: "codex-bridge-setup", clientVersion: "1.5.0" }, async (call) => {
    const started = await call("thread/start", { cwd, approvalPolicy: "never", sandbox: "read-only" });
    const threadId = started?.thread?.id;
    if (!threadId) throw new NativeRelayError("codex app-server 未返回线程 ID", "RELAY_BOOTSTRAP_FAILED");
    try {
      await call("thread/name/set", { threadId, name });
    } catch {}
    try {
      await call("thread/unsubscribe", { threadId });
    } catch {}
    const configFile = writeRelayConfig({
      ...readRelayConfig(env),
      relayThreadId: threadId,
      createdAt: new Date().toISOString(),
    }, env);
    return { threadId, configPath: configFile };
  });
}
