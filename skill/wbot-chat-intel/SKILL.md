---
name: wbot-chat-intel
description: 通用本地优先多源对话与资讯数据分析、多维榜单可视化、Bug/备忘提取与 MCP 接入工作流技能（基于 W-BOT Hub，零硬编码，支持 CSV/JSON/TXT/HTML、Telegram/Discord/Slack/GitHub/Markdown 官方导出与 Web/RSS/Atom 订阅）。覆盖：隔离数据目录初始化、多平台官方导出导入、活跃榜/24h热力榜/AI工具榜/分享域名榜/Bug线索榜生成与独立 HTML 看板导出、FTS5+语义混合检索与上下文回查、以及一键接入 stdio MCP 客户端。当用户提到“分析聊天导出”“整理群聊或社区排行榜/热力图/资源榜”“提取 Bug/TODO 备忘记录”“导出对话可视化看板”或“把讨论记录接成 MCP 给 AI 查询”时使用。
---

# W-BOT Chat Intelligence · 通用本地多源分析与榜单可视化工作流

本技能将 **W-BOT Hub (`@yangdw2024/wbot-lab`)** 的完整闭环能力封装为可移植、零硬编码的标准工作流，适用于任意平台的标准导出文件（`CSV / JSON / TXT / HTML`）、`Telegram / Discord / Slack / GitHub / Markdown` 官方导出的讨论/笔记记录，以及本地监控的 `Web / RSS / Atom` 订阅源。

> 本发行包不包含进程内存扫描、加密库解密或窗口句柄注入组件；所有分析均围绕用户显式导入或订阅的合规数据源在本地 `127.0.0.1` 沙盒完成。

---

## 1. 铁律与隐私红线（必须严格遵守）

1. **源码与数据物理隔离**：`--data-dir` 必须位于代码仓库之外的独立可写目录。严禁把真实分析数据库（`.sqlite3`）、导出报告、备份或 `runtime/` 临时目录放进任何 Git 仓库。
2. **绝不泄露真实隐私到公开位置**：
   - 对外展示、截图、发帖或提交仓库前，**必须使用脱敏示例数据**（`scripts/generate_mock_data.py`）或开启 `--anonymize` 对成员名哈希打码。
   - 严禁在文档、Skill、测试脚本或提交记录中硬编码真实账号 ID、群名、昵称、本机路径或 API 密钥。
3. **SSRF 与导入边界保护**：网页 / RSS 源仅执行只读 `GET` 拉取并拦截回环、内网与 IPv4 映射保留地址；导入冲突时默认整批中止并记入 `sync_conflicts`，不静默覆盖已有记录。
4. **诚实口径**：规则统计、关键词榜单与 Bug 提取不能替代完整语义阅读；未附加 OCR/转写文本的非文本消息不纳入正文分析；本地收录范围不代表源站全历史。

---

## 2. 一键脚本与快速启动

本技能自带零硬编码一键脚本 `scripts/one_click_wbot.ps1`，会自动探测本机 Python 3.10+ 与 Node.js 18+ 以及 `wbot-lab` 安装位置：

```powershell
# 1) 零依赖脱敏演示（生成合成群聊 + 个人 Bug 备忘并启动看板）
powershell -ExecutionPolicy Bypass -File scripts\one_click_wbot.ps1 -Mode demo -DataDir E:\wbot-demo -Browser

# 2) 导入官方导出文件（CSV / JSON / TXT / HTML / Telegram / Discord / Slack / GitHub / Markdown）
powershell -ExecutionPolicy Bypass -File scripts\one_click_wbot.ps1 -Mode import -DataDir E:\wbot-data -InputFile E:\exports\chat.json -Adapter telegram -Group "开源技术交流"

# 3) 生成离线多维榜单 HTML（可选 -Anonymize 打码）
powershell -ExecutionPolicy Bypass -File scripts\one_click_wbot.ps1 -Mode boards -DataDir E:\wbot-data -Chat "开源技术交流" -Timezone Asia/Shanghai -Anonymize

# 4) 启动本地 Web 看板（含 榜单与可视化 / Bug与备忘提取 / Ask Hub / 混合检索）
powershell -ExecutionPolicy Bypass -File scripts\one_click_wbot.ps1 -Mode web -DataDir E:\wbot-data -Timezone Asia/Shanghai -Browser

# 5) 环境自检（doctor）或脱敏诊断包导出（diagnostics）
powershell -ExecutionPolicy Bypass -File scripts\one_click_wbot.ps1 -Mode doctor -DataDir E:\wbot-data
```

---

## 3. 标准执行流程（Agent 协同 5 步走）

### 第 1 步：探测运行环境与数据源
只读检查：
- `wbot-lab` 源码目录（或已安装的 `@yangdw2024/wbot-lab`）；
- 可用的 Python 3.10+（纯标准库即可运行导出分析、Web 看板、FTS5 检索、HTML 榜单与 26 工具 stdio MCP）与 Node.js 18+；
- 数据源类型：
  - **标准导出与社区格式**：`CSV / JSON / TXT / HTML`、`Telegram Desktop JSON`、`DiscordChatExporter JSON / 官方数据包 CSV`、`Slack 频道 JSON`、`GitHub Issues/PR JSON`、`Markdown / Obsidian` 笔记；
  - **公开网页订阅**：`RSS / Atom / GitHub Releases / 公开网页`。

### 第 2 步：建立隔离数据目录并接入数据
- 选定独立的 `--data-dir`（如仓库外目录 `E:\wbot-data`）。
- 通用导出格式调用 `core.import_data()`；平台专有导出调用 `adapters.import_via_adapter()`（详见 `references/adapter-generalization.md`），或在 Web 看板的「导入与适配器」面板直接导入。

### 第 3 步：生成多维榜单、开启监控与 Web/RSS 订阅
- **多源监控与重要信息告警（`monitor.py` / `sources.py` / `web_ingest.py`）**：
  - 可在 Web 看板 **「实时监控与告警」** 中添加多个 **RSS / Atom / GitHub Releases / JSON / 网页** 信息源，并配置关键词/正则告警规则（命中后触发未读告警流、桌面提醒或 SSRF 保护的 Webhook）。
- **榜单与独立 HTML 看板（`visual_boards.py` / `wbot-hub boards`）**：
  - **成员发言活跃榜**（发言量、占比、活跃天数、纯文字均长）
  - **24 小时昼夜热力榜 & 星期分布图**（按配置的 IANA 时区）
  - **每日趋势柱状图 & 峰值活跃日 TOP 10**
  - **AI 模型 / 工具 / 领域关键词热度榜**（可通过 `<data-dir>/data/topics.json` 自定义词表）
  - **高频分享域名 / 链接资源榜**（附消息 `#ID` 证据）
  - **Bug / 报错 / TODO / 代码路径行动榜**

对外分享或交付时加 `--anonymize` 对成员名自动打码。

### 第 4 步：专题检索、Ask Hub 问答、跨源简报与上下文核查
- 用 `core.manage_action_items()` 管理持久化的 Bug/TODO/代码线索看板，或用 `core.extract_action_items()` 按时间范围实时扫描。
- 用 `core.search(..., mode='auto'|'fts', regex=...)` 或 `semantic_search.hybrid_search()` 做 CJK Bigram FTS5 / 语义向量混合检索，并用 `core.get_chat_context(message_id)` 回查前后上下文避免断章取义。
- 用 `briefing.generate_briefing()` 与 `ai_summary.ask_hub()` 生成跨讨论/网页的每日简报与严格引用 `[#ID]` 的问答。
- 用 `report_export.export_all_reports(..., since_date=...)` 增量导出日/周/月/年 Markdown 报告。

### 第 5 步：可选配置 MCP 供 AI 客户端长期调用
生成指向同一 `--data-dir` 的 stdio MCP 配置（26 个本地分析与运维工具）：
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
- 内置 `adapters.py` 原生支持 **Telegram Desktop JSON**、**DiscordChatExporter JSON / 官方数据包 CSV**、**Slack 频道 JSON**、**GitHub Issues/PR JSON** 及 **Markdown/Obsidian 笔记**；也可通过 `media_pipeline.py`（及 MCP `list_media_jobs` / `submit_media_text`）将语音转写/图片 OCR 文本写回 `media_text` 并同步入 FTS5 与语义向量检索。
- 当前版本（`v1.1.1`）具备 **Open-Core 连接器分层**（`plugins.py`）、**混合语义检索**（`semantic_search.py`：FTS5 + 零联网语义向量 RRF 融合）、**持久化任务队列与定时简报 Webhook 推送**（`task_queue.py`）、**脱敏诊断包**（`ops.py`）以及 **Windows 独立便携桌面包**（`scripts/build_windows.py` 产出免 Python/Node 的 `W-BOT-Hub.exe`）；MCP 服务默认提供 **26 个基础工具**（含 `hybrid_search`、`build_semantic_index`、`list_connectors`、`export_action_item_github`、`export_diagnostics`）。
