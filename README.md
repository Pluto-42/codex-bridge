# codex-bridge

用于 Google Antigravity（Gemini）与本地 OpenAI Codex CLI 之间进行无损信息互通的插件与技能包。

## 核心能力

- **UTF-8 文件经标准输入传参**：通过 `codex exec -` 传输正文，规避 Windows PowerShell 引号、换行符、中文字符与 `$` 符号转义损坏。
- **独立文件承接完整回复**：通过 `-o` 落盘完整回复并通过 `--json` 采集事件流，隔离终端进度输出与截断。
- **多轮会话原生续接**：在 `session.json` 中记录 `codex_thread_id` 与每轮请求/回复的字节数和 SHA-256 校验值；复用同一 `--session-dir` 时自动调用 `codex exec resume` 续接线程。
- **自动发现本机 `codex.exe`**：按 `--codex-bin`、`CODEX_BRIDGE_BIN`、`PATH`、`%LOCALAPPDATA%\OpenAI\Codex\bin\*\codex.exe`、`%USERPROFILE%\.codex\.sandbox-bin\codex.exe` 顺序定位最新可执行文件。

## 目录结构

```text
codex-bridge/
├── plugin.json
├── README.md
├── .gitignore
└── skills/
    └── codex-bridge/
        ├── SKILL.md
        ├── references/
        │   └── handoff-protocol.md
        └── scripts/
            └── codex_bridge.py
```

## 安装方式

将本仓库克隆到 Antigravity 全局插件目录即可自动加载：

```powershell
git clone https://github.com/Pluto-42/codex-bridge.git "$env:USERPROFILE\.gemini\config\plugins\codex-bridge"
```

## 使用方式

### 在 Gemini 对话中调用

- 首轮发送：`用 codex-bridge 把当前问题与 <文件绝对路径> 完整发给 Codex，把回复原样带回`
- 续接多轮：`用 codex-bridge 续接刚才的 Codex 会话，追问 <新问题>`
- 写入权限：`用 codex-bridge 以 workspace-write 权限把 <任务> 交给 Codex`（默认 `read-only`）

### 在终端直接调用

```powershell
# 环境自检
python "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\skills\codex-bridge\scripts\codex_bridge.py" check

# 发送首轮或续接多轮消息
python "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\skills\codex-bridge\scripts\codex_bridge.py" send `
  --cwd "<working-directory>" `
  --session-dir "<working-directory>\.codex-bridge\topic-1" `
  --message-file "<working-directory>\.codex-bridge\topic-1\draft-request.md" `
  --sandbox read-only

# 查看会话状态与列表
python "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\skills\codex-bridge\scripts\codex_bridge.py" status --session-dir "<working-directory>\.codex-bridge\topic-1"
python "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\skills\codex-bridge\scripts\codex_bridge.py" list --root "<working-directory>"
```

## 环境依赖

- Python 3.10+（仅使用标准库，无第三方依赖）
- 本机已安装并登录 OpenAI Codex CLI / Desktop
