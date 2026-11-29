# W-BOT Lab

[简体中文](README.md) | [English](README_en.md)

**Windows 本地优先的微信群聊与私聊/个人备忘分析台、日历周期报告与 MCP 工具集。**

W-BOT Lab 允许你在本机安全、只读地导入已登录桌面端微信（4.x）中的指定群聊、私聊或个人备忘窗口（例如日常用于记录 Bug/灵感的本人对话窗口），在 `127.0.0.1` 网页看板中进行检索、Bug/待办提取和周期统计，并通过标准 stdio MCP 接入 Claude Desktop、Codex CLI、Cursor 或 DSH 等 AI 助手。

> **100% 本地处理 · 隐私边界声明**
> - **默认零联网**：本地 Web 看板、SQLite 数据库、FTS5/正则检索、Bug/待办提取和日/周/月/年 Markdown 报告均在本地离线完成，不会上传聊天记录。
> - **不侵入微信运行逻辑**：只对微信本地数据库与 WAL 做只读快照复制与校验，从本机已登录微信进程内存中提取只读解密密钥且**不落盘保存密钥**，不注入代码、不自动发消息、不抓包逆向网络协议。
> - **可选能力边界**：MCP 工具与可选 AI 总结默认仅查询本地已导入数据；若连接到云端 AI 客户端或自行配置远端 LLM 接口，检索内容将随你的主动查询发送给对应模型服务。详见 [DISCLOSURE](DISCLOSURE)。

---

## 界面预览（Preview）

> 说明：以下为视觉展示占位路径，欢迎运行 `scripts/generate_mock_data.py` 生成脱敏演示数据后截图补齐。

| 本地分析看板（Dashboard） | 日历周期报告（Calendar Report） | MCP 客户端联动（MCP Demo） |
|---|---|---|
| ![Dashboard](docs/assets/dashboard.png) | ![Calendar Report](docs/assets/calendar-report.png) | ![MCP Demo](docs/assets/mcp-demo.png) |

---

## 核心特性（v0.3.0）

- **群聊 + 私聊 + 本人备忘全支持**：
  - 既支持 `@chatroom` 群聊，也支持私聊联系人、文件传输助手以及**本人对话窗口**（通过群名、备注、昵称或微信号/ID 匹配）。
  - 支持在安全授权下发现本机有消息记录的微信会话列表（仅列出元数据，不直接导入正文）。
- **Bug 与备忘自动提取**：
  - 零联网规则引擎自动识别聊天记录中的 **Bug/报错线索、TODO/待办、代码路径/命令、网页链接**，支持一键查看前后上下文。
- **高级检索与周期报告**：
  - 支持多关键词、正则表达式、日期范围、发送者与会话类型筛选，并带分页及消息上下文回查。
  - 按日、周一至周日周、月、年生成带消息 `#ID` 证据的 Markdown 报告，支持自定义 IANA 时区（`--timezone Asia/Shanghai` / `America/Phoenix` 等）。
- **实时监控、多信息源订阅与重要告警（`monitor.py` / `sources.py` / `web_ingest.py`）**：
  - 支持同时订阅**多个微信群聊/私聊/个人备忘**与**任意网页/RSS/Atom/GitHub Releases/JSON 网址**，所有信息源统一进入本地 SQLite 并支持 FTS5 检索与榜单统计。
  - 微信实时巡检采用文件指纹零开销快检（数据库/WAL 未变动时不触发解密）；支持自定义关键词/正则告警规则，命中重要消息（如 Bug 报错、额度重置、版本发布）后自动推送至 Web 告警流、浏览器通知、Windows 桌面弹窗或可选 Webhook。
- **增强型 MCP Server**：
  - 提供 `list_groups`、`list_chats`、`get_group_stats`、`get_daily_report`、`get_member_profile`、`search_messages`、`get_data_coverage`、`get_period_report`、`get_messages_by_range`、`extract_action_items`、`get_chat_context`、`get_visual_boards`、`list_alerts`、`list_sources` 共 14 个只读分析工具；显式传入 `--enable-live-sync` 时额外开放 `list_live_wechat_chats` 与 `sync_wechat_chat`。
- **多维榜单与独立 HTML 可视化（`visual_boards.py` / `wbot-lab boards`）**：
  - 一键生成成员发言活跃榜、24 小时昼夜热力图、星期分布、每日趋势、AI 模型/工具热度榜、分享域名资源榜、峰值活跃日榜与 Bug/待办榜，支持 `--anonymize` 成员打码导出。
  - 完整端到端工作流与多平台泛化指南见 [docs/WORKFLOW_GUIDE.md](docs/WORKFLOW_GUIDE.md)，配套通用技能位于 [skill/wbot-chat-intel/SKILL.md](skill/wbot-chat-intel/SKILL.md)。
- **数据完整性与安全护栏**：
  - SQLCipher 页级 HMAC 校验 + SQLite WAL 已提交帧验证；发现源记录冲突时整批中止并记录至 `sync_conflicts` 审计表，避免静默覆盖。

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
