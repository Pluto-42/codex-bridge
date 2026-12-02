import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parse as parseToml, stringify as stringifyToml } from "smol-toml";

import {
  IS_MACOS,
  IS_WINDOWS,
  PLATFORM_LABEL,
  bootstrapRelayThread,
  codexHome,
  isWindowsPipePresent,
  readRelayConfig,
  relayConfigPath,
  relaySocketPath,
  resolveCodexBin,
  resolveCodexDesktopNodeBin,
} from "./native-relay-core.mjs";

const SERVER_NAME = process.env.CODEX_BRIDGE_RELAY_NAME ?? "codex-bridge-relay";
const REQUIRED_ENV_VARS = ["CODEX_APP_TOOLS_PIPE_PATH", "HOME", "USERPROFILE", "CODEX_HOME"];

const currentDir = path.dirname(fileURLToPath(import.meta.url));
const companionEntry = path.resolve(currentDir, "native-relay-companion.mjs");

function runCodex(codexBin, args) {
  return execFileSync(codexBin, args, { encoding: "utf8", stdio: "pipe", windowsHide: true }).trim();
}

function getRegisteredServer(codexBin) {
  try {
    return JSON.parse(runCodex(codexBin, ["mcp", "get", SERVER_NAME, "--json"]));
  } catch (err) {
    const text = `${err?.stderr ?? ""}\n${err?.stdout ?? ""}\n${err?.message ?? ""}`;
    if (text.includes(`No MCP server named '${SERVER_NAME}' found`)) return null;
    throw err;
  }
}

function ensureEnvVarsInConfigToml(configPath, serverName, requiredVars) {
  const original = fs.readFileSync(configPath, "utf8");
  const parsed = parseToml(original);
  const currentEntry = parsed?.mcp_servers?.[serverName];
  if (!currentEntry || typeof currentEntry !== "object") {
    throw new Error(`未在 ${configPath} 中找到 [mcp_servers.${serverName}]`);
  }

  const existingVars = Array.isArray(currentEntry.env_vars) ? currentEntry.env_vars : [];
  const merged = [...new Set([...existingVars, ...requiredVars])];
  if (merged.length === existingVars.length) return false;

  const backupPath = `${configPath}.backup-${randomUUID().slice(0, 8)}`;
  fs.copyFileSync(configPath, backupPath);

  currentEntry.env_vars = merged;
  const updated = `${stringifyToml(parsed).trimEnd()}\n`;
  const reparsed = parseToml(updated);
  const verifiedVars = reparsed?.mcp_servers?.[serverName]?.env_vars ?? [];
  for (const key of requiredVars) {
    if (!verifiedVars.includes(key)) {
      throw new Error(`TOML 校验未通过：缺少 env_vars 项 ${key}`);
    }
  }

  const tempPath = `${configPath}.tmp-${process.pid}`;
  try {
    fs.writeFileSync(tempPath, updated, { encoding: "utf8", mode: 0o600, flag: "wx" });
    fs.renameSync(tempPath, configPath);
  } catch (err) {
    if (fs.existsSync(tempPath)) fs.rmSync(tempPath, { force: true });
    fs.copyFileSync(backupPath, configPath);
    throw err;
  } finally {
    fs.rmSync(backupPath, { force: true });
  }
  return true;
}

async function main() {
  const args = new Set(process.argv.slice(2));
  const codexBin = resolveCodexBin(process.env.CODEX_BRIDGE_BIN);
  const configToml = path.join(codexHome(), "config.toml");

  if (args.has("--status")) {
    const entry = getRegisteredServer(codexBin);
    const relayConfig = readRelayConfig();
    const runtime = resolveCodexDesktopNodeBin();
    const socket = relaySocketPath();
    console.log(JSON.stringify({
      platform: PLATFORM_LABEL,
      codexBin,
      serverName: SERVER_NAME,
      registered: Boolean(entry),
      entry,
      recommendedNodeRuntime: runtime,
      relayConfigPath: relayConfigPath(),
      relayThreadId: relayConfig?.relayThreadId ?? null,
      socketPath: socket,
      socketExists: IS_WINDOWS ? isWindowsPipePresent(socket) : fs.existsSync(socket),
    }, null, 2));
    return;
  }

  if (args.has("--remove")) {
    const entry = getRegisteredServer(codexBin);
    if (entry) {
      runCodex(codexBin, ["mcp", "remove", SERVER_NAME]);
    }
    const socket = relaySocketPath();
    if (!IS_WINDOWS && fs.existsSync(socket)) fs.rmSync(socket, { force: true });
    if (fs.existsSync(relayConfigPath())) fs.rmSync(relayConfigPath(), { force: true });
    console.log(JSON.stringify({ status: "removed", serverName: SERVER_NAME }, null, 2));
    return;
  }

  if (!fs.existsSync(companionEntry)) {
    throw new Error(`找不到伴生中继脚本：${companionEntry}`);
  }

  const runtime = resolveCodexDesktopNodeBin();
  const existing = getRegisteredServer(codexBin);
  const needsRegister = !existing
    || existing.transport?.type !== "stdio"
    || existing.transport?.command !== runtime.path
    || JSON.stringify(existing.transport?.args ?? []) !== JSON.stringify([companionEntry]);

  if (needsRegister) {
    if (existing) runCodex(codexBin, ["mcp", "remove", SERVER_NAME]);
    runCodex(codexBin, ["mcp", "add", SERVER_NAME, "--", runtime.path, companionEntry]);
  }

  let envVarsUpdated = false;
  if (IS_MACOS || IS_WINDOWS) {
    envVarsUpdated = ensureEnvVarsInConfigToml(configToml, SERVER_NAME, REQUIRED_ENV_VARS);
  }

  const verified = getRegisteredServer(codexBin);
  const verifiedEnvVars = verified?.transport?.env_vars ?? [];
  if ((IS_MACOS || IS_WINDOWS) && !verifiedEnvVars.includes("CODEX_APP_TOOLS_PIPE_PATH")) {
    throw new Error(`Codex 读取回来的 ${SERVER_NAME} 缺少 CODEX_APP_TOOLS_PIPE_PATH 透传配置`);
  }

  let relayThreadId = readRelayConfig()?.relayThreadId ?? null;
  let bootstrapped = false;
  if (!relayThreadId && !args.has("--no-bootstrap")) {
    const result = await bootstrapRelayThread(codexBin);
    relayThreadId = result.threadId;
    bootstrapped = true;
  }

  console.log(JSON.stringify({
    status: "ok",
    platform: PLATFORM_LABEL,
    serverName: SERVER_NAME,
    nodeRuntime: runtime,
    companionEntry,
    registeredOrUpdated: needsRegister,
    envVarsUpdated,
    relayThreadId,
    bootstrapped,
    relayConfigPath: relayConfigPath(),
    socketPath: relaySocketPath(),
    nextStep: "若 Codex 桌面端当前正在运行，请重启一次 Codex 桌面端，使其拉起 codex-bridge-relay 并建立原生管道监听。",
  }, null, 2));
}

await main();
