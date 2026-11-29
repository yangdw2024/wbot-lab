"""Multi-platform chat & knowledge adapters (Telegram, Discord, GitHub, Markdown)."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from core import import_data


def _flatten_tg_text(raw) -> str:
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        parts = []
        for item in raw:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get('text') or ''))
        return ''.join(parts)
    return str(raw or '')


def convert_telegram_export(raw_json: str, *, group_name: str = '') -> list[dict]:
    data = json.loads(raw_json)
    chat_name = group_name or str(data.get('name') or 'Telegram Export').strip()
    chat_id = f"tg_{data.get('id', 'chat')}"
    out = []
    for msg in data.get('messages', []):
        if not isinstance(msg, dict) or msg.get('type') != 'message':
            continue
        text = _flatten_tg_text(msg.get('text')).strip()
        if not text:
            continue
        ts = str(msg.get('date') or '').strip()
        sender = str(msg.get('from') or msg.get('actor') or 'Unknown').strip()
        out.append({
            'time': ts,
            'sender': sender,
            'content': text,
            'group': chat_name,
            'chat_id': chat_id,
            'chat_type': 'group',
            'kind': 'text',
        })
    return out


def convert_discord_export(raw_json: str, *, group_name: str = '') -> list[dict]:
    data = json.loads(raw_json)
    channel = data.get('channel') if isinstance(data, dict) else {}
    chat_name = group_name or str((channel or {}).get('name') or 'Discord Channel').strip()
    chat_id = f"dc_{(channel or {}).get('id', 'channel')}"
    msgs = data.get('messages', []) if isinstance(data, dict) else data
    out = []
    for msg in msgs:
        if not isinstance(msg, dict):
            continue
        content = str(msg.get('content') or '').strip()
        if not content:
            continue
        author = msg.get('author') or {}
        sender = str(author.get('nickname') or author.get('name') or 'DiscordUser').strip()
        ts = str(msg.get('timestamp') or '').strip()
        out.append({
            'time': ts,
            'sender': sender,
            'content': content,
            'group': chat_name,
            'chat_id': chat_id,
            'chat_type': 'group',
            'kind': 'text',
        })
    return out


def convert_github_issues_json(raw_json: str, *, group_name: str = 'GitHub Issues') -> list[dict]:
    items = json.loads(raw_json)
    if isinstance(items, dict):
        items = items.get('items', [items])
    out = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = str(item.get('title') or '').strip()
        body = str(item.get('body') or '').strip()[:1500]
        url = str(item.get('html_url') or '').strip()
        user = (item.get('user') or {}).get('login') or 'github'
        ts = str(item.get('created_at') or item.get('updated_at') or '').strip()
        content = f"#{item.get('number', '')} {title}\n{body}\n{url}".strip()
        if content:
            out.append({
                'time': ts,
                'sender': str(user),
                'content': content,
                'group': group_name,
                'chat_id': f'gh:{group_name}',
                'chat_type': 'web_feed',
                'kind': 'github_issue',
            })
    return out


def convert_markdown_notes(raw_text: str, *, group_name: str = 'Markdown Notes') -> list[dict]:
    """Import bullet/heading notes from Markdown/Obsidian files."""
    out = []
    current_day = datetime.now().strftime('%Y-%m-%d')
    date_re = re.compile(r'^#+\s*(\d{4}-\d{2}-\d{2})')
    for idx, line in enumerate(raw_text.splitlines(), 1):
        dm = date_re.match(line.strip())
        if dm:
            current_day = dm.group(1)
            continue
        cleaned = line.strip()
        if not cleaned or cleaned.startswith('#'):
            continue
        if cleaned.startswith(('- ', '* ', '- [ ] ', '- [x] ')):
            cleaned = re.sub(r'^[-*]\s+(?:\[[ xX]\]\s+)?', '', cleaned)
        if len(cleaned) < 2:
            continue
        out.append({
            'time': f'{current_day} 00:00:{min(idx % 60, 59):02d}',
            'sender': '本地笔记',
            'content': cleaned,
            'group': group_name,
            'chat_id': f'md:{group_name}',
            'chat_type': 'self',
            'kind': 'note',
        })
    return out


def import_via_adapter(conn, fmt: str, raw_text: str, *, group_name: str = '') -> dict:
    fmt = str(fmt or '').strip().lower()
    if fmt == 'telegram':
        records = convert_telegram_export(raw_text, group_name=group_name)
    elif fmt == 'discord':
        records = convert_discord_export(raw_text, group_name=group_name)
    elif fmt == 'github':
        records = convert_github_issues_json(raw_text, group_name=group_name or 'GitHub Issues')
    elif fmt == 'markdown':
        records = convert_markdown_notes(raw_text, group_name=group_name or 'Markdown Notes')
    else:
        raise ValueError('适配器格式必须是 telegram、discord、github 或 markdown')
    if not records:
        raise ValueError('未从输入数据中解析出有效消息')
    return import_data(conn, f'adapter_{fmt}.json', json.dumps(records, ensure_ascii=False))
