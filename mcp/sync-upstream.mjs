import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const mcpDir = path.dirname(fileURLToPath(import.meta.url));
const pluginRoot = path.resolve(mcpDir, "..");
const manifestPath = path.join(mcpDir, "upstream-manifest.json");
const cacheDir = path.join(pluginRoot, ".codex-bridge", "upstream-cache");

function git(args, cwd) {
  return execFileSync("git", args, { cwd, encoding: "utf8", stdio: "pipe" }).trim();
}

function main() {
  const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
  const fetchMode = process.argv.includes("--fetch");

  fs.mkdirSync(path.dirname(cacheDir), { recursive: true });
  if (!fs.existsSync(path.join(cacheDir, ".git"))) {
    if (!fetchMode) {
      console.log(JSON.stringify({
        status: "not_fetched",
        syncedVersion: manifest.syncedVersion,
        syncedAt: manifest.syncedAt,
        upstreamRepo: manifest.upstreamRepo,
        hint: "运行 node mcp/sync-upstream.mjs --fetch 拉取上游最新协议源码并对比差异。",
      }, null, 2));
      return;
    }
    git(["clone", "--depth", "1", manifest.upstreamRepo, cacheDir], pluginRoot);
  } else if (fetchMode) {
    git(["pull", "--ff-only"], cacheDir);
  }

  const upstreamPkg = JSON.parse(fs.readFileSync(path.join(cacheDir, "package.json"), "utf8"));
  const upstreamCommit = git(["rev-parse", "--short", "HEAD"], cacheDir);
  const trackedReport = manifest.trackedFiles.map((item) => {
    const upstreamFile = path.join(cacheDir, item.upstream);
    const exists = fs.existsSync(upstreamFile);
    const stat = exists ? fs.statSync(upstreamFile) : null;
    return {
      upstream: item.upstream,
      local: item.local,
      existsInUpstream: exists,
      upstreamBytes: stat?.size ?? 0,
      notes: item.notes,
    };
  });

  console.log(JSON.stringify({
    status: "checked",
    syncedVersion: manifest.syncedVersion,
    upstreamVersion: upstreamPkg.version,
    upstreamCommit,
    needsSync: upstreamPkg.version !== manifest.syncedVersion,
    cacheDir,
    trackedFiles: trackedReport,
  }, null, 2));
}

main();
