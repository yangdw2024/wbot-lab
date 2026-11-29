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

## 核心特性（v0.5.0 · W-BOT Hub）

- **群聊 + 私聊 + 本人备忘 + 网页/RSS + 多平台导入全支持**：
  - 支持 `@chatroom` 群聊、私聊联系人、文件传输助手、本人备忘窗口、多微信账号筛选（`--account`）以及外部 **RSS / Atom / GitHub Releases / JSON / 网页**，内置 `<appmsg>` XML 富媒体卡片（链接标题、引用回复、文件、位置）与系统消息深度解析（`wechat_msg_parser.py`）。
  - 支持单快照多会话批处理与 `sort_seq` 高水位增量同步，以及完整多平台适配器（`adapters.py`：Telegram 转发/回复/附件、DiscordChatExporter 与官方数据包 CSV/JSON、Slack JSON、GitHub Issues/PR、Markdown/Obsidian 笔记，均可在看板直接导入）。
- **Ask Hub 证据问答、跨源简报、媒体转写队列与 Bug/待办看板**：
  - 启用 CJK 二元分词 FTS5 全文检索（10 万级数据 ~51ms 命中，支持旧库 NULL 自愈与 `media_text` 联合索引），提供 **Ask Hub** 问答（点击 `[#ID]` 直达原文上下文，防提示词注入）与 **每日/每周跨源情报简报**（`briefing.py` + 历史简报回溯）。
  - 新增本地 **媒体转写/OCR 任务队列**（`media_pipeline.py`），支持语音/图片转写文本回写并即时进入 FTS5 检索；持久化 **Bug 与待办行动看板**（`action_items`），支持状态流转与手工新增。
- **实时监控、多平台 Webhook 推送与告警降噪（`monitor.py` / `sources.py` / `web_ingest.py`）**：
  - 微信巡检采用数据库文件指纹快检，网页源支持 `ETag`/`Last-Modified` 条件请求与安全 SSRF 防护；重要告警支持**冷却时间窗聚合去重**与 Windows 桌面弹窗/浏览器通知/**飞书·钉钉·企业微信·Discord·通用 Webhook**（支持一键测试推送）。
- **增强型 MCP Server、Windows 托盘/诊断与轻量 PWA（`tray_app.py` / `sw.js`）**：
  - 提供 **20 个基础工具**（含 `ask_hub`、`generate_briefing`、`list_action_items`、`update_action_item`、`list_media_jobs`、`submit_media_text`、`list_alerts`、`list_sources` 等）+ 2 个可选实时同步工具；CLI 提供 `wbot-hub` 别名、`--account`、`doctor` 健康诊断、`tray` 常驻守护与 `boards` 导出；看板支持仅缓存静态壳的轻量 PWA 离线外壳（绝不缓存 `/api/*`）。
- **数据完整性与安全护栏**：
  - SQLCipher 页级 HMAC 校验 + SQLite WAL 已提交帧验证；发现源记录冲突时整批中止并记录至 `sync_conflicts` 审计表，支持在看板可视化裁决（`keep_old` / `accept_new` / `ignore`）。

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
