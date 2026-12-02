---
name: codex-bridge
description: >-
  Send Gemini handoffs to a visible Codex desktop chat in the active local project
  on Windows and macOS natively via official codex queue + codex app-server (no
  Claude Desktop, no MCP, and no UI automation required), list visible project chats,
  read shared transcripts and full replies, or run an explicit headless Codex CLI
  fallback when requested.
---

# Codex Bridge

在 **Windows 与 macOS** 上将 Gemini 交接消息发入当前本地项目的 **Codex 桌面端可见聊天**，使 Gemini 与用户在 Codex 桌面前端共享同一条对话记录。

## 通道选择（跨平台路由）

按以下优先级选择桌面通道，不要在未向用户说明的情况下静默退回无头 `--exec`：

| 优先级 | 适用平台与条件 | 使用通道 | 说明 |
| --- | --- | --- | --- |
| **1（默认首选，零依赖）** | **Windows & macOS**，本机已安装并登录 Codex 桌面端（内置 `codex` CLI） | `codex_bridge.py` 原生桌面队列模式（官方 `codex queue` + `codex app-server`） | **开箱即用，零第三方依赖**：不需要 Claude Desktop、不需要安装 Node/MCP、不需要 Windows `EnumWindows` 或系统辅助功能权限；消息直接进入 Codex 桌面端实时执行并完整回读回复。 |
| **2（可选扩展）** | 仅 macOS 自动新建桌面聊天时用 `--transport ui`（需 `agent-desktop`）；或已登录 Claude+Codex 双账号并挂载了 `agent-bridge` MCP 时可用 MCP | macOS `agent-desktop` / `agent-bridge` MCP | 注意：上游 `@minhspark/codex-mcp-bridge` 强校验 Claude Desktop 登录态，未登录 Claude 时不要强走 `agent-bridge` MCP，统一走优先级 1。 |
| **3（显式无头回退）** | **Windows & macOS**，用户明确要求后台/非交互运行、命令行覆写 `--model`/`--reasoning-effort`/`--sandbox` 且无需桌面可见，或确认回退 | `codex_bridge.py send --exec` 或 `worker-relay` MCP | 独立无头 CLI 会话，**不会出现在 Codex 桌面前端**。 |

---

## 一、默认首选通道：`codex_bridge.py` 原生桌面队列模式（Windows & macOS 通用）

脚本路径：
- Windows PowerShell: `$bridge = "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\skills\codex-bridge\scripts\codex_bridge.py"`
- macOS / Linux: `bridge="$HOME/.gemini/config/plugins/codex-bridge/skills/codex-bridge/scripts/codex_bridge.py"`

### 1. 环境自检与发现可见桌面聊天
1. 运行自检（确认 `status == "ok"`、`desktop_transport == "queue"`、`claude_dependency == false`）：
   ```powershell
   # Windows PowerShell（macOS 用 python3）
   $env:PYTHONUTF8 = "1"
   python $bridge check --cwd "<project>"
   ```
2. 列出当前项目在 Codex 桌面端中**已存在**的可见聊天（返回每个聊天的 `thread_id`、`name`、`model`、`reasoning_effort`、`chat_url`）：
   ```powershell
   python $bridge threads --cwd "<project>"
   ```
   - 如找不到当前项目记录，可加 `--all` 检查近期跨项目聊天以核对路径是否一致。
3. **目标聊天确认规则**：
   - 官方 `codex queue` 向当前项目**已存在**的桌面聊天投递消息，不会凭空新建聊天。
   - 若用户指定了聊天标题或 `codex://threads/<UUID>`，必须核对匹配。
   - 若 `threads` 返回为空（或用户想开新聊天），请提示用户在 Codex 桌面端打开 `<project>` 并新建一个聊天（选好模型、推理强度与权限），然后重新运行 `threads` 获取 UUID，不要擅自静默切到无头 `--exec`。（仅 macOS 安装了 `agent-desktop` 时支持省略 `--thread-id` 自动新建。）

### 2. 准备无损 UTF-8 交接文件
- 每次发送前，先用 `write_file` 将完整 UTF-8 交接正文落盘到 `<project>/.codex-bridge/<topic>/turn-NNN-input.md`（结构参考 [交接信封](./references/handoff-protocol.md)），确保保留用户原话、已验证事实、绝对路径与行号。
- 脚本会自动将原文逐字保存为 `<session-dir>/turn-NNN-request.md` 并计算 SHA-256；若正文较长（超过命令行安全阈值，约 6000 字符），队列消息会自动发送精简头并附上 `turn-NNN-request.md` 的绝对路径，让 Codex 完整读取该 UTF-8 文件，确保无损且不受 Windows 命令行长度限制。

### 3. 发送消息与读取回复

#### 常规同步任务（等待本轮回复并自动落盘）
```powershell
python $bridge send `
  --cwd "<project>" `
  --session-dir "<project>\.codex-bridge\<topic>" `
  --thread-id "<UUID>" `
  --sandbox workspace-write `
  --message-file "<project>\.codex-bridge\<topic>\turn-001-input.md" `
  --timeout 600
```
- 同一主题后续轮次复用同一个 `--session-dir` 即可，无需重复传 `--thread-id`。
- 桌面模式默认 `--sandbox read-only`（会在消息末尾附带「仅讨论或读取，请勿修改文件」）；若需要 Codex 改码或跑实验，显式传 `--sandbox workspace-write`（实际执行权限仍由目标桌面聊天自身管理）。
- 收到 `"status": "ok"` 回执后，必须用 `read_file` 完整读取 `response_file`，并把 `chat_url`（`codex://threads/<UUID>`）提供给用户。

#### 长耗时任务（如训练、跑实验、定时监控：使用 `--no-wait`）
- 当本轮任务预计执行数十分钟甚至数小时时，可加 `--no-wait`：投递进 Codex 桌面队列后立即返回 `"status": "queued"` 回执（包含 `chat_url`、`queue_id`、`marker`）并保留 `pending` 状态，不阻塞当前对话。
- 后续随时可用 `history` 查看桌面端最新进展，或用**同一个原消息文件**再次运行 `send`（不加 `--no-wait` 或等完成后）收口并落盘 `response_file`（脚本自动按 SHA-256 与 marker 去重，**绝不会重复发送**）。

### 4. 多轮续接与防重发规则
- **先读历史再续发**：后续发送前，先用 `history` 读取同一聊天的新增轮次（纳入用户直接在 Codex 桌面端补充的消息和 Codex 的最新回复），`--after` 传上一轮回执的 `codex_turn_id`：
  ```powershell
  python $bridge history --session-dir "<project>\.codex-bridge\<topic>" --after "<last_turn_id>" --output "<project>\.codex-bridge\<topic>\history.json"
  ```
- **严禁重复发送**：若 `send` 超时或中断，使用**同一个原消息文件**重新运行 `send` 即可自动续查原消息回执；`status --session-dir "<session>"` 与 `list --root "<project>"` 可随时查看绑定状态与 `pending` 标记。
- **模型与权限说明**：桌面聊天沿用 Codex 桌面端该聊天自身设置的模型、推理强度与权限（可通过 `threads` 输出直接查看每个聊天当前的 `model` 和 `reasoning_effort`）。如果用户要求特定模型且希望桌面可见，先核对或提醒用户在桌面端切换，不要擅自切到无头 `--exec`。
- 如需把已有命令行 `--exec` 会话转入桌面端，在 Codex 桌面端打开原聊天选择 **Fork chat**，再传入新分支 `--thread-id`。

---

## 二、可选通道（仅特定场景）

- **macOS 自动新建桌面聊天**：若在 macOS 上希望省略 `--thread-id` 自动新建桌面聊天，需安装 `agent-desktop` 并授予辅助功能权限，随后 `codex_bridge.py send` 在未传 `--thread-id` 时会自动回退到 UI 模式（也可显式传 `--transport ui`）。**Windows 上不要使用 `--transport ui`**（Antigravity Windows 终端内 `EnumWindows` 无法枚举交互式顶层窗口）。
- **`agent-bridge` MCP（可选）**：仅在用户已安装并同时登录了 Claude Desktop 与 Codex Desktop、`agent_bridge_status` 正常且 `list_agent_tasks` 可用时才可作为备选；若遇 `BRIDGE_ACCOUNT_UNVERIFIED`（缺少 Claude 账号），请直接使用优先级 1 的原生 `codex_bridge.py` 队列通道。

---

## 三、显式无头回退（Windows & macOS 通用）

**仅在用户明确要求后台非交互运行、需通过命令行覆写 `--model` / `--reasoning-effort` / `--sandbox`，或同意回退时使用**（未明说时需先告知用户此模式不会出现在 Codex 桌面前端）：

### 方式 A：`codex_bridge.py send --exec`
```powershell
$env:PYTHONUTF8 = "1"
$bridge = "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\skills\codex-bridge\scripts\codex_bridge.py"
python $bridge check --exec
python $bridge send --exec `
  --cwd "<project>" `
  --session-dir "<project>\.codex-bridge\<topic>" `
  --message-file "<project>\.codex-bridge\<topic>\turn-001-input.md" `
  --sandbox workspace-write `
  --model gpt-6.2-astra `
  --reasoning-effort high `
  --timeout 1800
```
- 同一主题复用相同 `--session-dir` 即可自动续接 `codex_thread_id`；收到 JSON 回执后必须用 `read_file` 完整读取 `response_file`。

### 方式 B：`worker-relay` MCP（后台独立 worker）
- 可通过 `worker-relay` → `worker_status`、`send_to_worker`（`agent: "codex"`）、`read_worker_delivery` 调度独立后台 CLI worker（需先通过 `bridge-projects allow-project "<project>"` 授权项目目录，Windows 使用 `bridge-projects.cmd`）。
