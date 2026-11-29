# W-BOT Lab 完整工作流、一键使用与多平台泛化指南

本文档系统梳理了 **W-BOT Lab** 从微信本地数据只读采集、完整性校验、存储检索、多维榜单可视化到 MCP AI 协同的完整端到端工作流，并说明如何将其**零改造复用或泛化到任意其他数据源/项目**（如个人备忘、客服记录、QQ/Telegram/Discord/飞书导出等）。

---

## 1. 端到端架构总览

```text
[数据源层]
  ├─ Windows 微信 4.x 本地库 (contact.db + message_N.db + WAL/SHM)
  │    └─ wechat_snapshot.py (一致性快照) → wal_guard.py (WAL 提交边界)
  │    └─ wechat_reader_worker.py (离线审计钩子 + 内存提取密钥不落盘)
  │    └─ wechat_crypto_guard.py (SQLCipher4 页级 HMAC 校验与解密)
  ├─ 通用导入 (CSV / JSON / TXT，或自定义适配器 JSON)
  └─ 屏幕 OCR 预览 (wechat_capture.py，与主消息库严格隔离)
        ↓
[归一化与事务入库层 — wechat_ingest.py & core.py]
  ├─ 会话自动分类：group(@chatroom) / private / self / service / imported
  ├─ 动态 IANA 时区转换 (--timezone Asia/Shanghai 等)
  ├─ SHA-256 来源身份去重 + 冲突整批中止与 sync_conflicts 审计表
  └─ SQLite WAL 主库 + FTS5 全文索引触发器 (messages / undated_messages)
        ↓
[分析、榜单与可视化层]
  ├─ core.py: 多关键词/正则检索、前后上下文 (get_chat_context)、Bug/TODO/代码/链接提取
  ├─ reports.py & report_export.py: 日/周/月/年 Markdown 证据报告
  ├─ visual_boards.py: 成员榜/24h热力榜/AI工具榜/分享域名榜/峰值日榜 + 自包含 HTML 看板
  └─ ai_summary.py: 严格 opt-in 的证据受限 AI 语义总结（带防注入标签）
        ↓
[交互与集成层]
  ├─ bin/wbot.js: 统一 CLI (`web` / `mcp` / `boards` 三模式)
  ├─ local_app.py + index.html/app.js: 本机 127.0.0.1 Web 看板 (CSRF Token + Host/Origin 校验)
  └─ mcp_server.py: 标准 stdio MCP 服务 (12 个只读工具 + 2 个可选实时同步工具)
```

---

## 2. 四种典型一键使用工作流

### 场景 A：零门槛脱敏演示体验（无需微信）
适合第一次上手、验证环境或录制公开展示截图：
```powershell
python scripts\generate_mock_data.py --data-dir E:\wbot-demo-data
node bin\wbot.js --python python --data-dir E:\wbot-demo-data --timezone Asia/Shanghai --browser
```

### 场景 B：群聊 + 个人备忘窗口日常分析（连接本机微信）
确保电脑微信处于登录状态，显式指定要授权读取的群名与个人备忘/私聊备注（或加 `--allow-all-chats`）：
```powershell
node bin\wbot.js `
  --python E:\wbot-venv\Scripts\python.exe `
  --data-dir E:\wbot-data `
  --wechat-dir D:\WeChatData\xwechat_files `
  --chat "你的目标群聊名称" `
  --chat "你的个人备忘窗口" `
  --timezone Asia/Shanghai `
  --browser
```
进入网页后：
1. 在 **「同步与周期报告」** 点击 **「同步本机历史」**（如开启 `--allow-all-chats` 可点 **「发现本机微信会话」** 一键勾选）。
2. 在 **「榜单与可视化」** 查看 24 小时热力图、成员发言榜、AI 工具热度榜、分享域名榜，并可一键导出单文件 HTML。
3. 在 **「Bug 与备忘提取」** 直接浏览从个人备忘或群聊中提取的 Bug 报错、TODO、代码路径与链接，并点击 **「查看上下文」**。

### 场景 C：一键离线导出独立 HTML 榜单（适合汇总分享/打印 PDF）
```powershell
# 实名本地看板（仅限本人查看）
node bin\wbot.js boards --python E:\wbot-venv\Scripts\python.exe --data-dir E:\wbot-data --chat "你的目标群聊名称" --out E:\wbot-reports\board.html

# 脱敏对外分享版（成员名自动哈希打码）
node bin\wbot.js boards --python E:\wbot-venv\Scripts\python.exe --data-dir E:\wbot-data --chat "你的目标群聊名称" --anonymize --out E:\wbot-reports\board_masked.html
```

### 场景 D：接入 AI 客户端（Claude Desktop / Cursor / Codex / DSH）
在客户端 MCP 配置中填入：
```json
{
  "mcpServers": {
    "wbot-lab": {
      "command": "node",
      "args": [
        "E:\\wbot-tools\\wbot-lab\\bin\\wbot.js",
        "mcp",
        "--python", "E:\\wbot-venv\\Scripts\\python.exe",
        "--data-dir", "E:\\wbot-data",
        "--timezone", "Asia/Shanghai"
      ]
    }
  }
}
```
AI 助手即可直接调用 `list_chats`、`get_visual_boards`、`extract_action_items`、`search_messages`、`get_chat_context` 等工具。

---

### 场景 E：开启“类 Muse”实时监控、Ask Hub 问答、跨源简报与系统托盘
启动时加上 `--watch`（或使用 `wbot-hub tray` 常驻系统托盘）：
```powershell
node bin\wbot.js tray `
  --python E:\wbot-venv\Scripts\python.exe `
  --data-dir E:\wbot-data `
  --wechat-dir D:\WeChatData\xwechat_files `
  --allow-all-chats `
  --timezone Asia/Shanghai `
  --browser
```
在看板中可直接使用：
1. **「⚡ 实时监控与告警」**：添加多个微信会话与 RSS / GitHub Releases / 网页网址，命中规则自动冷却聚合去重，并支持 Windows 桌面弹窗/浏览器通知。
2. **「◈ Ask Hub 问答与简报」**：跨所有源提问（自动 FTS5 检索 + 上下文回查，带 `[#ID]` 引用）并一键生成每日/每周跨源情报简报。
3. **「✦ Bug 与待办看板」**：管理持久化 Bug/TODO 状态（待处理 → 已完成 / 忽略），支持手工新增。
4. **环境诊断**：运行 `node bin\wbot.js doctor --python ... --data-dir ... --wechat-dir ...` 一键排查 Python 依赖、数据库 FTS5 与微信账号识别状态。

---

## 3. 泛化到其他数据源 / 项目的方法

W-BOT Lab 的分析内核（`core.py`、`reports.py`、`visual_boards.py`、`mcp_server.py`、`local_app.py`）与微信采集层完全解耦。要泛化到 **QQ、Telegram、Discord、Slack、飞书、客服工单或 GitHub Discussions**：

1. **编写一个轻量导出适配器**，将目标平台的历史消息映射为标准 JSON 数组（或 CSV）：
   ```json
   [
     {
       "time": "2026-11-28T14:30:00+08:00",
       "sender": "成员昵称",
       "content": "消息正文",
       "group": "会话/频道名称",
       "chat_id": "channel_001",
       "chat_type": "group",
       "kind": "text"
     }
   ]
   ```
2. **入库即可复用全套能力**：调用 `core.import_data()` 或在 Web UI 的「导入与说明」上传该 JSON/CSV。
3. **按需自定义业务关键词榜**：在 `<data-dir>/data/topics.json` 写入你自己的领域词典（例如科研实验词表、客服投诉词表、项目模块词表），系统会自动覆盖并生成对应的话题榜单与日报。

---

## 4. 隐私与安全自检清单（开源/对外分享前必核）

1. **源码与数据物理隔离**：`--data-dir` 必须指向源码目录之外的独立目录；严禁将 `data/`、`backups/`、`reports/`、`runtime/` 提交进 Git。
2. **对外分享优先脱敏**：导出共享 HTML 榜单时务必加上 `--anonymize`；提交截图前先用 `scripts/generate_mock_data.py` 生成虚构样本数据。
3. **云端 AI 边界**：若 MCP 连接云端模型或开启 `ai_summary.py` 远端接口，仅在你确认允许发送检索文本时查询敏感会话。
4. **冲突保护**：源记录修改/撤回触发冲突时默认整批中止并记录至 `sync_conflicts`，不会静默覆盖历史数据。
