# W-BOT Lab (`@yangdw2024/wbot-lab`)

Local-first chat intelligence workbench, visual HTML board generator, Bug/TODO kanban, 26-tool stdio MCP server, and native DeepSeek Harness skill bundle (`wbot-chat-intel`).

## What this bundle provides

- Registers the `wbot-chat-intel` skill directly into DSH (`ctx.skills`) along with its bundled `references/` and `scripts/` (installing via DSH registers the skill only; the workbench HTTP server and stdio MCP server require Python 3.10+ and manual setup).
- Includes the W-BOT Hub CLI (`wbot-hub` / `wbot-lab`):
  - Local `127.0.0.1` web dashboard, hybrid FTS5 + semantic search, Ask Hub Q&A, calendar reports, and HTML visual boards.
  - Cross-platform official export and feed connectors (CSV/JSON/TXT/HTML, Telegram/Discord/Slack/GitHub/Markdown, Web/RSS/Atom, and Webhooks with SSRF protection).
  - 26-tool stdio MCP server (`wbot-hub mcp --data-dir <path>`).
- No live WeChat process-memory key extraction or window handle inspection is bundled in this release.

## Usage

After installing in DSH, start a new session and invoke `/wbot-chat-intel`. To install the skill into Claude Code, Codex, Cursor, or Antigravity, run:

```bash
npx -y -p @yangdw2024/wbot-lab wbot-setup
```
