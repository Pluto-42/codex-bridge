---
name: codex-bridge
description: >-
  Send Gemini handoffs to a visible Codex desktop chat in the active local project,
  continue an existing chat with the user and Codex, and read the shared transcript
  or the full Codex response. Use when the user asks Gemini to consult Codex,
  transfer context, or continue a multi-turn collaboration in Codex.
---

# Codex Bridge

默认通过 Codex 桌面端发送消息。用户在桌面端发送的消息和 Gemini 的交接进入同一个聊天，由 Codex 使用同一条消息历史回复。每个项目或主题使用独立的桥接目录。脚本入口是 [codex_bridge.py](./scripts/codex_bridge.py)。

## 确认聊天

- `--cwd` 使用当前任务对应的 Codex 本地项目根目录。涉及多个项目时，按用户明确指定的项目选择。
- 用户已经在指定的 Codex 聊天中讨论时，使用其聊天链接中的 UUID 作为首次调用的 `--thread-id`。也可以从 `list --root "$project"` 中找出先前绑定的目录。遇到多个同主题聊天时使用用户所指的链接或标题。
- 需要新聊天时，用该项目下的 `.codex-bridge/<主题>/` 作为 `--session-dir`，首次省略 `--thread-id`。后续始终复用该目录。
- 如果桌面侧边栏中的项目名称与文件夹名称不同，首次发送时用 `--project-name` 提供侧边栏中的名称。
- 如果项目第一次在桌面端打开，按 Codex 的提示处理文件夹信任。现有聊天中如果有用户草稿或 Codex 正在回复，等桌面端发送入口恢复可用后继续。

## 发送与读取

用 UTF-8 文件保留用户原话、事实来源、文件绝对路径和本轮问题。超出桌面输入容量时，聊天消息引用完整原文文件。需要结构化交接时参考 [交接信封](./references/handoff-protocol.md)。

```bash
bridge="$HOME/.gemini/config/plugins/codex-bridge/skills/codex-bridge/scripts/codex_bridge.py"
python3 "$bridge" check
python3 "$bridge" send --cwd "$project" --session-dir "$session" --message-file "$request"
```

收到回执后，完整读取 `response_file` 并把 `chat_url` 告诉用户。后续发送前读取同一聊天的新增轮次，纳入用户直接发给 Codex 的内容。 `--after` 传上一轮回执的 `codex_turn_id`。省略参数时读取整个聊天。

```bash
python3 "$bridge" history --session-dir "$session" --after "$last_turn" --output "$session/history.json"
```

最后一轮仍在处理或发送结果不明确时，使用原消息文件重新运行 `send` 查询回执。脚本会检查该消息是否已进入聊天，避免重复发送。`status --session-dir "$session"` 可查看当前绑定和待确认的消息。

桌面聊天沿用自己的模型和权限。默认交接附带仅讨论和读取文件的要求，实际权限由桌面聊天中的权限设置决定。用户明确要求修改工作目录时可用 `--sandbox workspace-write` 表明本轮请求范围。

## 已有命令行会话

从桌面端打开原聊天并选择 **Fork chat**，然后向 `send` 传入新分支的 `--thread-id` 和原来的 `--session-dir`。分支继承原聊天历史，后续 Gemini 和用户都使用该分支。只有用户明确要独立的非交互运行，才对 `send` 加 `--exec`，并使用独立的桥接目录。
