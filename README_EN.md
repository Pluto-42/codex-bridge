<p align="center">
  <img src="./assets/hero-banner.jpg" alt="Codex Bridge — Google Antigravity (Gemini) ↔ OpenAI Codex Desktop & CLI" width="100%" />
</p>

<h1 align="center">Codex Bridge</h1>

<p align="center">
  <strong>Connect Google Antigravity (Gemini) and your local OpenAI Codex Desktop / CLI in the same visible conversation</strong>
</p>

<p align="center">
  <a href="./README.md">简体中文</a> · <a href="./README_EN.md"><strong>English</strong></a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-1.3.0-4F46E5?style=flat-square" alt="Version 1.3.0" />
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS-0EA5E9?style=flat-square" alt="Windows | macOS" />
  <img src="https://img.shields.io/badge/host-Google%20Antigravity-6366F1?style=flat-square" alt="Google Antigravity" />
  <img src="https://img.shields.io/badge/target-OpenAI%20Codex-10B981?style=flat-square" alt="OpenAI Codex" />
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-334155?style=flat-square" alt="MIT License" /></a>
</p>

---

## What Is Codex Bridge?

**Codex Bridge** is an open-source **Google Antigravity** plugin and skill (`/codex-bridge`) with a **bundled MCP server and Codex Desktop native relay**. It lets **Gemini (in Antigravity)** create, continue, and read **visible Codex Desktop chats** in your local project without moving the mouse or stealing window focus.

### Key Highlights
- **Zero Mouse or Focus Stealing**: Communicates directly with Codex Desktop's native tools pipe (`CODEX_APP_TOOLS_PIPE_PATH`) through a local companion relay. Messages appear live in Codex Desktop while you keep working uninterrupted.
- **Self-Contained Plugin**: Ships its own `mcp_config.json`, Antigravity MCP server (`mcp/codex-desktop-mcp.mjs`), and Codex companion relay (`mcp/native-relay-companion.mjs`)—no external global MCP package, no Claude Desktop account requirement, and no manual edits to Antigravity's `config.json`.
- **Full Desktop Chat Control**: Supports `codex_bridge_status`, `list_codex_projects`, `list_codex_threads`, `create_codex_thread`, `send_to_codex_thread`, `read_codex_thread`, and `read_codex_delivery`.
- **Lossless UTF-8 Handoffs & Idempotency**: Persists delivery receipts by UUID `requestId` to prevent duplicate sends after timeouts.
- **Upstream Protocol Tracking**: Includes `mcp/upstream-manifest.json` and `mcp/sync-upstream.mjs` to track protocol updates from `buidangminh23/codex-mcp-bridge`.

---

## Cross-Platform Channel Matrix

| Priority | Platform | Transport | Visible in Desktop UI | Steals Mouse / Focus |
| :---: | --- | --- | :---: | :---: |
| **1 (Default)** | **Windows & macOS** | Bundled `codex-desktop` MCP + `codex-bridge-relay` | **Yes** | **No** |
| **2 (Compat)** | **Windows & macOS** | External `agent-bridge` MCP | **Yes** | **No** |
| **3 (Fallback)** | **macOS Only** | `codex_bridge.py` + `agent-desktop` | **Yes** | Activates window |
| **4 (Explicit)** | **Windows & macOS** | `codex_bridge.py send --exec` | No (Headless) | **No** |

---

## Quick Start

### Step 1: Clone the Plugin

```bash
# macOS
git clone https://github.com/Pluto-42/codex-bridge.git "$HOME/.gemini/config/plugins/codex-bridge"
```

```powershell
# Windows PowerShell
git clone https://github.com/Pluto-42/codex-bridge.git "$env:USERPROFILE\.gemini\config\plugins\codex-bridge"
```

> Prerequisites: **Node.js 22.13+**, **Python 3.10+**, and a signed-in local **OpenAI Codex Desktop app**.

### Step 2: Install Bundled MCP Dependencies and Register the Codex Relay

```bash
# macOS
npm --prefix "$HOME/.gemini/config/plugins/codex-bridge/mcp" install
node "$HOME/.gemini/config/plugins/codex-bridge/mcp/setup-relay.mjs"
```

```powershell
# Windows PowerShell
npm --prefix "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\mcp" install
node "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\mcp\setup-relay.mjs"
```

`setup-relay.mjs` registers `codex-bridge-relay` in `~/.codex/config.toml` (using Codex Desktop's OpenAI-signed `cua_node` on macOS with `CODEX_APP_TOOLS_PIPE_PATH` in `env_vars`) and bootstraps a dedicated executor thread ID in `~/.codex/codex-bridge-relay.json`.

**Restart Codex Desktop once** so it starts `codex-bridge-relay`. Antigravity automatically discovers `mcp_config.json` from the plugin root.

### Step 3: Verify and Test

```bash
node "$HOME/.gemini/config/plugins/codex-bridge/mcp/setup-relay.mjs" --status
npm --prefix "$HOME/.gemini/config/plugins/codex-bridge/mcp" test
```

### Syncing Upstream Protocol Changes

```bash
node "$HOME/.gemini/config/plugins/codex-bridge/mcp/sync-upstream.mjs" --fetch
```

---

## Acknowledgements & License

- Codex Desktop native relay protocol adapted from [`buidangminh23/codex-mcp-bridge`](https://github.com/buidangminh23/codex-mcp-bridge) (MIT License).
- macOS accessibility fallback powered by [`vercel-labs/agent-desktop`](https://github.com/vercel-labs/agent-desktop).
- Released under the [MIT License](./LICENSE).
