# Changelog

## 1.2.0

- Added native **QQ** (`TXT`/`JSON`) and **Douyin** (`JSON`/`CSV`) adapters plus `auto` format detection in `adapters.py`, Web UI, and Open-Core connectors.
- Added 3 unified social MCP tools (`list_social_platforms`, `import_social_chat`, `get_social_platform_breakdown`) for cross-IM intelligence across WeChat, QQ, Douyin, Telegram, Discord, and Slack.

## 1.1.2

- **Privacy Boundary & Docs Alignment**: Removed silent host `xwechat_files` auto-detection and automatic `WBOT_ALLOW_ANY_CHAT=1` escalation in `local_app.apply_gui_settings_on_boot()`; aligned `README.md` opening description with the `v1.1.0+` privacy boundary statement.
- **Windows Port Exclusivity & API Robustness**: Added `LocalThreadingHTTPServer` setting `allow_reuse_address = False` and `socket.SO_EXCLUSIVEADDRUSE` on Windows to prevent silent port double-binding; added bounded `_safe_int()` validation on `/api/jobs` and `/api/ops/logs` so invalid `limit` returns `400 JSON` instead of dropping the connection.
- **Pre-Write SSRF Guard**: Enforced `web_ingest.check_safe_remote_url(url, allow_local=False)` at write time in `sources._validate_web_url()` and in `/api/monitor/test-webhook` so loopback/private/metadata URLs fail fast with HTTP `400`.
- **CLI & UI Polish**: Added `-v` / `--version` to both `bin/wbot.js` and `desktop_launcher.py`, suppressed misleading browser-launch logs when `--browser` is omitted, shortened the `#chatTypeFilter` default label to prevent clipping, and aligned default CLI timezone docs to `Asia/Shanghai`.

## 1.1.1

- **Skill, Documentation & Packaging Alignment**: Rewrote `skill/wbot-chat-intel/SKILL.md`, `one_click_wbot.ps1`, `dsh-plugin.mjs`, `DISCLOSURE`, `README.md`, and `README_en.md` around official export connectors (`CSV/JSON/TXT/HTML`, Telegram/Discord/Slack/GitHub/Markdown) and Web/RSS feeds, removing references to the unbundled WeChat memory reader; included `requirements-wechat.txt` in npm `files`.
- **Least-Privilege & SSRF Hardening**: Stopped `/api/wechat/quick-watch` from enabling `allow_any_chat` globally (`authorized_chats` list only), unwrapped IPv4-mapped IPv6 addresses before CGNAT/private IP filtering in `web_ingest._is_blocked_ip()`, and synced `APP_VERSION` (`1.1.1`) across `core.py`, `local_app.py`, `mcp_server.py`, and `desktop_launcher.py`.
- **Automated Release Pipeline**: Added `scripts/verify_release_sync.mjs` and automated npm publish + version sync verification in `.github/workflows/windows.yml` and `.github/workflows/release.yml`.

## 1.1.0

- **Security & Packaging Hardening**: Removed third-party WeChat database key extraction routines from the distributed source tree, added fail-closed SSRF protection (loopback/CGNAT/link-local, DNS `gaierror`, redirect validation), and added `dsh-plugin.mjs` Cordis 4.x native skill registration.

## 1.0.0

- **Open-Core Pluggable Architecture (`plugins.py`)**: Cleanly separate 7 official fully-compliant core connectors (standard files, multi-platform official export adapters, Web/RSS/Atom feeds, multi-platform Webhooks, GitHub Issues export, MCP server, hybrid semantic engine) from the opt-in local WeChat community connector (`wechat_local_community`), plus optional user plugins under `DATA_ROOT/plugins/*.py`.
- **Hybrid Semantic Search (`semantic_search.py`)**: Add SQLite `message_embeddings` vector storage, zero-network local 256-dim bilingual semantic hashing with NumPy matrix acceleration, optional OpenAI/Ollama `/embeddings` API support, and Reciprocal Rank Fusion (RRF) with CJK FTS5 powering both `/api/search/hybrid` and `Ask Hub`.
- **Unified Persistent Background Task Queue, Live SSE & Workflow Automation (`task_queue.py`, `monitor.py`)**: Add SQLite `background_jobs` table, `/api/events` Server-Sent Events live stream, scheduled daily briefing auto-push to Feishu/DingTalk/WeCom/Discord/generic Webhooks, and one-click Bug/TODO action-item export to GitHub Issue Markdown templates (or direct creation via `WBOT_GITHUB_TOKEN`).
- **Industrial Operations & Supportability (`ops.py`)**: Add structured JSONL rotating logs (`runtime/logs/wbot.jsonl`) with automatic secret scrubbing, PII-redacted diagnostic bundle export (`wbot-hub diagnostics` -> `.zip` scrubbing `wxid_*`, `@chatroom`, API keys, LAN IPs & OS usernames), automated SQLite backup rotation (`keep=7`), and online DB integrity + FTS5 recovery.
- **Commercial-Grade Dashboard UX & 25-Tool MCP Server (`index.html`, `app.js`, `mcp_server.py`)**: Add First-Run Onboarding Setup Wizard, Hybrid Semantic Search toggle, dedicated **Task Queue & Industrial Ops** view, GitHub Issue template modal on action items, and expand MCP to **25 base tools** (+2 opt-in live sync tools).
- **One-Click Windows Desktop Packaging & CI/CD Release (`desktop_launcher.py`, `scripts/build_windows.py`, `.github/workflows/release.yml`)**: Build standalone portable `W-BOT-Hub.exe` (~32 MB zip, zero Python/Node install required) supporting `--mode web|tray|mcp|doctor|diagnostics|worker` with SHA-256 release manifests.

## 0.5.0

- **FTS5 Self-Healing & Media Search**: Auto-backfill legacy NULL `fts_tokens` before trigger activation to prevent SQLite FTS5 update errors, index `media_text` alongside message content, and avoid full-corpus BM25 ranking overhead on large result sets.
- **Local Media Transcription/OCR Pipeline (`media_pipeline.py`)**: Queue untranscribed audio/image/video messages (`enqueue_media_jobs`), write back transcribed/OCR text to `messages.media_text` + FTS5 (`submit_media_text`), with optional local `faster-whisper`/`whisper`/`RapidOCR` execution and 2 new MCP tools (`list_media_jobs`, `submit_media_text`, bringing MCP to **20 base tools** + 2 opt-in live sync tools).
- **Full Multi-Platform Adapters (`adapters.py`)**: Complete Telegram Desktop JSON (forwards, replies, text_link hrefs, media attachments, `date_unixtime`), DiscordChatExporter JSON & Discord official Data Package CSV/JSON, Slack channel JSON, GitHub Issues/PRs + comments, and Markdown/Obsidian YAML frontmatter + heading context, plus a dedicated UI import panel.
- **Multi-Account WeChat & Multi-Platform Webhooks**: Add `list_wechat_accounts()`, `--account` CLI flag (`WBOT_WECHAT_ACCOUNT`), multi-account diagnostics in `doctor`, and automatic Webhook payload formatting for Feishu/Lark, DingTalk, WeCom, Discord, and generic JSON with one-click Webhook testing.
- **Dashboard UX & Lightweight PWA**: Add clickable `[#ID]` evidence citation buttons in Ask Hub & briefings, historical briefing switcher, conflict audit adjudication UI, responsive mobile layout, and static-shell-only PWA (`manifest.json` + `sw.js`, never caching `/api/*`).
- **Expanded Tests**: Add legacy v0.3.0 migration + FTS5 self-heal test, live local HTTPServer Webhook delivery test, media pipeline + multi-account + full adapter tests, and updated UI/CLI smoke checks.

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
