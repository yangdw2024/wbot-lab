# W-BOT Lab

[简体中文](README.md) | [English](README_en.md)

**Local-first Windows WeChat & multi-source intelligence workbench — group chats, private/self-memo chats, Web/RSS/JSON feeds, real-time monitoring & alerts, visual boards, FTS5 + RAG Q&A (Ask Hub), cross-source briefings, and a persistent Bug/TODO kanban, all served on `127.0.0.1`.**

> **100% Local Processing · Privacy Boundary Statement**
> - **Zero network by default**: the local web dashboard, SQLite database, FTS5/regex search, Bug/TODO extraction, and day/week/month/year Markdown reports all run offline — no chat logs are uploaded.
> - **Data source boundary**: `v1.1.0` removes live WeChat process-memory key extraction and window handle inspection, focusing strictly on official exports (CSV/JSON/TXT/HTML, Telegram/Discord/Slack/GitHub/Markdown) and public Web/RSS connectors.
> - **Opt-in boundary**: MCP tools and optional AI summaries query only locally imported data by default; if connected to a cloud AI client or a remote LLM endpoint, search content follows your active query to the corresponding model service. See [DISCLOSURE](DISCLOSURE).


## One-Click Download & Install

| Method | Best For | Command / Link |
|---|---|---|
| **Windows Portable ZIP (Zero dependencies)** | Windows desktop users | Download `W-BOT-Hub-win64-portable.zip` from [GitHub Releases](https://github.com/yangdw2024/wbot-lab/releases/latest), unzip and launch |
| **DeepSeek Harness (DSH) Native Bundle** | DSH users | `dsh plugin add @yangdw2024/wbot-lab` (registers the `/wbot-chat-intel` skill bundle; local workbench and stdio MCP require Python 3.10+ manual setup) |
| **Cross-Agent Skill Installer (Claude / Codex / Cursor / Antigravity)** | Multi-agent users | `npx -y --package=@yangdw2024/wbot-lab wbot-setup` |
| **Windows No-Node Skill Installer** | No Node.js installed | `irm https://raw.githubusercontent.com/yangdw2024/wbot-lab/main/scripts/install.ps1 | iex` |
| **npx CLI / stdio MCP Server** | CLI / MCP clients | `npx -y @yangdw2024/wbot-lab --data-dir D:\wbot-data --browser` or `npx -y @yangdw2024/wbot-lab mcp --data-dir D:\wbot-data` |

---

## Key Features (v1.1.0 · W-BOT Hub Open-Core)

- **Open-Core Compliant Connectors (`plugins.py`)**:
  - Built-in compliant adapters for CSV/JSON/TXT/HTML exports, Telegram/Discord/Slack/GitHub/Markdown, ETag Web/RSS/Atom feeds, Feishu/DingTalk/WeCom/Discord/generic Webhooks, GitHub Issues export, 26-tool stdio MCP Server, and hybrid semantic search.
- **Hybrid Semantic Search (FTS5 + Zero-Network Vector / Embedding API) & Ask Hub (`semantic_search.py`)**:
  - Combines CJK bigram FTS5 (~51ms on 100k rows) with SQLite `message_embeddings` (zero-network bilingual semantic hashing + NumPy acceleration, plus optional Ollama/OpenAI `/embeddings` API) via Reciprocal Rank Fusion (RRF) for both Search and Ask Hub.
- **Persistent Background Task Queue, Live SSE & Workflow Automation (`task_queue.py` / `monitor.py`)**:
  - SQLite-backed `background_jobs` queue with `/api/events` SSE live stream, scheduled daily cross-source briefing auto-push to Feishu/DingTalk/WeCom/Discord/Webhooks (protected by fail-closed SSRF & redirect checks), and one-click Bug/TODO export to GitHub Issue Markdown templates.
- **One-Click Windows Desktop Packaging & Industrial Ops (`desktop_launcher.py` / `ops.py` / `scripts/build_windows.py`)**:
  - Standalone portable Windows `W-BOT-Hub.exe` builder + GitHub Actions release pipeline (zero Python/Node install required, with `SHA256SUMS.txt`), structured rotating JSONL logs, PII-redacted diagnostic `.zip` export (`wbot-hub diagnostics`), automated SQLite backup rotation, media transcription/OCR queue (`media_pipeline.py`), and static-shell PWA.
- **Enhanced MCP Server (26 Base Tools)**:
  - Includes `hybrid_search`, `build_semantic_index`, `list_connectors`, `export_action_item_github`, `export_diagnostics`, `list_media_jobs`, `submit_media_text`, `ask_hub`, `generate_briefing`, and more.

---

## Requirements

- **OS**: Cross-platform (Windows / macOS / Linux) for official exports, Web/RSS feeds, workbench, and stdio MCP server
- **Node.js**: 18+
- **Python**: 3.10+ (required to run the local workbench HTTP server and 26-tool stdio MCP server)

---

## 3-Minute Quick Start

### 1. Install (or run from source)

The core workbench, official export parsers (`CSV/JSON/TXT/HTML`, Telegram, Discord, Slack, GitHub, Markdown), HTML visual boards, FTS5 hybrid search, and 26-tool stdio MCP server require only **Node.js 18+** and **Python 3.10+ stdlib**:

```powershell
# Option A: Install globally via npm
npm install -g @yangdw2024/wbot-lab

# Option B: Or install to a custom prefix
npm install --prefix E:\wbot-tools @yangdw2024/wbot-lab

# Optional: install extra connector dependencies if building custom plugins
python -m venv E:\wbot-venv
E:\wbot-venv\Scripts\python.exe -m pip install -r requirements-wechat.txt
```

### 2. Try the dashboard with sanitized demo data first

```powershell
# Generate sanitized synthetic group chat + personal Bug memo demo data
python scripts\generate_mock_data.py --data-dir E:\wbot-demo-data

# Start the local dashboard
node bin\wbot.js --data-dir E:\wbot-demo-data --timezone Asia/Shanghai --browser
```

### 3. Import official exports or subscribe to public Web / RSS feeds

Import standard `CSV / JSON / TXT / HTML`, `Telegram Desktop JSON`, `Discord`, `Slack`, `GitHub Issues/PR`, and `Markdown/Obsidian` archives, or monitor public `RSS / Atom / GitHub Releases` feeds from `http://127.0.0.1:8765`:

```powershell
# Launch local workbench with an isolated data directory
node bin\wbot.js --data-dir E:\wbot-data --timezone Asia/Shanghai --browser

# Or export anonymized standalone HTML visual boards
node bin\wbot.js boards --data-dir E:\wbot-data --timezone Asia/Shanghai --anonymize
```

Open `http://127.0.0.1:8765` to import archives under "Import & Adapters" or subscribe to public feeds under "Live Monitor & Alerts".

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

---

## Licensing & Disclosure

- Project code: [MIT License](LICENSE).
- No process-memory key extraction or proprietary database decryption module is bundled in this release; optional packaging extras are listed in [`requirements-wechat.txt`](requirements-wechat.txt).
- Please read the capability and compliance disclosure before use: [DISCLOSURE](DISCLOSURE).
