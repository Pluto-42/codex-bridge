# Codex Bridge

在 Google Antigravity（Gemini）中向当前本地项目的 Codex 桌面聊天发送交接。Gemini 和用户可以在同一个聊天中交替发送消息。桥接目录记录聊天 ID、回复、原始交接文件和 SHA-256 校验值。

## 使用

在 Gemini 中说「用 codex-bridge 把这个问题发给当前项目的 Codex 桌面聊天」或提供已有聊天的 `codex://threads/<UUID>` 链接。

终端也可以直接调用，`project`、`session` 和 `request` 分别是项目根目录、桥接目录和交接消息文件的绝对路径。

```bash
bridge="$HOME/.gemini/config/plugins/codex-bridge/skills/codex-bridge/scripts/codex_bridge.py"
python3 "$bridge" check
python3 "$bridge" send --cwd "$project" --session-dir "$session" --message-file "$request"
python3 "$bridge" history --session-dir "$session" --output "$session/history.json"
python3 "$bridge" list --root "$project"
```

首次可加 `--thread-id` 连接已有的桌面聊天。后续复用同一桥接目录，返回的 `chat_url` 可直接打开桌面聊天。`history --after <轮次 ID>` 读取该轮以后的用户消息和 Codex 最终回复。原始 Markdown 文件保存在桥接目录中，可以从桌面消息里的路径打开。

## 环境

- Python 3.10+，已登录的 ChatGPT/Codex 桌面端及其 Codex CLI。
- 桌面桥接使用 `agent-desktop`，在 macOS 上需有系统辅助功能权限。保持桌面聊天的模型和权限设置。默认发送只读任务要求。
- 建议在使用 Git 的本地项目中将 `.codex-bridge/` 加入已有的忽略规则。
