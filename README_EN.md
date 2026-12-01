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
  <img src="https://img.shields.io/badge/version-1.2.0-4F46E5?style=flat-square" alt="Version 1.2.0" />
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS-0EA5E9?style=flat-square" alt="Windows | macOS" />
  <img src="https://img.shields.io/badge/host-Google%20Antigravity-6366F1?style=flat-square" alt="Google Antigravity" />
  <img src="https://img.shields.io/badge/target-OpenAI%20Codex-10B981?style=flat-square" alt="OpenAI Codex" />
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-334155?style=flat-square" alt="MIT License" /></a>
</p>

---

## What Is Codex Bridge?

**Codex Bridge** is an open-source **Google Antigravity** plugin and skill (`/codex-bridge`) that enables lossless, multi-turn collaboration between **Gemini (in Antigravity)** and your locally authenticated **OpenAI Codex Desktop app / CLI**.

Instead of manually copying prompts across windows or running blind headless subprocesses, **Codex Bridge** lets Gemini send structured UTF-8 handoffs straight into your **visible Codex Desktop chat** for the active local project—so **you, Gemini, and Codex** share a single live conversation thread.

### Key Highlights
- **Human-in-the-Loop Shared Chat**: Watch Codex edit files and run commands live in Codex Desktop, interleave your own follow-ups directly in the UI, and let Gemini read both your messages and Codex's verbatim replies on the next turn.
- **Cross-Platform Channel Routing (Windows & macOS)**: Automatically prefers **`agent-bridge` MCP** (`@minhspark/codex-mcp-bridge`) on both Windows and macOS, keeps **`codex_bridge.py` + `agent-desktop`** as a zero-MCP macOS fallback, and supports explicit **`--exec` headless CLI** runs when requested.
- **Lossless UTF-8 Handoff Envelopes**: Preserves exact user quotes, constraints, file paths, and line ranges in `<project>/.codex-bridge/<topic>/` with SHA-256 verification—eliminating shell-escaping corruption and summary drift.
- **Idempotent Delivery & Clear Boundaries**: Uses fresh UUID `requestId` / delivery receipts to prevent duplicate sends after timeouts, and never silently falls back to an invisible headless CLI session without telling you.

---

## How It Works

### 1. 4-Step Collaboration Loop

<p align="center">
  <img src="./assets/workflow.svg" alt="Codex Bridge 4-Step Usage Workflow" width="100%" />
</p>

### 2. Cross-Platform Architecture

<p align="center">
  <img src="./assets/architecture.svg" alt="Codex Bridge Cross-Platform Architecture" width="100%" />
</p>

---

## Cross-Platform Channel Matrix

| Priority | Platform | Transport | Visible in Desktop UI | When It Is Used |
| :---: | --- | --- | :---: | --- |
| **1 (Default)** | **Windows & macOS** | `agent-bridge` MCP (`@minhspark/codex-mcp-bridge`) | **Yes** | Recommended everywhere; **required on Windows** for visible Desktop chats (bypasses terminal `EnumWindows` desktop isolation). |
| **2 (Fallback)** | **macOS Only** | `codex_bridge.py` + `agent-desktop` | **Yes** | Lightweight zero-MCP option on macOS using Accessibility API + `codex app-server`; supports creating new chats and `Fork chat`. |
| **3 (Explicit)** | **Windows & macOS** | `codex_bridge.py send --exec` or `worker-relay` MCP | No (Headless) | Only when you explicitly want an isolated background run or CLI overrides (`--model`, `--reasoning-effort`, `--sandbox`). |

---

## Quick Start

### Step 1: Install the Plugin in Antigravity

Clone this repository into `~/.gemini/config/plugins/codex-bridge`:

**Windows (PowerShell):**
```powershell
git clone https://github.com/Pluto-42/codex-bridge.git "$env:USERPROFILE\.gemini\config\plugins\codex-bridge"
```

**macOS:**
```bash
git clone https://github.com/Pluto-42/codex-bridge.git "$HOME/.gemini/config/plugins/codex-bridge"
```

> Prerequisites: **Python 3.10+** and a signed-in local **OpenAI Codex Desktop app** (with bundled Codex CLI).

### Step 2: Set Up the Desktop Transport

#### Option A: Windows & macOS Recommended (`agent-bridge` MCP)

1. Install **Node.js 22.13+** (on Windows: `winget install --id OpenJS.NodeJS.LTS --exact`).
2. Run the interactive installer once in your normal terminal:
   ```powershell
   # Windows PowerShell
   npx.cmd -y @minhspark/codex-mcp-bridge@latest
   ```
   ```bash
   # macOS
   npx -y @minhspark/codex-mcp-bridge@latest
   ```
3. **Restart both Codex Desktop and Antigravity** so the newly registered `agent-bridge` and `codex-native-relay` MCP servers load.
4. *(Optional, for background `worker-relay`)* Authorize a project directory:
   ```powershell
   bridge-projects.cmd allow-project "D:\path\to\your-project"
   ```

#### Option B: macOS Lightweight Fallback (`agent-desktop`, no Node MCP needed)

1. Install `agent-desktop` on your `PATH` (e.g. `npm install -g agent-desktop`).
2. Grant **Accessibility** permission to your Antigravity host app in **System Settings → Privacy & Security → Accessibility**.
3. Verify the local environment:
   ```bash
   python3 "$HOME/.gemini/config/plugins/codex-bridge/skills/codex-bridge/scripts/codex_bridge.py" check
   ```

### Step 3: Collaborate via `/codex-bridge`

1. Open the **same local project directory** in both **Antigravity** and **Codex Desktop**.
2. When using `agent-bridge` MCP, make sure an existing chat is open in Codex Desktop for that project (with your preferred model and permissions selected).
3. Invoke `/codex-bridge` in Antigravity:
   - *"Use `/codex-bridge` to hand off this implementation spec and file paths to Codex Desktop, then review its full reply."*
   - *"Use `/codex-bridge` to read what I just added in Codex Desktop and continue with the next iteration."*
   - *"Use `/codex-bridge` with `--exec` (`--model gpt-6.2-astra --reasoning-effort high --sandbox workspace-write`) to run a standalone coding pass."*

---

## Repository Layout

```text
codex-bridge/
├── assets/
│   ├── hero-banner.jpg                  # README hero visual
│   ├── architecture.svg                 # Cross-platform routing architecture
│   └── workflow.svg                     # 4-step usage workflow
├── skills/
│   └── codex-bridge/
│       ├── SKILL.md                     # Core /codex-bridge skill instructions
│       ├── references/
│       │   └── handoff-protocol.md      # Lossless UTF-8 handoff envelope spec
│       └── scripts/
│           ├── codex_bridge.py          # Bridge CLI (check / send / history / status / list)
│           └── desktop_bridge.py        # macOS agent-desktop & codex app-server client
├── plugin.json                          # Antigravity plugin manifest (v1.2.0)
├── README.md                            # Chinese README
├── README_EN.md                         # English README
└── LICENSE                              # MIT License
```

> Tip: Add `.codex-bridge/` to your project's `.gitignore` to keep local handoff artifacts out of version control.

---

## FAQ & Troubleshooting

- **Why not use `agent-desktop` on Windows?**
  Inside Antigravity's Windows command runner, Win32 `EnumWindows` cannot enumerate interactive top-level desktop windows (`APP_NOT_FOUND` / `EnumWindows failed`). Using `agent-bridge` MCP routes natively through the host sidecar and works reliably on Windows.
- **`agent_bridge_status` returns `ANTIGRAVITY_SENDER_UNVERIFIED`:**
  Make sure your Antigravity conversation is opened inside an **active project workspace** (not a workspace-less chat) and that you have restarted Antigravity after installing `@minhspark/codex-mcp-bridge`.
- **`list_agent_tasks` returns empty:**
  `agent-bridge` intentionally continues only existing Codex Desktop chats (`createsConversations: false`). Open the same project folder in Codex Desktop and create a chat first.

---

## Acknowledgements & License

- Cross-platform MCP desktop handoff powered by [`buidangminh23/codex-mcp-bridge`](https://github.com/buidangminh23/codex-mcp-bridge) (`@minhspark/codex-mcp-bridge`).
- macOS local accessibility desktop transport powered by [`vercel-labs/agent-desktop`](https://github.com/vercel-labs/agent-desktop).
- Released under the [MIT License](./LICENSE).
