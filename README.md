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
  <img src="https://img.shields.io/badge/version-1.2.0-4F46E5?style=flat-square" alt="Version 1.2.0" />
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS-0EA5E9?style=flat-square" alt="Windows | macOS" />
  <img src="https://img.shields.io/badge/host-Google%20Antigravity-6366F1?style=flat-square" alt="Google Antigravity" />
  <img src="https://img.shields.io/badge/target-OpenAI%20Codex-10B981?style=flat-square" alt="OpenAI Codex" />
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-334155?style=flat-square" alt="MIT License" /></a>
</p>

---

## 这是什么？

**Codex Bridge** 是一个面向 **Google Antigravity** 的开源插件与 Skill（`/codex-bridge`），用来打通 **Gemini（Antigravity）** 与你本机已登录的 **OpenAI Codex 桌面端 / CLI** 之间的双智能体协作闭环。

在日常研发中，很多开发者习惯让 **Gemini 负责全局规划、代码审查、实验统筹与文档汇总**，让 **Codex 负责深度编码实现与定向排错**。但手动在两个应用之间复制粘贴不仅繁琐，还容易丢失文件路径、约束条件或发生多轮上下文漂移；而纯命令行后台调用（`codex exec`）又无法在 Codex 桌面端实时看到过程和介入讨论。

**Codex Bridge 解决的核心问题：**
- **人机同频的可见聊天**：Gemini 发出的交接直接进入你本机 **Codex 桌面端**对应项目的真实聊天窗口，你可以在前端实时看到 diff、命令执行和思考过程，并随时亲自插话补充，三方（你 + Gemini + Codex）共享同一条上下文。
- **跨平台双通道自动路由**：一套 `/codex-bridge` Skill 同时兼容 **Windows** 与 **macOS**——优先走跨平台 `agent-bridge` MCP，macOS 未装 MCP 时无缝回退至 `agent-desktop` 本地桌面脚本，需要覆写模型或后台批处理时支持显式 `--exec` 无头模式。
- **无损 UTF-8 交接与溯源**：长任务书、代码片段、约束与文件路径统一以 UTF-8 Markdown 信封落盘到 `.codex-bridge/<topic>/`，避免终端引号转义损坏、截断或摘要失真，并记录 SHA-256 校验值与会话 UUID。
- **防重复发送与安全边界**：基于唯一 `requestId` / 消息指纹去重，超时时先查回执不盲目重发；不擅自静默切到无头模式，严格尊重当前项目的权限边界。

---

## 工作原理一览

### 1. 四步日常协作闭环

<p align="center">
  <img src="./assets/workflow.svg" alt="Codex Bridge 4-Step Usage Workflow" width="100%" />
</p>

### 2. 跨平台架构与自动路由

<p align="center">
  <img src="./assets/architecture.svg" alt="Codex Bridge Cross-Platform Architecture" width="100%" />
</p>

<details>
<summary>查看交互时序图（Mermaid）</summary>

```mermaid
sequenceDiagram
    autonumber
    actor User as 开发者（你）
    participant AGY as Antigravity (Gemini)<br/>/codex-bridge
    participant Router as 桥接通道<br/>(agent-bridge MCP / codex_bridge.py)
    participant Codex as Codex 桌面端<br/>(本地项目聊天)

    User->>AGY: 调用 /codex-bridge 委派或咨询任务
    AGY->>AGY: 将完整 UTF-8 交接信封落盘到 .codex-bridge/
    AGY->>Router: 检查状态并定位当前项目的目标聊天 UUID
    Router->>Codex: 投递交接消息（携带唯一 requestId / 原文路径）
    Codex-->>User: 在桌面端前端实时展示消息、改码与回复
    opt 人类随时介入
        User->>Codex: 直接在 Codex 桌面端补充要求或微调
    end
    AGY->>Router: 读取完整回复与新增历史（read_agent_task / history）
    Router-->>AGY: 返回逐字完整上下文（含你的补充与 Codex 回复）
    AGY-->>User: 汇总审查结果或继续发起下一轮协作
```

</details>

---

## 跨平台通道矩阵

`/codex-bridge` 会根据运行平台与当前环境按以下优先级自动路由：

| 优先级 | 适用平台 | 使用通道 | 桌面前端可见 | 典型场景 |
| :---: | --- | --- | :---: | --- |
| **1（默认优先）** | **Windows & macOS** | `agent-bridge` MCP（`@minhspark/codex-mcp-bridge`） | **是** | 跨平台主力方案；**Windows 上实现桌面可见聊天的必需通道**（绕过终端会话无法枚举 Windows 顶层窗口的限制）。 |
| **2（macOS 回退）** | **仅 macOS** | `codex_bridge.py` + `agent-desktop` | **是** | Mac 端零 MCP 轻量方案，通过系统辅助功能权限 + `codex app-server` 驱动桌面端，支持自动新建聊天与 `Fork chat`。 |
| **3（显式无头）** | **Windows & macOS** | `codex_bridge.py send --exec` 或 `worker-relay` MCP | 否（后台独立） | 明确需要独立后台运行、命令行指定 `--model` / `--reasoning-effort` / `--sandbox`，或无桌面环境时使用。 |

---

## 快速开始

### 第一步：安装本插件到 Antigravity

将本仓库克隆到 Antigravity 的全局插件目录 `~/.gemini/config/plugins/codex-bridge`：

**Windows（PowerShell）：**
```powershell
git clone https://github.com/Pluto-42/codex-bridge.git "$env:USERPROFILE\.gemini\config\plugins\codex-bridge"
```

**macOS：**
```bash
git clone https://github.com/Pluto-42/codex-bridge.git "$HOME/.gemini/config/plugins/codex-bridge"
```

> 通用前提：已安装 **Python 3.10+**，本机已安装并登录 **OpenAI Codex 桌面端（及内置 Codex CLI）**。

---

### 第二步：配置桌面通道（按你的操作系统二选一）

#### 方案 A：Windows & macOS 通用推荐（安装 `agent-bridge` MCP）

1. 确保已安装 **Node.js 22.13+**（Windows 可用 `winget install --id OpenJS.NodeJS.LTS --exact` 升级）。
2. 在**普通交互式终端**运行一次安装与自动配置：

   **Windows（PowerShell）：**
   ```powershell
   npx.cmd -y @minhspark/codex-mcp-bridge@latest
   ```

   **macOS：**
   ```bash
   npx -y @minhspark/codex-mcp-bridge@latest
   ```
3. **重启一次 Codex 桌面端与 Antigravity**（让双方加载新注册的 `agent-bridge` / `codex-native-relay` MCP）。
4. （可选，仅后台 `worker-relay` 需要）为项目目录授权：
   ```powershell
   # Windows 使用 bridge-projects.cmd，macOS 使用 bridge-projects
   bridge-projects.cmd allow-project "D:\path\to\your-project"
   ```

#### 方案 B：macOS 轻量备选（不装 Node / MCP，仅用 `agent-desktop`）

1. 安装 `agent-desktop` 并加入 `PATH`（例如 `npm install -g agent-desktop`）。
2. 在 **系统设置 → 隐私与安全性 → 辅助功能** 中，为运行 Gemini / Antigravity 的宿主应用授予权限。
3. 运行自检确认输出 `"status": "ok"`：
   ```bash
   python3 "$HOME/.gemini/config/plugins/codex-bridge/skills/codex-bridge/scripts/codex_bridge.py" check
   ```

---

### 第三步：在 Antigravity 中开始使用

1. 在 **Antigravity** 和 **Codex 桌面端**同时打开**同一个本地项目根目录**。
2. 若走 `agent-bridge` MCP，先在 Codex 桌面端该项目中打开或新建一个聊天，并选好期望的模型/推理强度与权限。
3. 在 Antigravity 对话中直接输入 `/codex-bridge` 搭配你的意图即可！

---

## 使用示例

### 在 Antigravity 对话中直接调用

- **委派编码任务并由 Gemini 复审**：
  > `/codex-bridge` 把刚才确认的实现方案、文件路径和单元测试约束完整交接给当前项目的 Codex 桌面聊天，等它完成后把完整回复带回来一起复核。
- **多轮续接（自动纳入你在桌面端补充的话）**：
  > `/codex-bridge` 先读一下我刚才在 Codex 桌面聊天里补充的内容和 Codex 的最新回复，再把下一轮重构建议发过去。
- **显式要求后台无头运行并指定模型**：
  > `/codex-bridge` 用 `--exec` 后台模式调用本机 Codex（模型 `gpt-6.2-astra`，推理强度 `high`，`workspace-write`）帮我实现模块并跑通 `pytest`。

### 在终端直接调用 `codex_bridge.py`

支持 macOS 本地桌面模式，也支持 Windows / macOS 显式 `--exec` 无头模式：

```bash
bridge="$HOME/.gemini/config/plugins/codex-bridge/skills/codex-bridge/scripts/codex_bridge.py"

# 1. 环境自检（无头模式加 --exec）
python3 "$bridge" check
python3 "$bridge" check --exec

# 2. 发送 UTF-8 消息文件（macOS 桌面模式；Windows 或后台模式加 --exec）
python3 "$bridge" send \
  --cwd "/path/to/project" \
  --session-dir "/path/to/project/.codex-bridge/feature-x" \
  --message-file "/path/to/project/.codex-bridge/feature-x/draft-request.md"

# 3. 读取桌面聊天新增历史（--after 传上一轮的 codex_turn_id）
python3 "$bridge" history \
  --session-dir "/path/to/project/.codex-bridge/feature-x" \
  --after "<last_codex_turn_id>" \
  --output "/path/to/project/.codex-bridge/feature-x/history.json"

# 4. 查看当前项目已绑定的会话与状态
python3 "$bridge" list --root "/path/to/project"
python3 "$bridge" status --session-dir "/path/to/project/.codex-bridge/feature-x"
```

---

## 仓库结构

```text
codex-bridge/
├── assets/
│   ├── hero-banner.jpg                  # 项目主视觉图
│   ├── architecture.svg                 # 跨平台架构与自动路由图
│   └── workflow.svg                     # 四步多轮协作流程图
├── skills/
│   └── codex-bridge/
│       ├── SKILL.md                     # Antigravity /codex-bridge 技能核心指令
│       ├── references/
│       │   └── handoff-protocol.md      # 双智能体无损交接信封规范
│       └── scripts/
│           ├── codex_bridge.py          # 主桥接 CLI（check / send / history / status / list）
│           └── desktop_bridge.py        # macOS agent-desktop & codex app-server 历史客户端
├── plugin.json                          # Antigravity 插件清单（v1.2.0）
├── README.md                            # 中文说明文档
├── README_EN.md                         # English Documentation
└── LICENSE                              # MIT 开源协议
```

> 提示：在你的业务项目中使用本技能时，建议将 `.codex-bridge/` 加入项目的 `.gitignore`，避免本地交接记录被误提交。

---

## 常见问题（FAQ）

<details>
<summary><strong>1. Windows 上为什么不能直接用 <code>codex_bridge.py send</code>（不带 <code>--exec</code>）操作桌面端？</strong></summary>

在 Antigravity 的 Windows 工具执行终端中，Win32 `EnumWindows` 无法枚举当前用户的交互式顶层桌面窗口，会导致 `agent-desktop` 报 `EnumWindows failed` 或 `APP_NOT_FOUND`。因此 Windows 上统一通过 `agent-bridge` MCP（基于宿主原生通信与用户级 relay）驱动 Codex 桌面端，已实测稳定可用。

</details>

<details>
<summary><strong>2. 调用 <code>agent_bridge_status</code> 提示 <code>ANTIGRAVITY_SENDER_UNVERIFIED</code> 怎么办？</strong></summary>

`agent-bridge` 的安全校验要求当前 Antigravity 对话**必须隶属于一个已打开的本地项目工作区**（用于核对 `projectId` 和 `cwd` 并与 Codex 桌面端的同一项目配对）。请先在 Antigravity 中打开具体项目文件夹再开启对话；若刚装完 MCP，确保已重启一次 Antigravity 与 Codex 桌面端。

</details>

<details>
<summary><strong>3. 为什么 <code>list_agent_tasks</code> 为空，或者前端没看到自动新建聊天？</strong></summary>

`agent-bridge` 的原生桌面交接出于安全边界默认不凭空创建新对话（`createsConversations: false`）。请先在 Codex 桌面端打开同一项目目录并新建一个聊天，之后 `/codex-bridge` 即可向该聊天持续收发消息。

</details>

<details>
<summary><strong>4. 为什么桌面模式下不能用命令行强制指定模型（如 <code>--model</code>）？</strong></summary>

桌面聊天统一沿用 Codex 桌面窗口自身选择的模型、推理强度和权限设置。如果想在桌面前端看到对话，请直接在 Codex 桌面聊天的下拉菜单中切换目标模型；仅在需要后台自动化覆写参数时，才显式使用 `--exec --model ... --reasoning-effort ...`。

</details>

---

## 致谢与协议

- 跨平台 MCP 桌面桥接能力依托开源项目 [`buidangminh23/codex-mcp-bridge`](https://github.com/buidangminh23/codex-mcp-bridge)（`@minhspark/codex-mcp-bridge`）。
- macOS 本地桌面 UI 自动化通道依托开源项目 [`vercel-labs/agent-desktop`](https://github.com/vercel-labs/agent-desktop)。
- 本项目基于 [MIT License](./LICENSE) 开源。
