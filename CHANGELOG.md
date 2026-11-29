# Changelog

## 0.4.0

- Upgrade to **W-BOT Hub** architecture (`wbot-hub` CLI alias, `doctor` diagnostics, `tray` daemon mode).
- Implement `sort_seq` incremental watermark sync & single-snapshot multi-chat batch worker (`sync_batch`), SQL-pushed `stats()` / `build_boards()`, and `since_date` incremental report export.
- Add `wechat_msg_parser.py` for `<appmsg>` XML (links, quoted replies, files), location & system messages; enhance `web_ingest.py` with `ETag`/`Last-Modified` 304 caching and `auth_env` header injection; add `adapters.py` (Telegram, Discord, GitHub Issues, Markdown notes).
- Upgrade search to real CJK bigram FTS5 (`fts_tokens`), add persistent `action_items` kanban (`manage_action_items` / `update_action_item`), cross-source `briefing.py`, Ask Hub RAG Q&A (`ask_hub`), alert cooldown deduplication, and `sync_conflicts` resolution.
- Expand MCP server to 18 base tools (+2 opt-in live sync tools) and add 100k-row scale benchmark (`tests/bench_scale.py`).

## 0.3.0

- Support private chats, `filehelper`, and self-chat memo windows in addition to `@chatroom` groups, plus read-only WeChat chat discovery (`list_chats`).
- Support multi-chat authorization (`--chat` repeatable, `--allow-all-chats`) and multi-chat scheduled auto-reports.
- Add configurable IANA timezones (`--timezone` / `WBOT_TIMEZONE`) and customizable topic rules (`topics.json`, including built-in Bug/Troubleshooting topic).
- Add zero-network Bug/TODO/code/link extractor (`extract_action_items`), message context viewer (`get_chat_context`), regex search, date-range pagination, SQLite FTS5 indexing, and optional opt-in AI semantic summary (`ai_summary.py`).
- Enforce atomic conflict abort + `sync_conflicts` audit logging in `wechat_ingest.py`.
- Add near-real-time multi-source intelligence monitor (`monitor.py`), persistent source registry (`sources.py`), inbound Web/RSS/Atom/JSON/HTML feed ingestor (`web_ingest.py`), alert rules, Windows desktop toast / browser notification / opt-in webhook support, `--watch` CLI flag, and `list_alerts`/`list_sources` MCP tools (14 base tools).
- Upgrade MCP toolset, add `visual_boards.py` multi-dimensional leaderboards & standalone HTML dashboard export (`wbot-lab boards`), `docs/WORKFLOW_GUIDE.md`, and reusable `skill/wbot-chat-intel` package.

## 0.2.2

- Escape HTML metacharacters in exported Markdown report text and add a regression test.

## 0.2.1

- Declare the package's security-relevant local key-reading capability and add a dual-use disclosure.

## 0.2.0

- Initial npm release of the local WeChat group analytics prototype.
