---
name: codex-bridge
description: >-
  Send Gemini handoffs to a visible Codex desktop chat in the active local project
  on Windows and macOS without stealing mouse or focus, using either the bundled
  native-relay MCP server (supports creating and continuing desktop chats) or the
  zero-dependency official codex queue + codex app-server CLI transport (supports
  thread discovery and async --no-wait runs), read shared transcripts and full
  replies, or run an explicit headless Codex CLI fallback when requested.
---

# Codex Bridge

在 **Windows 与 macOS** 上将 Gemini 交接消息发入当前本地项目的 **Codex 桌面端可见聊天**，使 Gemini 与用户在 Codex 桌面前端共享同一条对话记录。

## 通道选择（跨平台路由）

按以下优先级选择桌面通道，不要在未向用户说明的情况下静默切换为无头 `--exec`：

| 优先级 | 适用平台与条件 | 使用通道 | 零抢占鼠标与焦点 | 核心能力与说明 |
| --- | --- | --- | :---: | --- |
| **1A（插件内置 MCP，功能完整）** | **Windows & macOS**，本插件自带 `codex-bridge_codex-desktop` MCP 的 `codex_bridge_status` 返回 `ready: true` | 插件内置 `codex-desktop` MCP + `codex-bridge-relay` | **是** | 直接对接 Codex 桌面端原生工具管道；支持**后台新建桌面可见聊天**（`create_codex_thread`）、续发已有聊天、可选 `model`/`thinking` 覆盖与 `requestId` 持久化防重发；无需 Claude Desktop 或外部全局 MCP 包。 |
| **1B（零配置原生队列，开箱即用）** | **Windows & macOS**，本机已登录 Codex 桌面端（无需 Node/MCP 初始化或伴生中继未启动时直接可用） | `codex_bridge.py` 原生桌面队列模式（官方 `codex queue` + `codex app-server`） | **是** | **零第三方依赖**：无需 Node.js、无需 MCP 注册、无需 Claude Desktop、无需系统辅助功能权限；支持 `threads` 一键发现项目可见聊天、`send` 同步落盘回复、长任务 `--no-wait` 异步投递与超长正文自动引用原文文件。 |
| **2（可选 macOS 界面回退）** | **仅 macOS**，内置 MCP 未就绪且需省略 `--thread-id` 自动新建桌面聊天，已安装 `agent-desktop` 并授予辅助功能权限 | `codex_bridge.py --transport ui` | 否（会激活窗口） | 通过 `agent-desktop` 驱动桌面端新建聊天；Windows 上禁止使用 `--transport ui`（Antigravity Windows 终端内 `EnumWindows` 无法枚举顶层窗口）。 |
| **3（显式无头回退）** | **Windows & macOS**，用户明确要求后台独立非交互运行、命令行覆写 `--model`/`--reasoning-effort`/`--sandbox` 且无需桌面可见，或确认回退 | `codex_bridge.py send --exec` | **是** | 独立无头 CLI 会话，**不会出现在 Codex 桌面前端**。 |

---

## 一、通道 1A：插件内置 `codex-desktop` MCP（支持后台新建与续发）

插件根目录通过 `mcp_config.json` 与 `mcp/` 自动提供 `codex-bridge_codex-desktop` MCP 服务器。

### 1. 检查状态与定位目标聊天
1. 调用 `codex_bridge_status`，确认 `ready === true`。
   - 若返回 `ready: false`：本轮可直接切换至 **通道 1B（原生桌面队列 `codex_bridge.py`）** 立即执行，无需阻断用户；若用户希望启用后台新建聊天能力，可提示在终端运行一次初始化并重启 Codex 桌面端：
     ```bash
     npm --prefix "$HOME/.gemini/config/plugins/codex-bridge/mcp" install
     node "$HOME/.gemini/config/plugins/codex-bridge/mcp/setup-relay.mjs"
     ```
2. 调用 `list_codex_threads`（传入 `cwd` 为当前本地项目根目录绝对路径），查看当前项目已有可见聊天（`threadId`、`title`、`status`、`chatUrl`）。
3. **目标聊天确认规则**：
   - 续接指定聊天时，核对标题或 `codex://threads/<UUID>` 后调用 `send_to_codex_thread`。
   - 需要新建可见聊天时，先调用 `list_codex_projects` 确认该项目已在 Codex 桌面端保存，再调用 `create_codex_thread` 直接在后台创建桌面可见聊天并发送首条消息。

### 2. 无损交接、防重发与读取回复
- 长任务书、代码片段、约束与文件路径先通过 `write_file` 写入 `<workspace>/.codex-bridge/<topic>/turn-NNN-request.md`（格式参考 [交接信封](./references/handoff-protocol.md)）。`prompt` 上限 `60000` 字符，超长内容在 `prompt` 中引用该文件绝对路径要求 Codex 完整读取。
- 每次新发送生成唯一 UUID v4 作为 `requestId`：
  - 续发已有聊天：`send_to_codex_thread`（参数：`requestId`、`threadId`、`cwd`、`prompt`，可选 `model`、`thinking`）。
  - 新建桌面聊天：`create_codex_thread`（参数：`requestId`、`cwd`、`prompt`，可选 `title`、`model`、`thinking`）。
- **严禁盲目重发**：超时或状态不明时，保留原 `requestId` 调用 `read_codex_delivery` 查询持久化回执，禁止更换新 `requestId` 重发。
- **读取进展与完整回复**：发送返回 `status: "accepted"` 表示桌面端已接收。调用 `read_codex_thread`（参数：`threadId`、`turnLimit`、`includeOutputs`）查看执行状态、用户在桌面端的插话补充以及 Codex 的完整回复，并将 `chatUrl` 提供给用户。

---

## 二、通道 1B：零配置原生桌面队列 `codex_bridge.py`（官方 `codex queue` + `app-server`）

脚本路径：
- Windows PowerShell: `$bridge = "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\skills\codex-bridge\scripts\codex_bridge.py"`
- macOS / Linux: `bridge="$HOME/.gemini/config/plugins/codex-bridge/skills/codex-bridge/scripts/codex_bridge.py"`

### 1. 环境自检与发现可见桌面聊天
1. 运行自检（确认 `status == "ok"`、`desktop_transport == "queue"`、`claude_dependency == false`）：
   ```bash
   # macOS / Linux（Windows PowerShell 使用 python 并设置 $env:PYTHONUTF8 = "1"）
   python3 "$bridge" check --cwd "<project>"
   ```
2. 列出当前项目在 Codex 桌面端中**已存在**的可见聊天（返回 `thread_id`、`name`、`model`、`reasoning_effort`、`chat_url`）：
   ```bash
   python3 "$bridge" threads --cwd "<project>"
   ```
   - 如需跨项目核对路径，可加 `--all` 列出近期全部项目聊天。
3. **目标聊天确认规则**：
   - 官方 `codex queue` 向当前项目已存在的桌面聊天追加消息，不会凭空新建聊天。
   - 若用户指定了聊天标题或 `codex://threads/<UUID>`，必须核对匹配。
   - 若 `threads` 返回为空或用户需要全新聊天：若通道 1A 已就绪直接调用 `create_codex_thread`；否则提示用户在 Codex 桌面端打开 `<project>` 并新建一个聊天（选好模型、推理强度与权限），再重新运行 `threads` 获取 UUID，不要擅自静默切到无头 `--exec`。

### 2. 准备无损 UTF-8 交接文件
- 每次发送前用 `write_file` 将完整 UTF-8 正文写入 `<project>/.codex-bridge/<topic>/turn-NNN-input.md`（结构参考 [交接信封](./references/handoff-protocol.md)）。
- 脚本会自动将原文逐字保存为 `<session-dir>/turn-NNN-request.md` 并计算 SHA-256；当正文超过命令行安全阈值（约 6000 字符 / 12000 字节）时，队列消息自动切换为精简头部加 `turn-NNN-request.md` 绝对路径与 SHA-256，要求 Codex 完整读取原文文件，避免 Windows 命令行长度超限。

### 3. 发送消息与读取回复

#### 同步任务（等待本轮完成并自动保存 `response_file`）
```bash
python3 "$bridge" send \
  --cwd "<project>" \
  --session-dir "<project>/.codex-bridge/<topic>" \
  --thread-id "<UUID>" \
  --sandbox workspace-write \
  --message-file "<project>/.codex-bridge/<topic>/turn-001-input.md" \
  --timeout 600
```
- 同一主题后续轮次复用同一个 `--session-dir`，无需重复传入 `--thread-id`。
- 桌面模式默认 `--sandbox read-only`（附带仅讨论或读取要求）；需要 Codex 修改工作区或运行实验时显式传 `--sandbox workspace-write`（实际执行权限由目标桌面聊天自身管理）。
- 收到 `"status": "ok"` 回执后，用 `read_file` 完整读取 `response_file`，并把 `chat_url` 提供给用户。

#### 长耗时任务（训练、实验、长时间评测：使用 `--no-wait`）
- 加上 `--no-wait` 后，消息投递进 Codex 桌面队列立即返回 `"status": "queued"` 回执（含 `chat_url`、`queue_id`、`marker`）并保留 `pending` 状态，不阻塞当前对话。
- 后续可随时调用 `history` 查看进展，或使用**同一个原消息文件**再次运行 `send` 收口并保存 `response_file`（脚本按 SHA-256 与 marker 自动去重，绝不重复投递）。

### 4. 多轮续接与防重发规则
- **先读历史再续发**：后续发送前运行 `history` 读取同一聊天的新增轮次（纳入用户在桌面端的补充与 Codex 最新回复），`--after` 传上一轮回执的 `codex_turn_id`：
  ```bash
  python3 "$bridge" history --session-dir "<project>/.codex-bridge/<topic>" --after "<last_turn_id>" --output "<project>/.codex-bridge/<topic>/history.json"
  ```
- **严禁重复发送**：发送超时或中断时，用**同一个原消息文件**重跑 `send` 续查回执；`status --session-dir "<session>"` 与 `list --root "<project>"` 可查看当前绑定与 `pending` 状态。
- **已有 `--exec` 会话转入桌面端**：在 Codex 桌面端打开原聊天选择 **Fork chat**，再传入新分支 `--thread-id`。

---

## 三、显式无头回退（Windows & macOS 通用）

**仅在用户明确要求后台独立非交互运行、需通过命令行覆写 `--model` / `--reasoning-effort` / `--sandbox`，或同意回退时使用**（未明说时需先告知用户此模式不会出现在 Codex 桌面前端）：

```bash
python3 "$bridge" check --exec
python3 "$bridge" send --exec \
  --cwd "<project>" \
  --session-dir "<project>/.codex-bridge/<topic>" \
  --message-file "<project>/.codex-bridge/<topic>/turn-001-input.md" \
  --sandbox workspace-write \
  --model gpt-6.2-astra \
  --reasoning-effort high \
  --timeout 1800
```
- 同一主题复用相同 `--session-dir` 自动续接 `codex_thread_id`；收到 JSON 回执后完整读取 `response_file`。

---

## 四、同步上游协议更新

内置原生中继协议跟踪 `buidangminh23/codex-mcp-bridge`（记录于 `mcp/upstream-manifest.json`），可通过以下命令拉取上游源码并检查协议更新：

```bash
node "$HOME/.gemini/config/plugins/codex-bridge/mcp/sync-upstream.mjs" --fetch
```
