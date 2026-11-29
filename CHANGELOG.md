# Changelog

## 0.3.0

- Support private chats, `filehelper`, and self-chat memo windows in addition to `@chatroom` groups, plus read-only WeChat chat discovery (`list_chats`).
- Support multi-chat authorization (`--chat` repeatable, `--allow-all-chats`) and multi-chat scheduled auto-reports.
- Add configurable IANA timezones (`--timezone` / `WBOT_TIMEZONE`) and customizable topic rules (`topics.json`, including built-in Bug/Troubleshooting topic).
- Add zero-network Bug/TODO/code/link extractor (`extract_action_items`), message context viewer (`get_chat_context`), regex search, date-range pagination, SQLite FTS5 indexing, and optional opt-in AI semantic summary (`ai_summary.py`).
- Enforce atomic conflict abort + `sync_conflicts` audit logging in `wechat_ingest.py`.
- Upgrade MCP toolset (12 read-only tools + 2 opt-in live-sync tools), add `visual_boards.py` multi-dimensional leaderboards & standalone HTML dashboard export (`wbot-lab boards`), `docs/WORKFLOW_GUIDE.md`, and reusable `skill/wbot-chat-intel` package.

## 0.2.2

- Escape HTML metacharacters in exported Markdown report text and add a regression test.

## 0.2.1

- Declare the package's security-relevant local key-reading capability and add a dual-use disclosure.

## 0.2.0

- Initial npm release of the local WeChat group analytics prototype.
