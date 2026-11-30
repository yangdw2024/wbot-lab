# W-BOT Lab

[简体中文](README.md) | [English](README_en.md)

**Windows 本地优先的微信群聊与私聊/个人备忘分析台、日历周期报告与 MCP 工具集。**

W-BOT Lab 允许你在本机安全、只读地导入已登录桌面端微信（4.x）中的指定群聊、私聊或个人备忘窗口（例如日常用于记录 Bug/灵感的本人对话窗口），在 `127.0.0.1` 网页看板中进行检索、Bug/待办提取和周期统计，并通过标准 stdio MCP 接入 Claude Desktop、Codex CLI、Cursor 或 DSH 等 AI 助手。

> **100% 本地处理 · 隐私边界声明**
> - **默认零联网**：本地 Web 看板、SQLite 数据库、FTS5/正则检索、Bug/待办提取和日/周/月/年 Markdown 报告均在本地离线完成，不会上传聊天记录。
> - **不侵入微信运行逻辑**：只对微信本地数据库与 WAL 做只读快照复制与校验，从本机已登录微信进程内存中提取只读解密密钥且**不落盘保存密钥**，不注入代码、不自动发消息、不抓包逆向网络协议。
> - **可选能力边界**：MCP 工具与可选 AI 总结默认仅查询本地已导入数据；若连接到云端 AI 客户端或自行配置远端 LLM 接口，检索内容将随你的主动查询发送给对应模型服务。详见 [DISCLOSURE](DISCLOSURE)。


## 一键下载与安装

| 使用方式 | 适用人群 | 一键操作 |
|---|---|---|
| **Windows 绿色便携版（免装 Python/Node，最简单）** | 普通 Windows 用户 | 前往 [GitHub Releases](https://github.com/yangdw2024/wbot-lab/releases/latest) 下载 `W-BOT-Hub-win64-portable.zip`，解压后双击运行 |
| **DeepSeek Harness (DSH) 原生插件** | DSH 用户 | `dsh plugin add @yangdw2024/wbot-lab`（或在插件市场搜索 `wbot-lab` 一键安装，自动挂载 `/wbot-chat-intel` 技能） |
| **跨 AI Agent 一键安装技能（Claude / Codex / Cursor / Antigravity）** | 多 Agent 开发者 | `npx -y --package=@yangdw2024/wbot-lab wbot-setup` |
| **Windows 无 Node.js 一键装技能** | 无 Node 环境 | `irm https://raw.githubusercontent.com/yangdw2024/wbot-lab/main/scripts/install.ps1 | iex` |
| **npx 启动 Web 看板 / MCP 服务** | CLI / MCP 用户 | `npx -y @yangdw2024/wbot-lab --data-dir D:\wbot-data --browser` 或 `npx -y @yangdw2024/wbot-lab mcp --data-dir D:\wbot-data` |

---

## 界面预览（Preview）

> 说明：以下为视觉展示占位路径，欢迎运行 `scripts/generate_mock_data.py` 生成脱敏演示数据后截图补齐。

| 本地分析看板（Dashboard） | 日历周期报告（Calendar Report） | MCP 客户端联动（MCP Demo） |
|---|---|---|
| ![Dashboard](docs/assets/dashboard.png) | ![Calendar Report](docs/assets/calendar-report.png) | ![MCP Demo](docs/assets/mcp-demo.png) |

---

## 核心特性（v1.0.0 · W-BOT Hub Open-Core 工业版）

- **Open-Core 合规连接器分层（`plugins.py`）**：
  - 核心产品默认内置 **7 大完全合规连接器**（标准 CSV/JSON/TXT、Telegram/Discord/Slack/GitHub/Markdown 官方导出适配器、ETag 网页/RSS/Atom 订阅、飞书/钉钉/企微/Discord/通用 Webhook、GitHub Issues 行动导出、25 工具 MCP Server、混合语义检索引擎）；本机微信 4.x 只读快照作为独立解耦的**社区可选插件**，仅在显式授权 `--wechat-dir` 时启用。
- **混合语义检索（FTS5 + 本地零联网向量 / Embedding API）与 Ask Hub（`semantic_search.py`）**：
  - 结合 CJK 二元分词 FTS5（10 万行 ~51ms）与 SQLite 语义向量索引（内置零联网双语概念哈希 + NumPy 矩阵加速，并可选接 Ollama / OpenAI `/embeddings`），通过 RRF 融合排序解决“记得聊过某件事但忘了原词”的痛点；`Ask Hub` 支持点击 `[#ID]` 直达上下文与防提示词注入。
- **持久化后台任务队列、SSE 实时推送与自动化闭环（`task_queue.py` / `monitor.py`）**：
  - 新增 SQLite 持久化任务队列（`background_jobs`）与 `/api/events` SSE 实时事件流；支持**每日定时自动生成跨源晨报并推送至飞书/钉钉/企业微信/Discord/Webhook**；Bug/待办看板支持一键生成带上下文证据的 **GitHub Issue Markdown 模板**（配置 `WBOT_GITHUB_TOKEN` 后可一键直推）。
- **一键 Windows 桌面可执行包 & 工业级运维（`desktop_launcher.py` / `ops.py` / `scripts/build_windows.py`）**：
  - 提供 PyInstaller 独立便携包构建脚本与 GitHub Actions 自动 Release 流水线（产出免 Node/免 Python 的 `W-BOT-Hub.exe` + `Start-WBOT-Hub.bat` + `SHA256SUMS.txt`）。
  - 内置首次使用引导向导、JSONL 轮转日志、自动脱敏诊断包导出（`wbot-hub diagnostics`，自动抹除微信号/密钥/内网 IP/本机用户名）、SQLite 备份轮换、媒体转写/OCR 队列（`media_pipeline.py`）及轻量 PWA 外壳。
- **增强型 MCP Server（25 个基础工具 + 2 个可选实时同步工具）**：
  - 新增 `hybrid_search`、`build_semantic_index`、`list_connectors`、`export_action_item_github`、`export_diagnostics`、`list_media_jobs`、`submit_media_text` 等工具，兼容 Claude Desktop / Codex / Cursor / DSH。

---

## 环境要求

- **操作系统**：Windows（用于本机微信 4.x 读取；离线 CSV/JSON/TXT 导入与合成测试可跨平台运行）
- **Node.js**：18+
- **Python**：3.10+（如需直读微信数据库，需安装 `requirements-wechat.txt` 中的 `cryptography`、`zstandard`、`tzdata`）
- **微信桌面端**：Windows 微信 4.x（已在 `4.2.0.13` 实测；其他版本兼容性未全面验证）

---

## 3 分钟快速开始

### 1. 安装（或源码运行）

```powershell
# 方式 A：通过 npm 安装
npm install --prefix E:\wbot-tools --cache E:\wbot-npm-cache @yangdw2024/wbot-lab

# 准备独立 Python 虚拟环境并安装微信读取依赖
E:\Python\python.exe -m venv E:\wbot-venv
E:\wbot-venv\Scripts\python.exe -m pip install -r E:\wbot-tools\node_modules\@yangdw2024\wbot-lab\requirements-wechat.txt
```

### 2. 先用脱敏示例数据体验看板（无需真实微信）

```powershell
# 生成脱敏合成群聊 + 个人 Bug 备忘演示数据到 E:\wbot-demo-data
E:\wbot-venv\Scripts\python.exe scripts\generate_mock_data.py --data-dir E:\wbot-demo-data

# 启动本地看板
node bin\wbot.js --python E:\wbot-venv\Scripts\python.exe --data-dir E:\wbot-demo-data --timezone Asia/Shanghai --browser
```

### 3. 连接本机已登录微信（支持群聊与私聊/本人备忘）

确保电脑微信已登录，然后显式授权需要读取的会话（可重复传入多个 `--chat`，或使用 `--allow-all-chats` 允许在看板中发现并同步任意本地会话）：

```powershell
node bin\wbot.js `
  --python E:\wbot-venv\Scripts\python.exe `
  --data-dir E:\wbot-data `
  --wechat-dir D:\WeChatData\xwechat_files `
  --chat "你的群聊名称" `
  --chat "你的个人备忘窗口" `
  --timezone Asia/Shanghai `
  --browser
```

打开 `http://127.0.0.1:8765`，在「同步与周期报告」页点击 **同步本机历史**，或在传入 `--allow-all-chats` 后点击 **发现本机微信会话** 一键选择目标对话。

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

> 如需允许 AI 客户端直接触发本机微信会话发现与同步，可额外在 `args` 中加入 `"--wechat-dir"`, `"D:\\WeChatData\\xwechat_files"`, `"--allow-all-chats"`, `"--enable-live-sync"`（请先评估你的模型隐私边界）。

---

## 许可协议与致谢

- 本仓库原创代码采用 [MIT License](LICENSE)。
- 内置的第三方数据库读取模块 `vendor/wechat_db_source/db.py` 遵循其原始的 [Apache-2.0 License](vendor/wechat_db_source/LICENSE)，来源说明见 [SOURCE.md](vendor/wechat_db_source/SOURCE.md)。
- 使用前请阅读安全与合规声明：[DISCLOSURE](DISCLOSURE)。
