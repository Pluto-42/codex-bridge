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

**Codex Bridge** is an open-source **Google Antigravity** plugin and skill (`/codex-bridge`) that enables lossless, multi-turn collaboration between **Gemini (in Antigravity)** and your locally authenticated **OpenAI Codex Desktop app / CLI**.

Instead of manually copying prompts across windows or running blind headless subprocesses, **Codex Bridge** lets Gemini send structured UTF-8 handoffs straight into your **visible Codex Desktop chat** for the active local project—so **you, Gemini, and Codex** share a single live conversation thread.

### Key Highlights (v1.3.0)
- **Zero-Dependency Native Desktop Transport (Windows & macOS)**: Built directly on OpenAI's official first-party **`codex queue` + `codex app-server`** commands and automatic discovery of Codex Desktop's bundled `codex` binary—**no Claude Desktop account, no Node.js/MCP setup, no `agent-desktop`, and no OS Accessibility permissions required**.
- **Human-in-the-Loop Shared Chat**: Watch Codex edit files and run commands live in Codex Desktop, interleave your own follow-ups directly in the UI, and let Gemini read both your messages and Codex's verbatim replies on the next turn.
- **Built-In Thread Discovery & Async Dispatch**: Use `threads --cwd` to list every visible desktop chat for a project (including UUID, `chat_url`, active model, and reasoning effort), and use `--no-wait` for long-running experiment jobs that execute in Codex Desktop without blocking Gemini.
- **Lossless UTF-8 Handoffs & Idempotent Deduplication**: Every request is persisted verbatim to `<project>/.codex-bridge/<topic>/turn-NNN-request.md` with SHA-256 verification. Oversized prompts automatically switch to a compact file-path reference so Windows command-line length limits never truncate a handoff, and retries with the same message file deduplicate safely via unique markers.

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

| Priority | Platform | Transport | Visible in Desktop UI | Extra Dependencies | When It Is Used |
| :---: | --- | --- | :---: | :---: | --- |
| **1 (Default)** | **Windows & macOS** | `codex_bridge.py` native queue mode (official `codex queue` + `codex app-server`) | **Yes** | **None (Python 3.10+ only)** | Primary transport everywhere—zero Claude Desktop requirement, zero MCP setup, immune to Windows `EnumWindows` desktop isolation. |
| **2 (Optional)** | **macOS** (`--transport ui`) or dual-account `agent-bridge` MCP | `agent-desktop` UI automation / `agent-bridge` MCP | **Yes** | `agent-desktop` or MCP | Optional on macOS when auto-creating brand-new chats without `--thread-id`, or if you already have both Claude + Codex configured in `agent-bridge` MCP. |
| **3 (Explicit)** | **Windows & macOS** | `codex_bridge.py send --exec` or `worker-relay` MCP | No (Headless) | None | Only when you explicitly want an isolated background run or CLI overrides (`--model`, `--reasoning-effort`, `--sandbox`). |

---

## Quick Start (30 Seconds, Zero Extra Dependencies)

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

> Prerequisites: **Python 3.10+** and a signed-in local **OpenAI Codex Desktop app** (the bridge automatically locates the bundled `codex` binary inside Windows MSIX / `LOCALAPPDATA` / macOS `.app`—no Node.js, MCP, or Claude Desktop required).

### Step 2: Run Self-Check & Discover Visible Project Chats

**Windows (PowerShell):**
```powershell
$env:PYTHONUTF8 = "1"
$bridge = "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\skills\codex-bridge\scripts\codex_bridge.py"

python $bridge check --cwd "E:\your-project"
python $bridge threads --cwd "E:\your-project"
```

**macOS:**
```bash
bridge="$HOME/.gemini/config/plugins/codex-bridge/skills/codex-bridge/scripts/codex_bridge.py"
python3 "$bridge" check --cwd "/path/to/your-project"
python3 "$bridge" threads --cwd "/path/to/your-project"
```

### Step 3: Collaborate via `/codex-bridge`

1. Open the **same local project directory** in both **Antigravity** and **Codex Desktop**.
2. Make sure an existing chat is open in Codex Desktop for that project (with your preferred model and permissions selected).
3. Invoke `/codex-bridge` in Antigravity:
   - *"Use `/codex-bridge` to hand off this implementation spec and file paths to Codex Desktop, then review its full reply."*
   - *"Use `/codex-bridge` with `--no-wait` to dispatch this long GPU benchmark to my Codex Desktop chat and track its progress."*
   - *"Use `/codex-bridge` to read what I just added in Codex Desktop and continue with the next iteration."*
   - *"Use `/codex-bridge` with `--exec` (`--model gpt-6.2-astra --reasoning-effort high --sandbox workspace-write`) to run a standalone headless pass."*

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
│           ├── codex_bridge.py          # Bridge CLI (check / threads / send / history / status / list)
│           └── desktop_bridge.py        # Official codex queue + app-server transport & optional macOS UI
├── plugin.json                          # Antigravity plugin manifest (v1.3.0)
├── README.md                            # Chinese README
├── README_EN.md                         # English README
└── LICENSE                              # MIT License
```

> Tip: Add `.codex-bridge/` to your project's `.gitignore` to keep local handoff artifacts out of version control.

---

## FAQ & Troubleshooting

- **Does v1.3.0 require Claude Desktop or `agent-bridge` MCP?**
  **No.** v1.3.0 talks directly to OpenAI's official `codex queue` and `codex app-server` commands, requiring zero Claude Desktop login, zero Node.js/MCP servers, and zero GUI accessibility permissions on both Windows and macOS.
- **Why not use `agent-desktop` on Windows?**
  Inside Antigravity's Windows command runner, Win32 `EnumWindows` cannot enumerate interactive top-level desktop windows (`APP_NOT_FOUND` / `EnumWindows failed`). Native `codex queue` + `codex app-server` completely avoids window enumeration and works reliably on Windows.
- **Why do I pass `--thread-id` on the first turn?**
  `codex queue` targets an existing desktop conversation. Run `codex_bridge.py threads --cwd "<project>"` once to pick a visible chat UUID; subsequent turns in the same `--session-dir` automatically reuse that thread.
- **What about very long prompts on Windows?**
  Every handoff is written verbatim as UTF-8 to `<session-dir>/turn-NNN-request.md` with its SHA-256 hash. Prompts above the safe CLI threshold (~6,000 chars) automatically deliver a compact header pointing Codex directly to the full UTF-8 file—guaranteeing lossless delivery without hitting Windows command-line limits.

---

## Acknowledgements & License

- Native desktop queueing and transcript reading powered by official OpenAI Codex CLI (`codex queue`, `codex app-server`, `codex exec`).
- Optional macOS local accessibility auto-create transport powered by [`vercel-labs/agent-desktop`](https://github.com/vercel-labs/agent-desktop).
- Released under the [MIT License](./LICENSE).
