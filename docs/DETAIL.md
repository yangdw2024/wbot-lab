# W-BOT Lab (`@yangdw2024/wbot-lab`)

Local-first chat intelligence workbench, visual HTML board generator, Bug/TODO kanban, 25-tool stdio MCP server, and native DeepSeek Harness skill bundle (`wbot-chat-intel`).

## What this bundle provides

- Registers the `wbot-chat-intel` skill directly into DSH (`ctx.skills`) along with its bundled `references/` and `scripts/`.
- Includes the complete W-BOT Hub CLI (`wbot-hub` / `wbot-lab`):
  - Local `127.0.0.1` web dashboard, hybrid FTS5 + semantic search, Ask Hub Q&A, calendar reports, and HTML visual boards.
  - 7 cross-platform official export/feed connectors (CSV/JSON/TXT, Telegram/Discord/Slack/GitHub/Markdown, Web/RSS/Atom, Webhooks) plus opt-in read-only Windows WeChat 4.x snapshot import (`--wechat-dir`).
  - 25-tool stdio MCP server (`wbot-hub mcp --data-dir <path>`).
- Portable Windows `.zip` executable release available on GitHub Releases (no Python or Node.js required).

## Usage

After installing in DSH, start a new session and invoke `/wbot-chat-intel`. To install the skill into Claude Code, Codex, Cursor, or Antigravity, run:

```bash
npx -y --package=@yangdw2024/wbot-lab wbot-setup
```
