---
name: wbot-chat-intel
description: 通用本地优先聊天数据分析、多维榜单可视化、Bug/备忘提取与 MCP 接入工作流技能（基于 W-BOT Lab，零硬编码，适用于任意 Windows 电脑的微信 4.x 群聊/私聊/个人备忘或任意 CSV/JSON/TXT 对话导出）。覆盖：自动环境探测与隔离数据目录初始化、微信只读快照同步与多会话发现、活跃榜/24h热力榜/AI工具榜/分享域名榜/Bug线索榜生成与独立 HTML 看板导出、正则检索与上下文回查、以及一键接入 stdio MCP 客户端。当用户提到“分析微信群聊”“整理某个群的排行榜/热力图/资源榜”“提取个人备忘/Bug记录”“导出聊天可视化看板”或“把聊天记录接成 MCP 给 AI 查询”时使用。
---

# W-BOT Chat Intelligence · 通用本地聊天分析与榜单可视化工作流

本技能将 **W-BOT Lab** 的完整闭环能力封装为可移植、零硬编码的标准工作流，支持**微信 4.x 群聊 / 私聊 / 本人备忘窗口**，也可直接泛化到任意平台的 `CSV / JSON / TXT` 对话导出。

---

## 1. 铁律与隐私红线（必须严格遵守）

1. **源码与数据物理隔离**：`--data-dir` 必须位于代码仓库之外的独立可写目录。严禁把真实聊天数据库（`.sqlite3`）、导出报告、备份或 `runtime/` 临时目录放进任何 Git 仓库。
2. **绝不泄露真实隐私到公开位置**：
   - 对外展示、截图、发帖或提交仓库前，**必须使用脱敏示例数据**（`scripts/generate_mock_data.py`）或开启 `--anonymize` 对成员名哈希打码。
   - 严禁在文档、Skill、测试脚本或提交记录中硬编码个人微信号（`wxid_*`）、群名、昵称、本机路径或 API 密钥。
3. **只读微信数据库，密钥不落盘**：微信直连仅复制只读快照并验证 SQLCipher 页级 HMAC 与 WAL 提交边界；必须由用户在本地保持微信登录并明确授权目标会话（`--chat` 或 `--allow-all-chats`）。
4. **冲突保护**：源记录内容/时间变化触发冲突时默认整批中止并记入 `sync_conflicts`，不静默覆盖已有记录。
5. **诚实口径**：规则统计、关键词榜单与 Bug 提取不能替代完整语义阅读；图片/语音/视频正文未解析；本地收录范围不代表群聊全历史。

---

## 2. 一键脚本与快速启动

本技能自带零硬编码一键脚本 `scripts/one_click_wbot.ps1`，会自动探测本机 Python（含 `cryptography`）、Node.js、`wbot-lab` 源码或 npm 全局/本地安装位置以及 `xwechat_files` 目录：

```powershell
# 1) 零微信脱敏演示（生成合成群聊 + 个人 Bug 备忘并启动看板）
powershell -ExecutionPolicy Bypass -File scripts\one_click_wbot.ps1 -Mode demo -DataDir E:\wbot-demo

# 2) 只读发现本机已登录微信中有记录的会话列表（不导入正文）
powershell -ExecutionPolicy Bypass -File scripts\one_click_wbot.ps1 -Mode discover -DataDir E:\wbot-data

# 3) 同步指定群聊或私聊/备忘窗口并生成多维榜单 HTML
powershell -ExecutionPolicy Bypass -File scripts\one_click_wbot.ps1 -Mode sync -DataDir E:\wbot-data -Chat "目标群名或备忘窗口" -Timezone Asia/Shanghai
powershell -ExecutionPolicy Bypass -File scripts\one_click_wbot.ps1 -Mode boards -DataDir E:\wbot-data -Chat "目标群名或备忘窗口" -Anonymize

# 4) 启动本地 Web 看板（含 榜单与可视化 / Bug与备忘提取 / 正则与上下文回查）
powershell -ExecutionPolicy Bypass -File scripts\one_click_wbot.ps1 -Mode web -DataDir E:\wbot-data -AllowAllChats -Browser
```

---

## 3. 标准执行流程（Agent 协同 5 步走）

### 第 1 步：探测运行环境与数据源
只读检查：
- `wbot-lab` 源码目录（或已安装的 `@yangdw2024/wbot-lab`）；
- 可用的 Python 3.10+（需能 `import cryptography, zstandard, zoneinfo`）与 Node.js 18+；
- 数据源类型：
  - **本机微信 4.x**：检查 `Weixin.exe` 是否运行登录及注册表 `HKCU:\Software\Tencent\Weixin` / `xwechat_files` 路径；
  - **外部导出文件**：`CSV / JSON / TXT` 或按 `references/adapter-generalization.md` 转换的其他平台记录。

### 第 2 步：建立隔离数据目录并接入数据
- 选定独立的 `--data-dir`（如工作区下的 `wbot-data`）。
- 微信源：先通过 `list_wechat_chats()` 列出元数据并向用户确认目标会话（支持 `@chatroom` 群聊、`wxid_*` 私聊、`filehelper` 与本人备忘对话），再执行 `sync_target_chat(chat)` 增量入库；若名称未精确命中，读取返回的近似候选并向用户核实。
- 非微信源：调用 `core.import_data()` 导入标准 JSON/CSV/TXT。

### 第 3 步：生成多维榜单、开启实时监控与网页信息源
- **多源监控与重要信息告警（`monitor.py` / `sources.py` / `web_ingest.py`）**：
  - 可在 Web 看板 **「实时监控与告警」** 中同时添加多个微信会话与外部 **RSS / Atom / GitHub Releases / JSON / 网页** 信息源，并配置关键词/正则告警规则（命中后触发未读告警流、Windows 桌面弹窗、浏览器通知或可选 Webhook）。
  - 微信监控采用数据库文件指纹快检（未变化不触发解密），网页源仅执行只读 `GET` 拉取并拦截内网 SSRF 地址。
- **榜单与独立 HTML 看板（`visual_boards.py` / `wbot-lab boards`）**：
- **成员发言活跃榜**（发言量、占比、活跃天数、纯文字均长）
- **24 小时昼夜热力榜 & 星期分布图**（按配置的 IANA 时区）
- **每日趋势柱状图 & 峰值活跃日 TOP 10**
- **AI 模型 / 工具 / 领域关键词热度榜**（可通过 `<data-dir>/data/topics.json` 自定义词表）
- **高频分享域名 / 链接资源榜**（附消息 `#ID` 证据）
- **Bug / 报错 / TODO / 代码路径行动榜**

对外分享或交付时加 `--anonymize` 对成员名自动打码。

### 第 4 步：专题检索、Ask Hub 问答、跨源简报与上下文核查
- 用 `core.manage_action_items()` 管理持久化的 Bug/TODO/代码线索看板，或用 `core.extract_action_items()` 按时间范围实时扫描。
- 用 `core.search(..., mode='auto'|'fts', regex=...)` 做 CJK Bigram FTS5 或正则检索，并用 `core.get_chat_context(message_id)` 回查前后上下文避免断章取义。
- 用 `briefing.generate_briefing()` 与 `ai_summary.ask_hub()` 生成跨群聊/网页的每日简报与严格引用 `[#ID]` 的问答。
- 用 `report_export.export_all_reports(..., since_date=...)` 增量导出日/周/月/年 Markdown 报告。

### 第 5 步：可选配置 MCP 供 AI 客户端长期调用
生成指向同一 `--data-dir` 的 stdio MCP 配置（默认仅开放 26 个本地只读与分析工具；仅在用户明确需要时才加 `--enable-live-sync`）：
```json
{
  "mcpServers": {
    "wbot-lab": {
      "command": "node",
      "args": [
        "<path-to-wbot-lab>/bin/wbot.js",
        "mcp",
        "--python", "<path-to-python>",
        "--data-dir", "<path-to-data-dir>",
        "--timezone", "Asia/Shanghai"
      ]
    }
  }
}
```

---

## 4. 泛化到其他项目与数据源
- 详细字段映射与跨平台适配器写法见 `references/adapter-generalization.md`。
- 内置 `adapters.py` 已原生支持 **Telegram Desktop JSON**、**DiscordChatExporter JSON / 官方数据包 CSV**、**Slack 频道 JSON**、**GitHub Issues/PR JSON** 及 **Markdown/Obsidian 笔记**；也可通过 `media_pipeline.py`（及 MCP `list_media_jobs` / `submit_media_text`）将语音转写/图片 OCR 文本写回 `media_text` 并同步入 FTS5 与语义向量检索。
- `v1.1.0` 已具备 **Open-Core 连接器分层**（`plugins.py`）、**混合语义检索**（`semantic_search.py`：FTS5 + 零联网语义向量 RRF 融合）、**持久化任务队列与定时简报 Webhook 推送**（`task_queue.py`）、**脱敏诊断包**（`ops.py`）以及 **Windows 独立便携桌面包**（`scripts/build_windows.py` 产出免 Python/Node 的 `W-BOT-Hub.exe`）；MCP 服务现提供 **26 个基础工具**（含 `hybrid_search`、`build_semantic_index`、`list_connectors`、`export_action_item_github`、`export_diagnostics`）。
