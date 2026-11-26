---
name: codex-bridge
description: >-
  Use this skill whenever the user wants Gemini to communicate with the local
  OpenAI Codex / ChatGPT CLI, relay prompts or context to Codex, fetch Codex's
  verbatim response, or hold a multi-turn lossless conversation between Gemini
  and Codex without truncation, shell-escaping corruption, or summary drift.
---

# Codex Bridge（双智能体无损互通技能）

通过本地桥接脚本 [codex_bridge.py](./scripts/codex_bridge.py) 驱动本机已认证的 `codex.exe`，保证 Gemini 与 Codex 之间传递的信息在编码、长度、结构与多轮上下文上完整无误。

## 核心规则

1. **禁止命令行拼接正文**：先把待发送内容用 `write_file` 写成 UTF-8 文件，再通过 `--message-file` 经标准输入传给 `codex.exe`，避免 PowerShell 引号、换行符、中文字符与 `$` 符号失真。
2. **原文引用与路径直达**：传递代码、文档、日志或数据时，必须提供绝对路径与行号范围让对方直接读取源文件；涉及用户原始要求与硬性约束时保留原文，禁止擅自压缩删减。
3. **完整读取回复文件**：脚本执行后会返回 JSON 回执，其中包含 `response_file` 与 `response_sha256`。必须使用 `read_file` 读取 `response_file` 全文（超长时分页读完），禁止只看命令行摘要。
4. **多轮会话续接**：同一主题的后续轮次必须传入相同的 `--session-dir`，脚本会自动读取 `session.json` 中的 `codex_thread_id` 并调用 `codex exec resume`，由 Codex 保持完整历史上下文。
5. **权限边界清晰**：纯讨论、问答、方案核对与审查统一使用默认 `--sandbox read-only`；仅在用户明确允许对方修改项目文件时才使用 `--sandbox workspace-write`。
6. **中间文件隔离**：会话记录默认保存在工作区下的 `.codex-bridge/<session>/`（请提醒用户将 `.codex-bridge/` 加入 `.gitignore`）；无活动工作区时保存在 `~/.gemini/antigravity/scratch/codex-bridge-sessions/<session>/`。禁止读写 `/tmp`。

## 标准操作流程

详细消息信封格式见 [handoff-protocol.md](./references/handoff-protocol.md)。

### 1. 环境自检（首次或怀疑路径变更时）

```powershell
python "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\skills\codex-bridge\scripts\codex_bridge.py" check
```

### 2. 准备消息文件

用 `write_file` 在本次会话目录（例如 `<workspace>\.codex-bridge\<topic>\draft-request.md`）写入完整 UTF-8 消息。正文需包含：
- 目标与用户原话
- 已验证事实与约束
- 相关文件绝对路径与行号
- 需对方回答的具体条目与期望返回结构

### 3. 发起首轮或续接多轮调用

首轮与后续轮次均使用同一命令（通过保持 `--session-dir` 不变自动续接 `codex_thread_id`）：

```powershell
python "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\skills\codex-bridge\scripts\codex_bridge.py" send `
  --cwd "<working-directory>" `
  --session-dir "<session-directory>" `
  --message-file "<session-directory>\draft-request.md" `
  --sandbox read-only
```

可选参数：
- `--model <MODEL>`：显式指定模型；省略时沿用 `~/.codex/config.toml` 默认配置。
- `--reasoning-effort <LEVEL>`：显式覆盖推理强度（如 `medium`、`high`、`xhigh`）。
- `--image <FILE>`：附加本地图片路径（可重复传入多个）。
- `--output-schema <FILE>`：强制对方按指定 JSON Schema 输出最终回复。
- `--thread-id <UUID>`：手动指定已有 Codex 会话 UUID 进行续接。
- `--timeout <SECONDS>`：单轮调用超时秒数，默认 `600` 秒。

说明：`codex.exe` 需要访问网络并写入 `~/.codex/` 会话状态；若在沙箱内因网络或权限受限报错，按终端沙箱规范处理后重试。

### 4. 读取回执与完整回复

1. 检查命令返回的 JSON 中 `"status": "ok"`、`"codex_thread_id"` 与 `"response_file"`。
2. 用 `read_file` 完整读取 `response_file`（如 `turn-001-response.md`）。
3. 将对方回复中的完整结论、精确数据、文件路径与待澄清问题原样传达给用户，或继续准备下一轮 `draft-request.md` 发起续接对话。

### 5. 查看会话记录

```powershell
python "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\skills\codex-bridge\scripts\codex_bridge.py" status --session-dir "<session-directory>"
python "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\skills\codex-bridge\scripts\codex_bridge.py" list --root "<working-directory>"
```
