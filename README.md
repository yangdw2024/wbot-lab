# W-BOT Lab

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24932752.svg)](https://doi.org/10.5281/zenodo.24932752)
[![Release](https://img.shields.io/github/v/release/yangdw2024/wbot-lab?style=flat-square&color=2563eb&label=Release)](https://github.com/yangdw2024/wbot-lab/releases) [![CI](https://img.shields.io/github/actions/workflow/status/yangdw2024/wbot-lab/windows.yml?branch=main&style=flat-square&logo=githubactions&logoColor=white&label=CI)](https://github.com/yangdw2024/wbot-lab/actions/workflows/windows.yml) [![Website](https://img.shields.io/badge/Website-Live_Portal-2563eb?style=flat-square&logo=githubpages&logoColor=white)](https://yangdw2024.github.io/wbot-lab/) [![License](https://img.shields.io/github/license/yangdw2024/wbot-lab?style=flat-square)](LICENSE) [![Platform](https://img.shields.io/badge/platform-Windows-475569?style=flat-square)](https://yangdw2024.github.io/wbot-lab/) [![MCP](https://img.shields.io/badge/MCP-Compatible-10b981?style=flat-square)](glama.json)

[简体中文](README.md) | [English](README_en.md)

**Windows 本地优先的微信群聊与私聊/个人备忘分析台、日历周期报告与 MCP 工具集。**

W-BOT Lab 允许你在本机安全、离线地导入标准官方聊天导出文件（CSV/JSON/TXT/HTML、Telegram/Discord/Slack/GitHub/Markdown）以及公开 Web/RSS 订阅源，在 `127.0.0.1` 网页看板中进行检索、Bug/待办提取和周期统计，并通过标准 stdio MCP 接入 Claude Desktop、Codex CLI、Cursor 或 DSH 等 AI 助手。

> **100% 本地处理 · 隐私边界声明**
> - **默认零联网**：本地 Web 看板、SQLite 数据库、FTS5/正则检索、Bug/待办提取和日/周/月/年 Markdown 报告均在本地离线完成，不会上传聊天记录。
> - **数据来源边界**：`v1.1.0` 已移除微信进程内存读密钥与窗口句柄采集模块，仅支持标准官方导出文件（CSV/JSON/TXT/HTML、Telegram/Discord/Slack/GitHub/Markdown）及公开 Web/RSS 连接器。
> - **可选能力边界**：MCP 工具与可选 AI 总结默认仅查询本地已导入数据；若连接到云端 AI 客户端或自行配置远端 LLM 接口，检索内容将随你的主动查询发送给对应模型服务。详见 [DISCLOSURE](DISCLOSURE)。


## 一键下载与安装

| 使用方式 | 适用人群 | 一键操作 |
|---|---|---|
| **Windows 绿色便携版（免装 Python/Node，最简单）** | 普通 Windows 用户 | 前往 [GitHub Releases](https://github.com/yangdw2024/wbot-lab/releases/latest) 下载 `W-BOT-Hub-win64-portable.zip`，解压后双击运行 |
| **DeepSeek Harness (DSH) 原生插件** | DSH 用户 | `dsh plugin add @yangdw2024/wbot-lab`（注册 `/wbot-chat-intel` 技能包；工作台与 stdio MCP 需本机 Python 3.10+ 手动配置） |
| **跨 AI Agent 一键安装技能（Claude / Codex / Cursor / Antigravity）** | 多 Agent 开发者 | `npx -y --package=@yangdw2024/wbot-lab wbot-setup` |
| **Windows 无 Node.js 一键装技能** | 无 Node 环境 | `irm https://raw.githubusercontent.com/yangdw2024/wbot-lab/main/scripts/install.ps1 | iex` |
| **npx 启动 Web 看板 / MCP 服务** | CLI / MCP 用户 | `npx -y @yangdw2024/wbot-lab --data-dir D:\wbot-data --browser` 或 `npx -y @yangdw2024/wbot-lab mcp --data-dir D:\wbot-data` |

---

## 核心特性（v1.1.0 · W-BOT Hub Open-Core 工业版）

- **Open-Core 合规连接器分层（`plugins.py`）**：
  - 默认内置完整合规连接器（标准 CSV/JSON/TXT/HTML、Telegram/Discord/Slack/GitHub/Markdown 官方导出适配器、ETag 网页/RSS/Atom 订阅、飞书/钉钉/企微/Discord/通用 Webhook、GitHub Issues 行动导出、26 工具 stdio MCP Server、混合语义检索引擎）。
- **混合语义检索（FTS5 + 本地零联网向量 / Embedding API）与 Ask Hub（`semantic_search.py`）**：
  - 结合 CJK 二元分词 FTS5（10 万行 ~51ms）与 SQLite 语义向量索引（内置零联网双语概念哈希 + NumPy 矩阵加速，并可选接 Ollama / OpenAI `/embeddings`），通过 RRF 融合排序解决“记得聊过某件事但忘了原词”的痛点；`Ask Hub` 支持点击 `[#ID]` 直达上下文与防提示词注入。
- **持久化后台任务队列、SSE 实时推送与自动化闭环（`task_queue.py` / `monitor.py`）**：
  - 新增 SQLite 持久化任务队列（`background_jobs`）与 `/api/events` SSE 实时事件流；支持**每日定时自动生成跨源晨报并推送至飞书/钉钉/企业微信/Discord/Webhook**（含统一 SSRF 私网与重定向防护）；Bug/待办看板支持一键生成带上下文证据的 **GitHub Issue Markdown 模板**（配置 `WBOT_GITHUB_TOKEN` 后可一键直推）。
- **一键 Windows 桌面可执行包 & 工业级运维（`desktop_launcher.py` / `ops.py` / `scripts/build_windows.py`）**：
  - 提供 PyInstaller 独立便携包构建脚本与 GitHub Actions 自动 Release 流水线（产出免 Node/免 Python 的 `W-BOT-Hub.exe` + `Start-WBOT-Hub.bat` + `SHA256SUMS.txt`）。
  - 内置首次使用引导向导、JSONL 轮转日志、自动脱敏诊断包导出（`wbot-hub diagnostics`，自动抹除微信号/密钥/内网 IP/本机用户名）、SQLite 备份轮换、媒体转写/OCR 队列（`media_pipeline.py`）及轻量 PWA 外壳。
- **增强型 MCP Server（26 个基础工具）**：
  - 包含 `hybrid_search`、`build_semantic_index`、`list_connectors`、`export_action_item_github`、`export_diagnostics`、`list_media_jobs`、`submit_media_text` 等工具，兼容 Claude Desktop / Codex / Cursor / DSH。

---

## 环境要求

- **操作系统**：跨平台支持（Windows / macOS / Linux）；离线 CSV/JSON/TXT/HTML、Web/RSS 与 stdio MCP 可跨平台运行
- **Node.js**：18+
- **Python**：3.10+（运行本地 Web 工作台与 26 工具 stdio MCP 服务需预先安装 Python 3.10+）

---

## 3 分钟快速开始

### 1. 安装（或源码运行）

核心工作台、官方导出解析（CSV/JSON/TXT/HTML、Telegram/Discord/Slack/GitHub/Markdown）、HTML 榜单、FTS5 混合检索与 26 工具 stdio MCP 服务仅依赖 **Node.js 18+** 与 **Python 3.10+ 标准库**：

```powershell
# 方式 A：通过 npm 安装
npm install -g @yangdw2024/wbot-lab

# 方式 B：或安装到指定目录
npm install --prefix E:\wbot-tools @yangdw2024/wbot-lab

# 如仅扩展可选插件/加密或独立打包依赖，可按需创建独立虚拟环境：
python -m venv E:\wbot-venv
E:\wbot-venv\Scripts\python.exe -m pip install -r requirements-wechat.txt
```

### 2. 先用脱敏示例数据体验看板

```powershell
# 生成脱敏合成群聊 + 个人 Bug 备忘演示数据到 E:\wbot-demo-data
python scripts\generate_mock_data.py --data-dir E:\wbot-demo-data

# 启动本地看板
node bin\wbot.js --data-dir E:\wbot-demo-data --timezone Asia/Shanghai --browser
```

### 3. 导入官方导出文件或订阅公开 Web / RSS 源

支持直接导入标准 `CSV / JSON / TXT / HTML`、`Telegram Desktop JSON`、`Discord`、`Slack`、`GitHub Issues/PR` 与 `Markdown/Obsidian` 导出，并在 `http://127.0.0.1:8765` 中配置定时 RSS/Atom 监控与持久化任务队列：

```powershell
# 启动本地工作台（指定独立数据目录）
node bin\wbot.js --data-dir E:\wbot-data --timezone Asia/Shanghai --browser

# 也可直接导出脱敏离线 HTML 看板
node bin\wbot.js boards --data-dir E:\wbot-data --timezone Asia/Shanghai --anonymize
```

打开 `http://127.0.0.1:8765`，在「导入与适配器」页面上传或粘贴官方导出记录，或在「实时监控与告警」中添加公开 RSS / Atom / GitHub Releases / 网页信息源。

---

## 接入 MCP 客户端

将以下配置添加到 Claude Desktop / Cursor / Codex / DSH 的 MCP 配置中（路径请替换为本机实际路径）：

```json
{
  "mcpServers": {
    "wbot-lab": {
      "command": "node",
      "args": [
        "E:\\wbot-tools\\node_modules\\@yangdw2024\\wbot-lab\\bin\\wbot.js",
        "mcp",
        "--python", "E:\\wbot-venv\\Scripts\\python.exe",
        "--data-dir", "E:\\wbot-data",
        "--timezone", "Asia/Shanghai"
      ]
    }
  }
}
```

---

## 许可协议与安全声明

- 本仓库原创代码采用 [MIT License](LICENSE)。
- 本发行包未捆绑进程内存密钥提取或专有数据库解密模块；可选的本地扩展依赖声明见 [`requirements-wechat.txt`](requirements-wechat.txt)。
- 使用前请阅读安全与合规声明：[DISCLOSURE](DISCLOSURE)。

---

## Governance & Resources

- **Interactive Website**: [https://yangdw2024.github.io/wbot-lab/](https://yangdw2024.github.io/wbot-lab/)
- **Trust & Policies**: [Security Policy](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Code of Conduct](CODE_OF_CONDUCT.md) · [Changelog](CHANGELOG.md)
