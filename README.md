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
  <img src="https://img.shields.io/badge/version-1.3.0-4F46E5?style=flat-square" alt="Version 1.3.0" />
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS-0EA5E9?style=flat-square" alt="Windows | macOS" />
  <img src="https://img.shields.io/badge/host-Google%20Antigravity-6366F1?style=flat-square" alt="Google Antigravity" />
  <img src="https://img.shields.io/badge/target-OpenAI%20Codex-10B981?style=flat-square" alt="OpenAI Codex" />
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-334155?style=flat-square" alt="MIT License" /></a>
</p>

---

## 这是什么？

**Codex Bridge** 是一个面向 **Google Antigravity** 的开源插件与 Skill（`/codex-bridge`），用来打通 **Gemini（Antigravity）** 与你本机已登录的 **OpenAI Codex 桌面端 / CLI** 之间的双智能体协作闭环。

在日常研发中，很多开发者习惯让 **Gemini 负责全局规划、代码审查、实验统筹与文档汇总**，让 **Codex 负责深度编码实现、长时间实验跑测与定向排错**。但手动在两个应用之间复制粘贴不仅繁琐，还容易丢失文件路径、约束条件或发生多轮上下文漂移；而纯命令行后台调用（`codex exec`）又无法在 Codex 桌面端实时看到过程和介入讨论。

**Codex Bridge v1.3.0 的核心亮点：**
- **零第三方依赖的原生桌面通道（Windows & macOS 开箱即用）**：直接基于 OpenAI 官方一等命令 **`codex queue` + `codex app-server`**，自动发现 Windows/macOS 本机 Codex 桌面端内置的 `codex` 可执行文件——**无需 Claude Desktop 账号、无需安装 Node.js/MCP、无需 `agent-desktop` 或辅助功能权限**！
- **人机同频的可见聊天**：Gemini 发出的交接直接进入你本机 **Codex 桌面端**对应项目的真实聊天窗口，你可以在前端实时看到 diff、命令执行和思考过程，并随时亲自插话补充，三方（你 + Gemini + Codex）共享同一条上下文。
- **一键发现聊天 & 长任务异步投递**：新增 `threads` 子命令一键列出当前项目所有可见桌面聊天（含 `thread_id`、`chat_url`、当前模型与推理强度）；新增 `--no-wait` 支持长耗时实验任务即投即返，并可随时通过 `history` 或重跑 `send` 追踪收口。
- **无损 UTF-8 交接与防重复发送**：所有请求原文逐字落盘至 `.codex-bridge/<topic>/turn-NNN-request.md` 并记录 SHA-256；超长交接自动切换为「原文文件绝对路径引用」以绕过 Windows 命令行长度限制；基于唯一 `marker` 与请求指纹去重，超时重试绝不双发。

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
    participant Bridge as codex_bridge.py<br/>(codex queue + app-server)
    participant Codex as Codex 桌面端<br/>(本地项目聊天)

    User->>AGY: 调用 /codex-bridge 委派或咨询任务
    AGY->>AGY: 将完整 UTF-8 交接信封落盘到 .codex-bridge/
    AGY->>Bridge: threads --cwd 定位目标聊天 UUID 与当前模型
    Bridge->>Codex: 官方 codex queue 投递（携带唯一 marker 与原文路径）
    Codex-->>User: 在桌面端前端实时消费队列、展示改码与回复
    opt 人类随时介入
        User->>Codex: 直接在 Codex 桌面端补充要求或微调
    end
    AGY->>Bridge: app-server 轮询 / history 读取完整回复与新增历史
    Bridge-->>AGY: 落盘 turn-NNN-response.md 并返回逐字上下文
    AGY-->>User: 汇总审查结果或继续发起下一轮协作
```

</details>

---

## 跨平台通道矩阵

`/codex-bridge` 按以下优先级路由：

| 优先级 | 适用平台 | 使用通道 | 桌面前端可见 | 额外依赖 | 典型场景 |
| :---: | --- | --- | :---: | :---: | --- |
| **1（默认首选）** | **Windows & macOS** | `codex_bridge.py` 原生队列模式（官方 `codex queue` + `codex app-server`） | **是** | **无（仅 Python 3.10+）** | **全平台主力方案**；零 Claude Desktop 依赖、零 Node/MCP、零窗口枚举问题，支持同步等待与 `--no-wait` 长任务投递。 |
| **2（可选扩展）** | **macOS**（`--transport ui`）或已配置双账号的 `agent-bridge` MCP | `agent-desktop` UI 自动化 / `agent-bridge` MCP | **是** | `agent-desktop` 或 MCP | 仅在 macOS 希望省略 `--thread-id` 自动新建桌面聊天，或已单独配置好 `agent-bridge` MCP 时使用。 |
| **3（显式无头）** | **Windows & macOS** | `codex_bridge.py send --exec` 或 `worker-relay` MCP | 否（后台独立） | 无 | 明确需要独立后台运行、命令行覆写 `--model` / `--reasoning-effort` / `--sandbox`，或无桌面环境时使用。 |

---

## 快速开始（30 秒零额外依赖）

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

> 通用前提：已安装 **Python 3.10+**，本机已安装并登录 **OpenAI Codex 桌面端**（插件会自动定位 Windows Store / `LOCALAPPDATA` / macOS `.app` 内置的 `codex` CLI，无需安装 Node.js、MCP 或 Claude Desktop）。

---

### 第二步：运行一行自检与发现桌面聊天

**Windows（PowerShell）：**
```powershell
$env:PYTHONUTF8 = "1"
$bridge = "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\skills\codex-bridge\scripts\codex_bridge.py"

# 1. 环境自检（确认 "status": "ok"、"desktop_transport": "queue"、"claude_dependency": false）
python $bridge check --cwd "E:\your-project"

# 2. 列出当前项目在 Codex 桌面端的可见聊天与 UUID
python $bridge threads --cwd "E:\your-project"
```

**macOS：**
```bash
bridge="$HOME/.gemini/config/plugins/codex-bridge/skills/codex-bridge/scripts/codex_bridge.py"
python3 "$bridge" check --cwd "/path/to/your-project"
python3 "$bridge" threads --cwd "/path/to/your-project"
```

> 若希望在 **macOS** 上支持省略 `--thread-id` 自动新建桌面聊天，可额外安装 `agent-desktop` 并授予系统辅助功能权限；**Windows 与 macOS 续发已有桌面聊天均不需要 `agent-desktop`**。

---

### 第三步：在 Antigravity 中开始使用

1. 在 **Antigravity** 和 **Codex 桌面端**同时打开**同一个本地项目根目录**。
2. 在 Codex 桌面端该项目中打开或新建一个聊天，并选好期望的模型、推理强度与权限。
3. 在 Antigravity 对话中直接输入 `/codex-bridge` 搭配你的意图即可！

---

## 使用示例

### 在 Antigravity 对话中直接调用

- **委派编码任务并由 Gemini 复审**：
  > `/codex-bridge` 把刚才确认的实现方案、文件路径和单元测试约束完整交接给当前项目的 Codex 桌面聊天，等它完成后把完整回复带回来一起复核。
- **委派长耗时实验与定时监控**：
  > `/codex-bridge` 用 `--no-wait` 把完整实验任务书投递到 Codex 桌面端的「主线任务项目」聊天，让它跑实验并每 60 分钟汇报一次进度。
- **多轮续接（自动纳入你在桌面端补充的话）**：
  > `/codex-bridge` 先读一下我刚才在 Codex 桌面聊天里补充的内容和 Codex 的最新回复，再把下一轮重构建议发过去。
- **显式要求后台无头运行并指定模型**：
  > `/codex-bridge` 用 `--exec` 后台模式调用本机 Codex（模型 `gpt-6.2-astra`，推理强度 `high`，`workspace-write`）帮我实现模块并跑通 `pytest`。

### 在终端直接调用 `codex_bridge.py`

Windows（PowerShell）与 macOS/Linux 均支持全部子命令（Windows 将 `python3` 换为 `python` 并设置 `$env:PYTHONUTF8 = "1"`）：

```bash
bridge="$HOME/.gemini/config/plugins/codex-bridge/skills/codex-bridge/scripts/codex_bridge.py"

# 1. 环境自检（无头模式加 --exec）
python3 "$bridge" check --cwd "/path/to/project"
python3 "$bridge" check --exec

# 2. 列出当前项目在 Codex 桌面端中的所有可见聊天（含 UUID、模型、chat_url）
python3 "$bridge" threads --cwd "/path/to/project"

# 3. 同步发送 UTF-8 消息文件并等待完整回复落盘（改码/跑实验加 --sandbox workspace-write）
python3 "$bridge" send \
  --cwd "/path/to/project" \
  --session-dir "/path/to/project/.codex-bridge/feature-x" \
  --thread-id "<UUID>" \
  --sandbox workspace-write \
  --message-file "/path/to/project/.codex-bridge/feature-x/turn-001-input.md"

# 3b. 长任务异步投递（立即返回 queued 回执，不阻塞等待）
python3 "$bridge" send --no-wait \
  --cwd "/path/to/project" \
  --session-dir "/path/to/project/.codex-bridge/long-exp" \
  --thread-id "<UUID>" \
  --sandbox workspace-write \
  --message-file "/path/to/project/.codex-bridge/long-exp/turn-001-input.md"

# 4. 读取桌面聊天新增历史（--after 传上一轮的 codex_turn_id）
python3 "$bridge" history \
  --session-dir "/path/to/project/.codex-bridge/feature-x" \
  --after "<last_codex_turn_id>" \
  --output "/path/to/project/.codex-bridge/feature-x/history.json"

# 5. 查看当前项目已绑定的会话与状态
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
│           ├── codex_bridge.py          # 主桥接 CLI（check / threads / send / history / status / list）
│           └── desktop_bridge.py        # 官方 codex queue + app-server 客户端与可选 macOS UI 通道
├── plugin.json                          # Antigravity 插件清单（v1.3.0）
├── README.md                            # 中文说明文档
├── README_EN.md                         # English Documentation
└── LICENSE                              # MIT 开源协议
```

> 提示：在你的业务项目中使用本技能时，建议将 `.codex-bridge/` 加入项目的 `.gitignore`，避免本地交接记录被误提交。

---

## 常见问题（FAQ）

<details>
<summary><strong>1. v1.3.0 还需要安装或登录 Claude Desktop / <code>agent-bridge</code> MCP 吗？</strong></summary>

**完全不需要！** 上游第三方 MCP（`@minhspark/codex-mcp-bridge`）强制要求同时验证 Claude Desktop 账号，对没有 Claude 账号的用户不友好。v1.3.0 改为直接调用 OpenAI 官方自带的 `codex queue`（投递到桌面端队列）与 `codex app-server`（发现聊天与无损读取历史），在 Windows 和 macOS 上零外部依赖开箱即用。

</details>

<details>
<summary><strong>2. Windows 上为什么不再依赖 <code>agent-desktop</code>？</strong></summary>

在 Antigravity 的 Windows 工具执行终端中，子进程运行在独立 Win32 桌面上，`EnumWindows` 无法枚举交互式顶层桌面窗口。官方 `codex queue` + `codex app-server` 完全基于本地状态库与标准输入输出协议通信，不依赖 GUI 窗口枚举或焦点切换，在 Windows 上稳定可靠。

</details>

<details>
<summary><strong>3. 为什么发送前需要 <code>--thread-id</code>，不能凭空新建聊天？</strong></summary>

官方 `codex queue` 设计为向已有桌面会话追加排队消息。只需在 Codex 桌面端打开对应项目并新建一个聊天，运行 `codex_bridge.py threads --cwd "<项目>"` 拿到 UUID 并传一次 `--thread-id`；之后只要复用同一个 `--session-dir`，所有后续轮次都会自动续接该聊天，无需重复传入。

</details>

<details>
<summary><strong>4. 如果交接任务书很长（例如几万字），Windows 命令行会超长报错吗？</strong></summary>

不会。无论消息长短，`codex_bridge.py` 都会先将完整 UTF-8 原文无损写入 `<session-dir>/turn-NNN-request.md` 并计算 SHA-256。一旦正文超过命令行安全长度阈值（约 6000 字符），队列消息会自动发送精简头 + 原文文件绝对路径 + SHA-256 摘要，让 Codex 桌面端直接读取完整的本地 UTF-8 文件。

</details>

<details>
<summary><strong>5. 为什么桌面模式下不能用命令行强制指定模型（如 <code>--model</code>）？</strong></summary>

桌面聊天统一沿用 Codex 桌面窗口自身选择的模型、推理强度和权限设置（可通过 `codex_bridge.py threads` 直接查看每个聊天当前选用的 `model` 和 `reasoning_effort`）。如果想在桌面前端看到对话，请直接在 Codex 桌面聊天的下拉菜单中切换目标模型；仅在需要后台自动化覆写参数时，才显式使用 `--exec --model ... --reasoning-effort ...`。

</details>

---

## 致谢与协议

- 原生桌面投递与会话读取能力基于 OpenAI 官方 Codex CLI（`codex queue`、`codex app-server`、`codex exec`）。
- 可选 macOS 本地桌面 UI 自动新建通道依托开源项目 [`vercel-labs/agent-desktop`](https://github.com/vercel-labs/agent-desktop)。
- 本项目基于 [MIT License](./LICENSE) 开源。
