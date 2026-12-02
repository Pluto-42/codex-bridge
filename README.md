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

## 简介

**Codex Bridge** 是面向 **Google Antigravity** 的开源插件与技能（`/codex-bridge`），内置 **MCP 服务器与 Codex 桌面端原生中继**，直接打通 **Gemini（Antigravity）** 与本机已登录的 **OpenAI Codex 桌面端 / CLI**。

核心特性：
- **零抢占鼠标与窗口焦点**：插件内置的 `codex-desktop` MCP 通过 Codex 桌面端原生工具管道（`CODEX_APP_TOOLS_PIPE_PATH`）与伴生中继通信，发送消息时不唤起窗口、不移动鼠标、不打断用户当前操作，对话依然实时显示在 Codex 桌面端界面中。
- **单仓库内置，无需外部全局 MCP 包**：Antigravity 侧 MCP（`mcp_config.json` + `mcp/codex-desktop-mcp.mjs`）与 Codex 侧伴生中继（`mcp/native-relay-companion.mjs`）均打包在本插件内，不依赖 Claude Desktop 账号，也不修改 Antigravity 宿主 `config.json`。
- **支持新建桌面聊天与多轮续接**：原生支持 `list_codex_projects`、`list_codex_threads`、`create_codex_thread`、`send_to_codex_thread`、`read_codex_thread` 与 `read_codex_delivery`，人类可在 Codex 桌面端随时插话。
- **无损 UTF-8 交接与防重发**：长任务书以 UTF-8 Markdown 信封写入 `.codex-bridge/<topic>/`，基于 UUID `requestId` 持久化回执防重复投递。
- **上游协议同步追踪**：通过 `mcp/upstream-manifest.json` 与 `mcp/sync-upstream.mjs` 跟踪上游 `buidangminh23/codex-mcp-bridge` 的原生管道协议演进。

---

## 工作原理

### 1. 四步日常协作闭环

<p align="center">
  <img src="./assets/workflow.svg" alt="Codex Bridge 4-Step Usage Workflow" width="100%" />
</p>

### 2. 跨平台架构与自动路由

<p align="center">
  <img src="./assets/architecture.svg" alt="Codex Bridge Cross-Platform Architecture" width="100%" />
</p>

<details>
<summary>查看内置原生中继时序图（Mermaid）</summary>

```mermaid
sequenceDiagram
    autonumber
    actor User as 开发者
    participant AGY as Antigravity (Gemini)<br/>/codex-bridge
    participant MCP as 插件内置 MCP<br/>(codex-desktop-mcp.mjs)
    participant Relay as Codex 伴生中继<br/>(native-relay-companion.mjs)
    participant Codex as Codex 桌面端原生管道<br/>(CODEX_APP_TOOLS_PIPE_PATH)

    User->>AGY: 调用 /codex-bridge 委派或咨询任务
    AGY->>MCP: 调用 list_codex_threads / send_to_codex_thread
    MCP->>Relay: 通过本地 0600 Unix Socket / Named Pipe 转发 NDJSON 请求
    Relay->>Codex: 经 4 字节帧 JSON-RPC 调用 codex_app 原生工具
    Codex-->>User: 桌面聊天实时展示消息与回复（无抢焦点、无移动鼠标）
    opt 人类随时介入
        User->>Codex: 直接在 Codex 桌面端补充要求
    end
    AGY->>MCP: 调用 read_codex_thread 读取最新轮次与完整回复
    MCP-->>AGY: 返回完整对话历史与最终答复
```

</details>

---

## 跨平台通道矩阵

| 优先级 | 适用平台 | 使用通道 | 桌面前端可见 | 是否抢占鼠标或焦点 |
| :---: | --- | --- | :---: | :---: |
| **1（默认优先）** | **Windows & macOS** | 插件内置 `codex-desktop` MCP + `codex-bridge-relay` | **是** | **否** |
| **2（兼容外部）** | **Windows & macOS** | 外部 `agent-bridge` MCP | **是** | **否** |
| **3（macOS 回退）** | **仅 macOS** | `codex_bridge.py` + `agent-desktop` | **是** | 会激活窗口 |
| **4（显式无头）** | **Windows & macOS** | `codex_bridge.py send --exec` | 否（后台独立） | **否** |

---

## 快速开始

### 第一步：克隆插件到 Antigravity

**macOS：**
```bash
git clone https://github.com/Pluto-42/codex-bridge.git "$HOME/.gemini/config/plugins/codex-bridge"
```

**Windows（PowerShell）：**
```powershell
git clone https://github.com/Pluto-42/codex-bridge.git "$env:USERPROFILE\.gemini\config\plugins\codex-bridge"
```

> 环境要求：**Node.js 22.13+**、**Python 3.10+**，本机已安装并登录 **OpenAI Codex 桌面端**。

### 第二步：安装内置 MCP 依赖并初始化 Codex 伴生中继

**macOS：**
```bash
npm --prefix "$HOME/.gemini/config/plugins/codex-bridge/mcp" install
node "$HOME/.gemini/config/plugins/codex-bridge/mcp/setup-relay.mjs"
```

**Windows（PowerShell）：**
```powershell
npm --prefix "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\mcp" install
node "$env:USERPROFILE\.gemini\config\plugins\codex-bridge\mcp\setup-relay.mjs"
```

`setup-relay.mjs` 会自动完成两件事：
1. 在 `~/.codex/config.toml` 中注册 `codex-bridge-relay`（macOS 自动使用 Codex 桌面端自带 OpenAI 签名的 `cua_node` 运行，并配置 `env_vars` 透传 `CODEX_APP_TOOLS_PIPE_PATH`）。
2. 初始化专用的内部执行线程 ID，写入 `~/.codex/codex-bridge-relay.json`（权限 `0600`）。

完成后**重启一次 Codex 桌面端**即可让原生中继生效。Antigravity 会自动读取插件根目录的 `mcp_config.json` 并加载 `codex-bridge_codex-desktop` MCP 服务器。

### 第三步：运行自检与测试

```bash
# 查看 Codex 侧伴生中继注册状态
node "$HOME/.gemini/config/plugins/codex-bridge/mcp/setup-relay.mjs" --status

# 运行内置 MCP 与原生管道端到端测试
npm --prefix "$HOME/.gemini/config/plugins/codex-bridge/mcp" test
```

### 同步上游协议更新

本插件原生管道层同步自 [`buidangminh23/codex-mcp-bridge`](https://github.com/buidangminh23/codex-mcp-bridge)，跟踪清单位于 [mcp/upstream-manifest.json](./mcp/upstream-manifest.json)。随时可检查上游最新变化：

```bash
node "$HOME/.gemini/config/plugins/codex-bridge/mcp/sync-upstream.mjs" --fetch
```

---

## 仓库结构

| 路径 | 用途 |
| --- | --- |
| `plugin.json` | Antigravity 插件清单（`v1.3.0`） |
| `mcp_config.json` | Antigravity 自动加载的内置 MCP 配置（`${PLUGIN_ROOT}` / `${PLUGIN_DATA}`） |
| `mcp/codex-desktop-mcp.mjs` | Antigravity 侧内置 MCP 服务器（7 个桌面聊天工具与持久化回执存储） |
| `mcp/native-relay-companion.mjs` | Codex 桌面端侧伴生中继 MCP（连接 `CODEX_APP_TOOLS_PIPE_PATH`） |
| `mcp/native-relay-core.mjs` | 跨平台原生管道协议层、签名 Node 解析与本地 Socket 传输 |
| `mcp/setup-relay.mjs` | 跨平台一键注册 / 检查 / 卸载 Codex 伴生中继脚本 |
| `mcp/sync-upstream.mjs` | 上游协议源码拉取与版本比对脚本 |
| `mcp/upstream-manifest.json` | 上游同步版本与文件映射清单 |
| `mcp/test/relay-and-mcp.test.mjs` | 原生管道、伴生中继与 MCP 服务器端到端集成测试 |
| `skills/codex-bridge/SKILL.md` | Antigravity `/codex-bridge` 技能核心指令 |
| `skills/codex-bridge/references/handoff-protocol.md` | 双智能体无损交接信封规范 |
| `skills/codex-bridge/scripts/codex_bridge.py` | 命令行桥接工具（macOS 回退模式与 `--exec` 无头模式） |
| `skills/codex-bridge/scripts/desktop_bridge.py` | macOS `agent-desktop` 与 `codex app-server` 客户端 |

---

## 致谢与协议

- Codex 桌面端原生管道中继协议参考开源项目 [`buidangminh23/codex-mcp-bridge`](https://github.com/buidangminh23/codex-mcp-bridge)（MIT License）。
- macOS 本地辅助功能回退通道依托开源项目 [`vercel-labs/agent-desktop`](https://github.com/vercel-labs/agent-desktop)。
- 本项目基于 [MIT License](./LICENSE) 开源。
