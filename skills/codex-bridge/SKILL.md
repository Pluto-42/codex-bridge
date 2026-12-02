---
name: codex-bridge
description: >-
  Send Gemini handoffs to a visible Codex desktop chat in the active local project
  on Windows and macOS using the bundled native-relay MCP server (no mouse or window
  focus stealing), read shared transcripts and full replies, or run an explicit
  headless Codex CLI fallback when requested.
---

# Codex Bridge

在 **Windows 与 macOS** 上将 Gemini 交接消息发入当前本地项目的 **Codex 桌面端可见聊天**，使 Gemini 与用户在 Codex 桌面前端共享同一条对话记录。

## 通道选择（跨平台路由）

按以下优先级选择桌面通道，不要在未向用户说明的情况下静默切换为无头 `--exec`：

| 优先级 | 适用平台与条件 | 使用通道 | 说明 |
| --- | --- | --- | --- |
| **1（默认优先）** | **Windows & macOS**，本插件自带的 `codex-bridge_codex-desktop` MCP 已就绪（`codex_bridge_status` 返回 `ready: true`） | 插件内置 `codex-desktop` MCP + `codex-bridge-relay` | 直接通过 Codex 桌面端原生工具管道收发消息，**不移动鼠标、不抢占窗口焦点**，支持新建桌面聊天与续发已有聊天，无外部全局 MCP 依赖。 |
| **2（兼容外部 MCP）** | **Windows & macOS**，已单独挂载外部 `agent-bridge` MCP | `agent-bridge` MCP | 兼容既有 `@minhspark/codex-mcp-bridge` 配置。 |
| **3（macOS 桌面脚本回退）** | **仅 macOS**，原生中继未就绪且已安装 `agent-desktop` 并授予辅助功能权限 | `codex_bridge.py`（默认桌面模式） | 通过 `agent-desktop` + `codex app-server` 驱动桌面端（发送时会唤起 Codex 窗口）。Windows 上禁止使用此无 `--exec` 路径。 |
| **4（显式无头回退）** | **Windows & macOS**，用户明确要求后台非交互运行、命令行覆写模型参数或同意回退 | `codex_bridge.py send --exec` | 独立无头 CLI 会话，**不会出现在 Codex 桌面前端**。 |

---

## 一、优先通道：插件内置 `codex-desktop` MCP（零抢占鼠标与焦点）

插件自带 MCP 服务器位于本插件根目录的 `mcp_config.json` 与 `mcp/` 中，挂载后的 MCP 服务名通常为 `codex-bridge_codex-desktop`。

### 1. 检查中继状态与目标聊天

1. 调用 `codex_bridge_status`，确认 `ready === true`。
   - 若返回 `ready: false` 且尚未初始化本机伴生中继，引导或协助执行：
     ```bash
     npm --prefix "$HOME/.gemini/config/plugins/codex-bridge/mcp" install
     node "$HOME/.gemini/config/plugins/codex-bridge/mcp/setup-relay.mjs"
     ```
     完成后重启一次 Codex 桌面端，使其拉起 `codex-bridge-relay` 伴生中继。
2. 调用 `list_codex_threads`（传入 `cwd` 为当前本地项目根目录绝对路径），获取当前项目在 Codex 桌面端中已有的可见聊天列表（`threadId`、`title`、`status`、`chatUrl`）。
3. **目标聊天确认规则**：
   - 用户明确指定了已有聊天的标题或 `codex://threads/<UUID>` 时，核对匹配后使用 `send_to_codex_thread` 续发。
   - 当前项目尚无合适聊天或用户希望新建聊天时，先用 `list_codex_projects` 确认该项目已在 Codex 桌面端打开保存，再调用 `create_codex_thread` 直接在后台新建桌面可见聊天并发送首条消息。

### 2. 准备无损交接内容

- 涉及较长任务书、代码片段、约束清单或文件路径时，先用 `write_file` 将完整 UTF-8 交接正文写入 `<workspace>/.codex-bridge/<topic>/turn-NNN-request.md`（格式参考 [交接信封](./references/handoff-protocol.md)），保留用户原话、已验证事实、绝对路径与行号。
- `prompt` 上限 `60000` 字符；超长内容直接引用上述 UTF-8 文件绝对路径，指示 Codex 完整读取。

### 3. 发送、防重发与读取回复

1. 每次新的逻辑发送都生成一个新的 UUID v4 作为 `requestId`：
   - 续发已有聊天：调用 `send_to_codex_thread`（参数：`requestId`、`threadId`、`cwd`、`prompt`，可选 `model`、`thinking`）。
   - 新建桌面聊天：调用 `create_codex_thread`（参数：`requestId`、`cwd`、`prompt`，可选 `title`、`model`、`thinking`）。
2. **严禁盲目重发**：超时或结果不明时，保留原 `requestId` 调用 `read_codex_delivery` 查询持久化回执，禁止更换新 `requestId` 重复发送。
3. **读取回复与新增对话**：发送返回 `status: "accepted"` 表示桌面端已接收，尚未完成生成。按需调用 `read_codex_thread`（参数：`threadId`、`turnLimit`、`includeOutputs`）查看运行状态、用户在桌面端亲自补充的新消息以及 Codex 的完整回复，并把 `chatUrl` 提供给用户。

---

## 二、macOS 本地桌面脚本回退：`codex_bridge.py`

仅在 **macOS** 且内置原生中继与外部 MCP 均不可用时，使用脚本 [codex_bridge.py](./scripts/codex_bridge.py)：

- `--cwd` 使用当前任务对应的 Codex 本地项目根目录；用户已在指定聊天讨论时，首次传入其聊天链接中的 UUID 作为 `--thread-id`，或从 `list --root "$project"` 查找先前绑定的目录；需要新聊天时用 `$project/.codex-bridge/<主题>/` 作为 `--session-dir` 并省略 `--thread-id`。
- 侧边栏项目名与目录名不同时，首次传 `--project-name`。首次打开项目按 Codex 提示处理文件夹信任；有草稿或 Codex 正在回复时等发送入口恢复可用。
- 用 UTF-8 文件保留用户原话、事实来源、文件绝对路径与本轮问题（参考 [交接信封](./references/handoff-protocol.md)）：

```bash
bridge="$HOME/.gemini/config/plugins/codex-bridge/skills/codex-bridge/scripts/codex_bridge.py"
python3 "$bridge" check
python3 "$bridge" send --cwd "$project" --session-dir "$session" --message-file "$request"
```

- 收到回执后完整读取 `response_file` 并把 `chat_url` 告诉用户。后续发送前用 `history` 读取同一聊天的新增轮次，`--after` 传上一轮回执的 `codex_turn_id`：

```bash
python3 "$bridge" history --session-dir "$session" --after "$last_turn" --output "$session/history.json"
```

- 发送结果不明确时用原消息文件重跑 `send` 查询回执（脚本会自动去重）；`status --session-dir "$session"` 可查看绑定状态。
- 桌面聊天默认附带仅讨论与读文件要求，需允许修改工作目录时加 `--sandbox workspace-write`。如需把已有命令行会话转入桌面端，在桌面端打开原聊天选择 **Fork chat**，再传入新分支 `--thread-id` 与原 `--session-dir`。

---

## 三、显式无头回退（Windows & macOS 通用）

**仅在用户明确要求后台非交互运行、需通过命令行覆写 `--model` / `--reasoning-effort` / `--sandbox`，或同意回退时使用**（未明说时需先告知用户此模式不会出现在 Codex 桌面前端）：

```bash
# macOS / Linux（Windows PowerShell 使用 python 与 $env:USERPROFILE）
bridge="$HOME/.gemini/config/plugins/codex-bridge/skills/codex-bridge/scripts/codex_bridge.py"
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

- 同一主题复用相同 `--session-dir` 即可自动续接 `codex_thread_id`。
- 收到 JSON 回执后，完整读取 `response_file`。

---

## 四、同步上游协议更新

内置原生管道协议参考 `buidangminh23/codex-mcp-bridge`，版本与对应文件记录在 `mcp/upstream-manifest.json`。检查并拉取上游协议更新时运行：

```bash
node "$HOME/.gemini/config/plugins/codex-bridge/mcp/sync-upstream.mjs" --fetch
```
