# W-BOT Lab

[简体中文](README.md) | [English](README_en.md)

**Local-first Windows WeChat & multi-source intelligence workbench — group chats, private/self-memo chats, Web/RSS/JSON feeds, real-time monitoring & alerts, visual boards, FTS5 + RAG Q&A (Ask Hub), cross-source briefings, and a persistent Bug/TODO kanban, all served on `127.0.0.1`.**

> **100% Local Processing · Privacy Boundary Statement**
> - **Zero network by default**: the local web dashboard, SQLite database, FTS5/regex search, Bug/TODO extraction, and day/week/month/year Markdown reports all run offline — no chat logs are uploaded.
> - **Non-invasive to WeChat**: only performs read-only snapshot copies and checksums of the local WeChat database and WAL, extracts read-only decryption keys from the already-logged-in WeChat process memory **without persisting the key to disk**, with no code injection, no automatic messaging, and no protocol-level packet capture.
> - **Opt-in boundary**: MCP tools and optional AI summaries query only locally imported data by default; if connected to a cloud AI client or a remote LLM endpoint, search content follows your active query to the corresponding model service. See [DISCLOSURE](DISCLOSURE).

---

## Interface Preview

> Note: placeholder paths for visual reference — run `scripts/generate_mock_data.py` to generate sanitized demo data, then screenshot to fill these.

| Local Analytics Dashboard | Calendar Period Report | MCP Client Integration |
|---|---|---|
| ![Dashboard](docs/assets/dashboard.png) | ![Calendar Report](docs/assets/calendar-report.png) | ![MCP Demo](docs/assets/mcp-demo.png) |

---

## Key Features (v0.5.0 · W-BOT Hub)

- **Groups + Private Chats + Self-Memos + Web/RSS + Multi-Platform Imports**:
  - Supports `@chatroom` group chats, private contacts, File Transfer Assistant, self-memo windows, multi-account selection (`--account`), and external **RSS / Atom / GitHub Releases / JSON / web pages**, with deep XML `<appmsg>` rich media card parsing (link titles, quoted replies, files, locations) and system message parsing (`wechat_msg_parser.py`).
  - Single-snapshot multi-chat batch processing with `sort_seq` high-watermark incremental sync, plus full multi-platform adapters (`adapters.py`: Telegram forwards/replies/attachments, DiscordChatExporter JSON & Discord official Data Package CSV/JSON, Slack JSON, GitHub Issues/PRs, Markdown/Obsidian notes — all importable directly from the dashboard).
- **Ask Hub Evidence Q&A, Cross-Source Briefings, Media Pipeline & Bug/TODO Kanban**:
  - CJK bigram FTS5 full-text search (~51ms on 100k rows with automatic legacy NULL self-healing and `media_text` indexing), **Ask Hub** Q&A with clickable `[#ID]` context links and prompt-injection protection, and **daily/weekly cross-source briefings** (`briefing.py`) with briefing history.
  - Local-first **media transcription/OCR job queue** (`media_pipeline.py`) that writes back `media_text` straight into FTS5, plus a persistent **Bug & TODO action kanban** (`action_items`).
- **Real-Time Monitoring, Multi-Platform Webhooks & Alert Deduplication (`monitor.py` / `sources.py` / `web_ingest.py`)**:
  - WeChat patrol uses DB file-fingerprint quick-checks; web sources support `ETag`/`Last-Modified` conditional requests and SSRF protection; alerts support **cooldown aggregation dedup**, Windows toast/browser notifications, and auto-formatted **Feishu / DingTalk / WeCom / Discord / generic Webhooks** with one-click connectivity testing.
- **Enhanced MCP Server, Windows Tray/Diagnostics & Lightweight PWA (`tray_app.py` / `sw.js`)**:
  - Provides **20 base tools** (`ask_hub`, `generate_briefing`, `list_action_items`, `update_action_item`, `list_media_jobs`, `submit_media_text`, `list_alerts`, `list_sources`, etc.) + 2 opt-in live sync tools; CLI supports `wbot-hub` alias, `--account`, `doctor`, `tray`, and `boards`; includes a static-shell-only PWA (`manifest.json` + `sw.js`, never caching `/api/*`).
- **Data Integrity & Security Guardrails**:
  - SQLCipher page-level HMAC validation + SQLite WAL committed-frame verification; source conflicts trigger atomic batch abort into `sync_conflicts`, with built-in dashboard adjudication (`keep_old` / `accept_new` / `ignore`).

---

## Requirements

- **OS**: Windows (for local WeChat 4.x reading; offline CSV/JSON/TXT import and synthetic tests run cross-platform)
- **Node.js**: 18+
- **Python**: 3.10+ (install `requirements-wechat.txt` dependencies: `cryptography`, `zstandard`, `tzdata` for direct WeChat reading)
- **WeChat Desktop**: Windows WeChat 4.x (tested on `4.2.0.13`; other versions not fully verified)

---

## 3-Minute Quick Start

### 1. Install (or run from source)

```powershell
# Option A: Install via npm
npm install --prefix E:\wbot-tools --cache E:\wbot-npm-cache @yangdw2024/wbot-lab

# Prepare a dedicated Python venv and install WeChat reading dependencies
E:\Python\python.exe -m venv E:\wbot-venv
E:\wbot-venv\Scripts\python.exe -m pip install -r E:\wbot-tools\node_modules\@yangdw2024\wbot-lab\requirements-wechat.txt
```

### 2. Try the dashboard with sanitized demo data first (no real WeChat needed)

```powershell
# Generate sanitized synthetic group chat + personal Bug memo demo data
E:\wbot-venv\Scripts\python.exe scripts\generate_mock_data.py --data-dir E:\wbot-demo-data

# Start the local dashboard
node bin\wbot.js --python E:\wbot-venv\Scripts\python.exe --data-dir E:\wbot-demo-data --timezone Asia/Shanghai --browser
```

### 3. Connect to locally logged-in WeChat (groups, private chats & self-memos)

Make sure desktop WeChat is logged in, then explicitly authorize the chats to read (pass multiple `--chat` flags, or use `--allow-all-chats` to discover and sync any local chat from the dashboard):

```powershell
node bin\wbot.js `
  --python E:\wbot-venv\Scripts\python.exe `
  --data-dir E:\wbot-data `
  --wechat-dir D:\WeChatData\xwechat_files `
  --chat "Your Group Name" `
  --chat "Your Self-Memo Window" `
  --timezone Asia/Shanghai `
  --browser
```

Open `http://127.0.0.1:8765`, go to "Sync & Period Reports" and click **Sync Local History**, or with `--allow-all-chats` click **Discover Local WeChat Chats** to pick target conversations.

---

## MCP Client Integration

Add the following config to Claude Desktop / Cursor / Codex / DSH MCP settings (replace paths with your actual local paths):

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

> To allow an AI client to trigger local WeChat chat discovery and sync, also add `"--wechat-dir"`, `"D:\\WeChatData\\xwechat_files"`, `"--allow-all-chats"`, `"--enable-live-sync"` to `args` (please assess your model privacy boundary first).

---

## Licensing & Acknowledgments

- Project code: [MIT License](LICENSE).
- Bundled upstream database reader (`vendor/wechat_db_source/db.py`): [Apache-2.0](vendor/wechat_db_source/LICENSE); provenance: [SOURCE.md](vendor/wechat_db_source/SOURCE.md).
- Please read the security and compliance statement before use: [DISCLOSURE](DISCLOSURE).
