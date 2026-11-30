# W-BOT Lab

[简体中文](README.md) | [English](README_en.md)

**Local-first Windows WeChat & multi-source intelligence workbench — group chats, private/self-memo chats, Web/RSS/JSON feeds, real-time monitoring & alerts, visual boards, FTS5 + RAG Q&A (Ask Hub), cross-source briefings, and a persistent Bug/TODO kanban, all served on `127.0.0.1`.**

> **100% Local Processing · Privacy Boundary Statement**
> - **Zero network by default**: the local web dashboard, SQLite database, FTS5/regex search, Bug/TODO extraction, and day/week/month/year Markdown reports all run offline — no chat logs are uploaded.
> - **Non-invasive to WeChat**: only performs read-only snapshot copies and checksums of the local WeChat database and WAL, extracts read-only decryption keys from the already-logged-in WeChat process memory **without persisting the key to disk**, with no code injection, no automatic messaging, and no protocol-level packet capture.
> - **Opt-in boundary**: MCP tools and optional AI summaries query only locally imported data by default; if connected to a cloud AI client or a remote LLM endpoint, search content follows your active query to the corresponding model service. See [DISCLOSURE](DISCLOSURE).


## One-Click Download & Install

| Method | Best For | Command / Link |
|---|---|---|
| **Windows Portable ZIP (Zero dependencies)** | Windows desktop users | Download `W-BOT-Hub-win64-portable.zip` from [GitHub Releases](https://github.com/yangdw2024/wbot-lab/releases/latest), unzip and launch |
| **DeepSeek Harness (DSH) Native Bundle** | DSH users | `dsh plugin add @yangdw2024/wbot-lab` (or search `wbot-lab` in DSH plugin markets to mount `/wbot-chat-intel`) |
| **Cross-Agent Skill Installer (Claude / Codex / Cursor / Antigravity)** | Multi-agent users | `npx -y --package=@yangdw2024/wbot-lab wbot-setup` |
| **Windows No-Node Skill Installer** | No Node.js installed | `irm https://raw.githubusercontent.com/yangdw2024/wbot-lab/main/scripts/install.ps1 | iex` |
| **npx CLI / stdio MCP Server** | CLI / MCP clients | `npx -y @yangdw2024/wbot-lab --data-dir D:\wbot-data --browser` or `npx -y @yangdw2024/wbot-lab mcp --data-dir D:\wbot-data` |

---

## Interface Preview

> Note: placeholder paths for visual reference — run `scripts/generate_mock_data.py` to generate sanitized demo data, then screenshot to fill these.

| Local Analytics Dashboard | Calendar Period Report | MCP Client Integration |
|---|---|---|
| ![Dashboard](docs/assets/dashboard.png) | ![Calendar Report](docs/assets/calendar-report.png) | ![MCP Demo](docs/assets/mcp-demo.png) |

---

## Key Features (v1.0.0 · W-BOT Hub Open-Core)

- **Open-Core Pluggable Compliance Architecture (`plugins.py`)**:
  - Ships 7 fully compliant official core connectors (CSV/JSON/TXT, Telegram/Discord/Slack/GitHub/Markdown official export adapters, ETag Web/RSS/Atom feeds, Feishu/DingTalk/WeCom/Discord/generic Webhooks, GitHub Issues export, 25-tool MCP Server, hybrid semantic engine), cleanly decoupled from the opt-in local WeChat 4.x community connector (`--wechat-dir`).
- **Hybrid Semantic Search (FTS5 + Zero-Network Vector / Embedding API) & Ask Hub (`semantic_search.py`)**:
  - Combines CJK bigram FTS5 (~51ms on 100k rows) with SQLite `message_embeddings` (zero-network bilingual semantic hashing + NumPy acceleration, plus optional Ollama/OpenAI `/embeddings` API) via Reciprocal Rank Fusion (RRF) for both Search and Ask Hub.
- **Persistent Background Task Queue, Live SSE & Workflow Automation (`task_queue.py` / `monitor.py`)**:
  - SQLite-backed `background_jobs` queue with `/api/events` SSE live stream, scheduled daily cross-source briefing auto-push to Feishu/DingTalk/WeCom/Discord/Webhooks, and one-click Bug/TODO export to GitHub Issue Markdown templates (or direct push with `WBOT_GITHUB_TOKEN`).
- **One-Click Windows Desktop Packaging & Industrial Ops (`desktop_launcher.py` / `ops.py` / `scripts/build_windows.py`)**:
  - Standalone portable Windows `W-BOT-Hub.exe` builder + GitHub Actions release pipeline (zero Python/Node install required, with `SHA256SUMS.txt`), first-run onboarding wizard, structured rotating JSONL logs, PII-redacted diagnostic `.zip` export (`wbot-hub diagnostics`), automated SQLite backup rotation, media transcription/OCR queue (`media_pipeline.py`), and static-shell-only PWA.
- **Enhanced MCP Server (25 Base Tools + 2 Opt-In Live Sync Tools)**:
  - Includes `hybrid_search`, `build_semantic_index`, `list_connectors`, `export_action_item_github`, `export_diagnostics`, `list_media_jobs`, `submit_media_text`, `ask_hub`, `generate_briefing`, and more.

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
