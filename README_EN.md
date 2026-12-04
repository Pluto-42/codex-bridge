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
  <img src="https://img.shields.io/badge/version-1.5.0-4F46E5?style=flat-square" alt="Version 1.5.0" />
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS-0EA5E9?style=flat-square" alt="Windows | macOS" />
  <img src="https://img.shields.io/badge/host-Google%20Antigravity-6366F1?style=flat-square" alt="Google Antigravity" />
  <img src="https://img.shields.io/badge/target-OpenAI%20Codex-10B981?style=flat-square" alt="OpenAI Codex" />
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-334155?style=flat-square" alt="MIT License" /></a>
</p>

---

## What Is Codex Bridge?

**Codex Bridge** is an open-source **Google Antigravity** plugin and skill (`/codex-bridge`) combining two zero-focus-stealing native transports so **Gemini (in Antigravity)** and your locally authenticated **OpenAI Codex Desktop app / CLI** collaborate inside the exact same visible chat thread.

### Key Highlights (v1.5.0)

- **Autonomous New-Folder & Visible Chat Creation**:
  - Gemini can target a **brand-new non-existent folder** or a local directory never opened in Codex Desktop before: automatically creates the directory, registers it as a trusted project (no manual `Trust folder` prompt), creates the desktop project and visible thread via official `codex app-server`, and dispatches the first prompt immediately with zero mouse or focus stealing.
  - Available in both Channel 1A (`create_codex_thread` with `createDir`, `trustFolder`, `projectName`, `sandbox`) and Channel 1B (`codex_bridge.py send --create-dir --new-chat --title ...`).
- **Dual Native Zero-Interference Engines (No Mouse or Focus Stealing)**:
  - **Bundled MCP Server (`codex-bridge_codex-desktop` + `codex-bridge-relay`)**: Talks directly to Codex Desktop's native tools pipe (`CODEX_APP_TOOLS_PIPE_PATH`). Supports **autonomous new-folder & visible chat creation** (`create_codex_thread`), continuing existing chats, optional `model`/`thinking` overrides, and persistent `requestId` deduplication—fully self-contained inside the plugin with zero Claude Desktop requirement.
  - **Python CLI Transport (`codex_bridge.py` + `codex app-server` + `relay` / `codex queue`)**: Auto-detects the local native relay socket for instant new-chat activation, and also works out of the box with **Python 3.10+ only** over official `codex queue`—no Node.js, no MCP setup, no Claude Desktop, and no OS Accessibility permissions.
- **Human-in-the-Loop Shared Chat**: Watch Codex edit files and run commands live in Codex Desktop, interleave your own messages directly in the UI, and let Gemini read both your follow-ups and Codex's verbatim replies.
- **Thread Discovery & Async Dispatch**: Run `codex_bridge.py threads --cwd` to list visible desktop chats with UUIDs, `chat_url`, active model, and reasoning effort; pass `--no-wait` for long-running jobs so Codex executes asynchronously while Gemini tracks progress.
- **Lossless UTF-8 Handoffs & Oversized Prompt Safety**: Requests are persisted verbatim to `<project>/.codex-bridge/<topic>/turn-NNN-request.md` with SHA-256 verification. Prompts beyond the safe CLI threshold (~6,000 chars) automatically switch to a compact file-path reference so Windows command-line limits never truncate a handoff.
- **Upstream Protocol Tracking**: Includes `mcp/upstream-manifest.json` and `mcp/sync-upstream.mjs` to track native pipe updates from `buidangminh23/codex-mcp-bridge`.

---

## Cross-Platform Channel Matrix

| Priority | Platform | Transport | Visible in Desktop UI | Zero Mouse / Focus Stealing | Background Chat Creation | Extra Dependencies |
| :---: | --- | --- | :---: | :---: | :---: | --- |
| **1A (Full MCP)** | **Windows & macOS** | Bundled `codex-desktop` MCP + `codex-bridge-relay` | **Yes** | **Yes** | **Yes (incl. new folders)** | Node.js 22.13+ (one-time setup) |
| **1B (CLI Bridge)** | **Windows & macOS** | `codex_bridge.py` (official `app-server` + `relay` / `queue`) | **Yes** | **Yes** | **Yes (`--create-dir --new-chat`)** | **None (Python 3.10+ only)** |
| **2 (Optional)** | **macOS Only** | `codex_bridge.py --transport ui` | **Yes** | No (activates window) | Yes | `agent-desktop` + Accessibility |
| **3 (Explicit)** | **Windows & macOS** | `codex_bridge.py send --exec` | No (Headless) | **Yes** | Separate CLI thread | None |

---

## Quick Start

### Step 1: Clone the Plugin into Antigravity

```bash
# macOS
git clone https://github.com/Pluto-42/codex-bridge.git "$HOME/.gemini/config/plugins/codex-bridge"
```

```powershell
# Windows PowerShell
git clone https://github.com/Pluto-42/codex-bridge.git "$env:USERPROFILE\.gemini\config\plugins\codex-bridge"
```

> Prerequisites: **Python 3.10+** and a signed-in local **OpenAI Codex Desktop app** (bundled `codex` binaries inside Windows MSIX / `LOCALAPPDATA` and macOS `.app` are auto-discovered).

### Step 2: Choose Your Transport

#### Option A: Zero-Config Official Queue (Works Immediately on Windows & macOS)

```bash
# macOS / Linux (Windows PowerShell: python with $env:PYTHONUTF8 = "1")
bridge="$HOME/.gemini/config/plugins/codex-bridge/skills/codex-bridge/scripts/codex_bridge.py"
python3 "$bridge" check --cwd "/path/to/your-project"
python3 "$bridge" threads --cwd "/path/to/your-project"
```

#### Option B: Enable Bundled MCP Server (Adds Background Chat Creation & Native MCP Tools)

Requires **Node.js 22.13+**:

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

**Restart Codex Desktop once** so it launches `codex-bridge-relay`. Antigravity automatically discovers `mcp_config.json` from the plugin root.

### Step 3: Verify & Sync Upstream

```bash
npm --prefix "$HOME/.gemini/config/plugins/codex-bridge/mcp" test
node "$HOME/.gemini/config/plugins/codex-bridge/mcp/setup-relay.mjs" --status
node "$HOME/.gemini/config/plugins/codex-bridge/mcp/sync-upstream.mjs" --fetch
```

---

## Acknowledgements & License

- Zero-dependency desktop queueing and transcript reading powered by official OpenAI Codex CLI (`codex queue`, `codex app-server`, `codex exec`).
- Bundled native-relay protocol adapted from [`buidangminh23/codex-mcp-bridge`](https://github.com/buidangminh23/codex-mcp-bridge) (MIT License).
- Optional macOS accessibility fallback powered by [`vercel-labs/agent-desktop`](https://github.com/vercel-labs/agent-desktop).
- Released under the [MIT License](./LICENSE).
