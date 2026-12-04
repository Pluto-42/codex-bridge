<p align="center">
  <img src="./assets/hero-banner.jpg" alt="Codex Bridge — Google Antigravity (Gemini) ↔ OpenAI Codex Desktop & CLI" width="100%" />
</p>

<h1 align="center">Codex Bridge</h1>

<p align="center">
  <strong>让 Google Antigravity（Gemini）与本机 OpenAI Codex 桌面端在同一个可见聊天中无损协作</strong>
</p>

<p align="center">
  <a href="./README.md"><strong>简体中文</strong></a> · <a href="./README_EN.md">English</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-1.5.0-4F46E5?style=flat-square" alt="Version 1.5.0" />
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS-0EA5E9?style=flat-square" alt="Windows | macOS" />
  <img src="https://img.shields.io/badge/host-Google%20Antigravity-6366F1?style=flat-square" alt="Google Antigravity" />
  <img src="https://img.shields.io/badge/target-OpenAI%20Codex-10B981?style=flat-square" alt="OpenAI Codex" />
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-334155?style=flat-square" alt="MIT License" /></a>
</p>

---

## 简介

**Codex Bridge** 是面向 **Google Antigravity** 的开源插件与技能（`/codex-bridge`），融合**插件内置原生中继 MCP** 与**零配置官方 `codex queue` + `codex app-server` 原生队列**双引擎，让 **Gemini（Antigravity）** 与本机已登录的 **OpenAI Codex 桌面端 / CLI** 在同一个可见聊天中无损协作。

### v1.5.0 核心亮点

- **自主新建目录与零干扰打开新可见聊天**：
  - Gemini 可直接针对**本地尚不存在的目录**或**从未在 Codex 桌面端打开过的文件夹**创建目录、自动写入受信任项目配置（免去手动点击 `Trust folder`）、向 Codex 桌面端注册项目并立即启动新的可见聊天，全程无抢占鼠标与窗口焦点。
  - 通道 1A（`create_codex_thread` 支持 `createDir`、`trustFolder`、`projectName`、`sandbox`）与通道 1B（`codex_bridge.py send --create-dir --new-chat --title ...`）双通道同步支持。
- **双原生引擎，全程零抢占鼠标与窗口焦点**：
  - **插件内置 MCP（`codex-bridge_codex-desktop` + `codex-bridge-relay`）**：直接通信 Codex 桌面端原生工具管道（`CODEX_APP_TOOLS_PIPE_PATH`），支持**新建目录并启动新桌面可见聊天**（`create_codex_thread`）、续发已有聊天、按需覆盖 `model`/`thinking` 并持久化 `requestId` 去重回执，单插件自包含，无需外部全局 MCP 包，也不要求 Claude Desktop 账号。
  - **Python 命令行桥接（`codex_bridge.py` + `app-server` + `relay` / `queue`）**：支持自动检测原生中继与官方 `codex queue`，在无 Node/MCP 环境下同样零依赖开箱即用，无需系统辅助功能权限。
- **人机同频的可见聊天**：Gemini 发出的交接直接进入 Codex 桌面端对应项目的真实聊天窗口，你可以在界面中实时观看文件改动、命令输出与思考过程，随时亲自插话补充，三方共享同一条上下文。
- **聊天一键发现与长任务异步投递**：`codex_bridge.py threads --cwd` 一键列出当前项目所有可见桌面聊天（含 `thread_id`、`chat_url`、模型与推理强度）；`send --no-wait` 支持长耗时实验任务即投即返，后续随时通过 `history` 或重跑 `send` 收口回复。
- **无损 UTF-8 交接与超长文本保护**：原文逐字保存至 `.codex-bridge/<topic>/turn-NNN-request.md` 并记录 SHA-256；队列模式下超长正文（约 6000 字符以上）自动切换为原文文件路径引用，绕过 Windows 命令行长度限制。
- **上游协议同步追踪**：通过 [mcp/upstream-manifest.json](./mcp/upstream-manifest.json) 与 [mcp/sync-upstream.mjs](./mcp/sync-upstream.mjs) 跟踪上游 `buidangminh23/codex-mcp-bridge` 原生管道演进。

---

## 工作原理

### 1. 四步日常协作闭环

<p align="center">
  <img src="./assets/workflow.svg" alt="Codex Bridge 4-Step Usage Workflow" width="100%" />
</p>

### 2. 跨平台架构与自动路由

<p align="center">
  <img src="./assets/architecture.svg" alt="Codex Bridge Cross-Platform Architecture" width="100%" />
</p>

<details>
<summary>查看双引擎交互时序图（Mermaid）</summary>

```mermaid
sequenceDiagram
    autonumber
    actor User as 开发者
    participant AGY as Antigravity (Gemini)<br/>/codex-bridge
    participant MCP as 插件内置 MCP<br/>(codex-desktop-mcp.mjs)
    participant CLI as 零配置原生队列<br/>(codex_bridge.py)
    participant Codex as Codex 桌面端<br/>(原生工具管道 / queue_1.sqlite)

    User->>AGY: 调用 /codex-bridge 委派或咨询任务
    alt 通道 1A：内置原生中继已就绪（支持后台新建聊天）
        AGY->>MCP: create_codex_thread / send_to_codex_thread
        MCP->>Codex: 经本地 0600 Socket 与伴生中继直连原生管道
    else 通道 1B：零配置开箱即用（Windows & macOS）
        AGY->>CLI: threads --cwd 定位已有聊天 UUID
        CLI->>Codex: 官方 codex queue 投递（超长自动引用原文文件）
    end
    Codex-->>User: 桌面端实时展示消息与回复（无抢占鼠标与焦点）
    opt 人类随时介入
        User->>Codex: 直接在 Codex 桌面端补充要求或微调
    end
    AGY->>Codex: read_codex_thread / history 读取完整回复与新增历史
```

</details>

---

## 跨平台通道矩阵

| 优先级 | 适用平台 | 使用通道 | 桌面前端可见 | 零抢占鼠标与焦点 | 后台新建桌面聊天 | 额外依赖 |
| :---: | --- | --- | :---: | :---: | :---: | --- |
| **1A（功能完整）** | **Windows & macOS** | 插件内置 `codex-desktop` MCP + `codex-bridge-relay` | **是** | **是** | **支持（含自主新建目录）** | Node.js 22.13+（一次性初始化） |
| **1B（命令行桥接）** | **Windows & macOS** | `codex_bridge.py`（官方 `app-server` + `relay` / `codex queue`） | **是** | **是** | **支持（`--create-dir --new-chat`）** | **无（仅 Python 3.10+）** |
| **2（可选回退）** | **仅 macOS** | `codex_bridge.py --transport ui` | **是** | 否（激活窗口） | 支持 | `agent-desktop` + 辅助功能权限 |
| **3（显式无头）** | **Windows & macOS** | `codex_bridge.py send --exec` | 否（后台独立） | **是** | 独立后台线程 | 无 |

---

## 快速开始

### 第一步：克隆插件到 Antigravity

**macOS：**
```bash
git clone https://github.com/Pluto-42/codex-bridge.git "$HOME/.gemini/config/plugins/codex-bridge"
```

**Windows（PowerShell）：**
```powershell
git clone https://github.com/Pluto-42/codex-bridge.git "$env:USERPROFILE\.gemini\config\plugins\codex-bridge"
```

> 基础前提：**Python 3.10+** 与本机已登录的 **OpenAI Codex 桌面端**（Windows MSIX / `LOCALAPPDATA` 与 macOS `.app` 内置 `codex` 均会自动发现）。

### 第二步：按需启用通道

#### 零配置立即可用（通道 1B：官方原生队列，Windows & macOS 通用）

无需安装任何额外依赖，直接自检并列出当前项目的可见聊天：

```bash
# macOS / Linux（Windows PowerShell 使用 python 并设置 $env:PYTHONUTF8 = "1"）
bridge="$HOME/.gemini/config/plugins/codex-bridge/skills/codex-bridge/scripts/codex_bridge.py"
python3 "$bridge" check --cwd "/path/to/your-project"
python3 "$bridge" threads --cwd "/path/to/your-project"
```

#### 启用插件内置 MCP（通道 1A：支持后台新建桌面聊天与模型原生 MCP 调用）

需 **Node.js 22.13+**，执行一次依赖安装与 Codex 伴生中继注册：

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

完成后**重启一次 Codex 桌面端**，Antigravity 会自动读取插件根目录的 `mcp_config.json` 加载 `codex-bridge_codex-desktop` MCP。

### 第三步：测试与日常命令

```bash
# 1. 测试插件内置 MCP 与原生管道伴生中继
npm --prefix "$HOME/.gemini/config/plugins/codex-bridge/mcp" test
node "$HOME/.gemini/config/plugins/codex-bridge/mcp/setup-relay.mjs" --status

# 2. 同步或检查上游 buidangminh23/codex-mcp-bridge 协议变化
node "$HOME/.gemini/config/plugins/codex-bridge/mcp/sync-upstream.mjs" --fetch

# 3. 命令行自动新建目录并打开新桌面可见聊天
python3 "$bridge" send \
  --cwd "/path/to/brand-new-project" \
  --create-dir \
  --new-chat \
  --title "新项目初始化" \
  --sandbox workspace-write \
  --message-file "/path/to/handoff.md"

# 4. 命令行原生队列续发已有聊天（长任务可加 --no-wait 立即返回 queued 回执）
python3 "$bridge" send \
  --cwd "/path/to/project" \
  --session-dir "/path/to/project/.codex-bridge/feature-x" \
  --thread-id "<UUID>" \
  --sandbox workspace-write \
  --message-file "/path/to/project/.codex-bridge/feature-x/turn-001-input.md"

# 5. 读取桌面聊天新增历史（--after 传上一轮的 codex_turn_id）
python3 "$bridge" history \
  --session-dir "/path/to/project/.codex-bridge/feature-x" \
  --after "<last_codex_turn_id>" \
  --output "/path/to/project/.codex-bridge/feature-x/history.json"
```

---

## 仓库结构

| 路径 | 用途 |
| --- | --- |
| `plugin.json` | Antigravity 插件清单（`v1.5.0`） |
| `mcp_config.json` | Antigravity 自动加载的内置 MCP 声明（`${PLUGIN_ROOT}` / `${PLUGIN_DATA}`） |
| `mcp/codex-desktop-mcp.mjs` | Antigravity 侧内置 MCP 服务器（7 个桌面聊天工具与持久化 `requestId` 回执） |
| `mcp/native-relay-companion.mjs` | Codex 桌面端侧伴生中继 MCP（对接 `CODEX_APP_TOOLS_PIPE_PATH`） |
| `mcp/native-relay-core.mjs` | 跨平台原生管道协议层、签名 Node 解析与本地 Socket 传输 |
| `mcp/setup-relay.mjs` | 跨平台一键注册 / 查询 / 卸载 Codex 伴生中继脚本 |
| `mcp/sync-upstream.mjs` | 上游协议源码拉取与版本对比脚本 |
| `mcp/upstream-manifest.json` | 上游协议同步版本与文件映射清单 |
| `mcp/test/relay-and-mcp.test.mjs` | 原生管道、伴生中继与 MCP 服务器端到端集成测试 |
| `skills/codex-bridge/SKILL.md` | Antigravity `/codex-bridge` 技能核心路由与操作指令 |
| `skills/codex-bridge/references/handoff-protocol.md` | 双智能体无损交接信封规范 |
| `skills/codex-bridge/scripts/codex_bridge.py` | 零配置主桥接 CLI（`check` / `threads` / `send` / `history` / `status` / `list`） |
| `skills/codex-bridge/scripts/desktop_bridge.py` | 官方 `app-server`、原生中继 Socket、`codex queue` 传输层与可选 macOS UI 回退 |
| `skills/codex-bridge/scripts/test_desktop_bridge.py` | Python 原生中继、目录自动创建与线程初始化集成测试 |

> 提示：在业务项目中使用本技能时，建议将 `.codex-bridge/` 加入项目的 `.gitignore`。

---

## 常见问题（FAQ）

<details>
<summary><strong>1. 需要安装外部 <code>@minhspark/codex-mcp-bridge</code> 或登录 Claude Desktop 吗？</strong></summary>

完全不需要。通道 1A 已将所需的原生中继与 MCP 服务器裁剪内置到本插件内，不校验 Claude 账号；通道 1B 直接调用 OpenAI 官方自带的 `codex queue` 与 `codex app-server`，连 Node.js 都不需要即可在 Windows 和 macOS 上开箱使用。

</details>

<details>
<summary><strong>2. 通道 1A（内置 MCP）与通道 1B（官方 <code>codex queue</code>）有什么区别？</strong></summary>

两条通道在收发消息时都完全在后台运行，不会抢占鼠标或窗口焦点，对话都实时可见，且均已支持针对全新本地目录自动建目录、信任项目并开启新的桌面可见聊天。通道 1A 通过插件内置 MCP 提供结构化工具调用、持久化 `requestId` 去重与可选 `model`/`thinking` 参数；通道 1B 通过 Python 脚本直接驱动，支持 `--no-wait` 异步投递长实验任务与超长正文自动转文件引用，未启动原生中继时仍可零依赖直连官方 `codex queue`。

</details>

<details>
<summary><strong>3. 长交接正文（例如数万字）在 Windows 下会超过命令行长度限制吗？</strong></summary>

不会。`codex_bridge.py` 始终先将完整 UTF-8 原文保存至 `<session-dir>/turn-NNN-request.md` 并计算 SHA-256；一旦超过约 6000 字符安全阈值，队列消息自动改发精简头部与原文绝对路径，由 Codex 直接读取本地完整文件。

</details>

<details>
<summary><strong>4. 为什么桌面模式下默认不通过 CLI 强制覆写模型？</strong></summary>

桌面聊天默认沿用该聊天窗口自身的模型、推理强度与权限设置（可用 `threads` 查看当前配置）。如需临时覆盖，可使用通道 1A 的 `model`/`thinking` 参数，或在后台独立场景下显式使用 `--exec --model ... --reasoning-effort ...`。

</details>

---

## 致谢与协议

- 零配置桌面队列与历史读取能力基于 OpenAI 官方 Codex CLI（`codex queue`、`codex app-server`、`codex exec`）。
- 插件内置原生管道中继协议参考开源项目 [`buidangminh23/codex-mcp-bridge`](https://github.com/buidangminh23/codex-mcp-bridge)（MIT License）。
- 可选 macOS 本地桌面辅助功能回退依托开源项目 [`vercel-labs/agent-desktop`](https://github.com/vercel-labs/agent-desktop)。
- 本项目基于 [MIT License](./LICENSE) 开源。
