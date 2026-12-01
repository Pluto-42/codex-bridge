---
name: codex-bridge
description: >-
  Send Gemini handoffs to a visible Codex desktop chat in the active local project
  on Windows and macOS (preferring agent-bridge MCP when available, with native
  agent-desktop script support on macOS), read shared transcripts and full replies,
  or run an explicit headless Codex CLI fallback when requested.
---

# Codex Bridge

在 **Windows 与 macOS** 上将 Gemini 交接消息发入当前本地项目的 **Codex 桌面端可见聊天**，使 Gemini 与用户在 Codex 桌面前端共享同一条对话记录。

## 通道选择（跨平台路由）

按以下优先级选择桌面通道，不要在未向用户说明的情况下静默退回无头 `--exec`：

| 优先级 | 适用平台与条件 | 使用通道 | 说明 |
| --- | --- | --- | --- |
| **1（默认优先）** | **Windows & macOS**，当前会话已挂载 `agent-bridge` MCP（`@minhspark/codex-mcp-bridge`） | `agent-bridge` MCP | 跨平台稳定，不依赖终端窗口枚举；**Windows 上桌面可见聊天的唯一可用路径**。 |
| **2（macOS 回退）** | **仅 macOS**，未安装 `agent-bridge` MCP 但已安装 `agent-desktop` 并授予辅助功能权限 | `codex_bridge.py`（默认桌面模式） | 通过 `agent-desktop` + `codex app-server` 驱动桌面端，支持新建聊天与 `history`；**Windows 上禁止走此无 `--exec` 路径**（Antigravity 终端内 `EnumWindows` 无法枚举桌面顶层窗口）。 |
| **3（显式无头回退）** | **Windows & macOS**，用户明确要求后台/非交互运行、覆写模型参数且无需桌面可见，或确认回退 | `codex_bridge.py send --exec` 或 `worker-relay` MCP | 独立无头 CLI 会话，**不会出现在 Codex 桌面前端**。 |

---

## 一、优先通道：`agent-bridge` MCP（Windows & macOS 通用）

### 1. 检查连接与列出目标聊天
1. 调用 MCP 工具 `agent-bridge` → `agent_bridge_status`，确认当前 Antigravity 对话已打开本地项目工作区且 `sender.status == "verified"`。
2. 调用 `agent-bridge` → `list_agent_tasks`（参数：`{"target": "codex-desktop"}`），查看当前项目在 Codex 桌面端中**已存在**的聊天列表（获取精确的 `conversationId` UUID 与标题）。
3. **目标聊天确认规则**：
   - `agent-bridge` 仅向当前项目已存在的 Codex 桌面聊天续发消息（`createsConversations: false`），不会凭空新建桌面聊天。
   - 若用户提供了指定聊天的标题或 `codex://threads/<UUID>`，必须核对匹配。
   - 若 `list_agent_tasks` 返回为空（或用户想开新聊天），请提示用户在 Codex 桌面端打开当前项目并新建一个聊天（选好模型/推理强度与权限），不要擅自静默切到无头 `--exec`。

### 2. 准备无损交接内容
- 涉及较长任务书、代码片段、约束清单或文件路径时，先用 `write_file` 将完整 UTF-8 交接正文落盘到 `<workspace>/.codex-bridge/<topic>/turn-NNN-request.md`（结构参考 [交接信封](./references/handoff-protocol.md)），确保保留用户原话、已验证事实、绝对路径与行号。
- 通过 `send_to_agent_task` 发送的 `prompt`（上限 `30000` 字符）中写清核心目标与要求，超长内容直接引用上述 UTF-8 文件绝对路径让 Codex 读取。

### 3. 发送与读取回复
1. 为每一次新的发送生成一个新的 UUID v4 作为 `requestId`，调用 `agent-bridge` → `send_to_agent_task`：
   - `target`: `"codex-desktop"`
   - `conversationId`: 目标聊天的 UUID
   - `cwd`: 当前项目根目录绝对路径（必须与 Antigravity 工作区一致）
   - `requestId`: 本轮新生成的 UUID v4
   - `prompt`: 完整交接内容
2. **严禁重复发送**：若发送超时或状态不明，必须保留同一个 `requestId` 调用 `read_agent_delivery` 核实回执，禁止换新 `requestId` 自动重发。
3. **跟踪进度与读取回复**：`send_to_agent_task` 返回已接收不代表 Codex 已完成回答。持续或按需调用 `agent-bridge` → `read_agent_task`（参数：`{"target": "codex-desktop", "conversationId": "<UUID>"}`）查看当前状态并读取 Codex 的完整最终回复。

### 4. 模型与权限说明
- 桌面聊天沿用 Codex 桌面端该聊天自身设置的模型、推理强度与权限。
- 如果用户提到特定模型/推理强度（例如「用 `gpt-6.2-astra` `high`」），但又希望在 Codex 桌面前端实时可见，**不要擅自改走无头 `--exec`**；应先检查/提醒用户在 Codex 桌面端对应聊天切换好该模型，或明确询问用户是否改为后台无头 `--exec` 运行。

---

## 二、macOS 本地桌面通道：`codex_bridge.py`（未挂载 `agent-bridge` MCP 时）

仅在 **macOS** 且当前会话未提供 `agent-bridge` MCP 时使用脚本 [codex_bridge.py](./scripts/codex_bridge.py)：

- `--cwd` 使用当前任务对应的 Codex 本地项目根目录；用户已在指定聊天讨论时，首次传入其聊天链接中的 UUID 作为 `--thread-id`，或从 `list --root "$project"` 找先前绑定的目录；需要新聊天时用 `$project/.codex-bridge/<主题>/` 作为 `--session-dir` 并省略 `--thread-id`。
- 侧边栏项目名与目录名不同时，首次传 `--project-name`。首次打开项目按 Codex 提示处理文件夹信任；有草稿或 Codex 正在回复时等发送入口恢复可用。
- 用 UTF-8 文件保留用户原话、事实来源、文件绝对路径与本轮问题（参考 [交接信封](./references/handoff-protocol.md)）：

```bash
bridge="$HOME/.gemini/config/plugins/codex-bridge/skills/codex-bridge/scripts/codex_bridge.py"
python3 "$bridge" check
python3 "$bridge" send --cwd "$project" --session-dir "$session" --message-file "$request"
```

- 收到回执后完整读取 `response_file` 并把 `chat_url` 告诉用户。后续发送前用 `history` 读取同一聊天的新增轮次（纳入用户直接发给 Codex 的内容），`--after` 传上一轮回执的 `codex_turn_id`：

```bash
python3 "$bridge" history --session-dir "$session" --after "$last_turn" --output "$session/history.json"
```

- 发送结果不明确时用原消息文件重跑 `send` 查询回执（脚本会自动去重）；`status --session-dir "$session"` 可查看绑定状态。
- 桌面聊天默认附带仅讨论与读文件要求，需允许修改工作目录时加 `--sandbox workspace-write`。如需把已有命令行会话转入桌面端，在桌面端打开原聊天选择 **Fork chat**，再传入新分支 `--thread-id` 与原 `--session-dir`。

---

## 三、显式无头回退（Windows & macOS 通用）

**仅在用户明确要求后台非交互运行、需通过命令行覆写 `--model` / `--reasoning-effort` / `--sandbox`，或同意回退时使用**（未明说时需先告知用户此模式不会出现在 Codex 桌面前端）：

### 方式 A：`codex_bridge.py send --exec`

```powershell
# Windows PowerShell（macOS/Linux 用 python3 和 $HOME）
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

- 同一主题复用相同 `--session-dir` 即可自动续接 `codex_thread_id`。
- 收到 JSON 回执后，必须用 `read_file` 完整读取 `response_file`。

### 方式 B：`worker-relay` MCP（后台独立 worker）
- 可通过 `worker-relay` → `worker_status`、`send_to_worker`（`agent: "codex"`）、`read_worker_delivery` 调度独立后台 CLI worker（需先通过 `bridge-projects allow-project "<project>"` 授权项目目录，Windows 使用 `bridge-projects.cmd`）。
