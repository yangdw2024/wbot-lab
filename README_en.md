# W-BOT Lab

[简体中文](README.md) | [English](README_en.md)

**Local-first Windows WeChat group, private chat & self-memo analytics dashboard, calendar reports, and stdio MCP server.**

> **Early prototype & privacy boundary.** Keyword counts and deterministic Bug/TODO extraction do not replace semantic reading; media payloads (images, audio, video) are not transcribed; local snapshots only reflect records stored on this computer. See [DISCLOSURE](DISCLOSURE).

## Highlights (v0.3.0)

- **Groups, Private Chats & Self-Memos**: Read `@chatroom` groups, `wxid_*` direct chats, `filehelper`, and self-chat memo windows by name, remark, nickname, or ID.
- **Zero-Network Bug & Action Item Extractor**: Automatically surfaces bug reports, stack traces, TODOs, file paths/commands, and URLs with surrounding message context.
- **Flexible Search & Configurable Timezones**: Regex & multi-term search, date-range pagination, configurable IANA timezones (`--timezone`), and evidence-linked daily/weekly/monthly/yearly Markdown exports.
- **11 Read-Only MCP Tools (+2 Opt-In Live Sync Tools)**: Compatible with Claude Desktop, Cursor, Codex CLI, and DSH.

## Quick Start

1. Install Python dependencies (`cryptography`, `zstandard`, `tzdata`) into a dedicated venv.
2. Generate synthetic mock data to preview without real chats:
   ```powershell
   python scripts\generate_mock_data.py --data-dir E:\wbot-demo-data
   node bin\wbot.js --python python --data-dir E:\wbot-demo-data --browser
   ```
3. Sync authorized local WeChat chats (with WeChat 4.x logged in):
   ```powershell
   node bin\wbot.js --python E:\wbot-venv\Scripts\python.exe --data-dir E:\wbot-data --wechat-dir D:\WeChatData\xwechat_files --chat "Group Name" --chat "My Memo Chat" --browser
   ```

## Licensing

- Project code: [MIT License](LICENSE).
- Bundled upstream database reader (`vendor/wechat_db_source/db.py`): [Apache-2.0](vendor/wechat_db_source/LICENSE).
