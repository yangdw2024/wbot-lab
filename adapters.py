"""Multi-platform chat & knowledge adapters (Telegram, Discord, GitHub, Slack, Markdown)."""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from core import get_report_timezone, import_data


def _flatten_tg_text(raw) -> str:
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        parts = []
        for item in raw:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                txt = str(item.get('text') or '')
                href = str(item.get('href') or '').strip()
                if href and href not in txt:
                    parts.append(f'{txt} ({href})' if txt else href)
                else:
                    parts.append(txt)
        return ''.join(parts)
    return str(raw or '')


def _epoch_to_local(ts_val) -> str:
    try:
        sec = float(str(ts_val).strip())
    except (TypeError, ValueError):
        return ''
    if sec <= 0:
        return ''
    tz = ZoneInfo(get_report_timezone())
    return datetime.fromtimestamp(sec, tz=timezone.utc).astimezone(tz).strftime('%Y-%m-%d %H:%M:%S')


def convert_telegram_export(raw_json: str, *, group_name: str = '') -> list[dict]:
    """Convert Telegram Desktop JSON export (result.json) preserving replies, forwards & media."""
    data = json.loads(raw_json)
    chat_name = group_name or str(data.get('name') or 'Telegram Export').strip()
    chat_id = f"tg_{data.get('id', 'chat')}"
    chat_type_raw = str(data.get('type') or '').lower()
    chat_type = 'private' if 'personal' in chat_type_raw else ('self' if 'saved' in chat_type_raw else 'group')

    raw_msgs = data.get('messages', []) if isinstance(data, dict) else []
    snippet_by_id: dict[str, str] = {}
    for msg in raw_msgs:
        if isinstance(msg, dict) and msg.get('id') is not None:
            t = _flatten_tg_text(msg.get('text')).strip().replace('\n', ' ')
            if t:
                snippet_by_id[str(msg['id'])] = t[:80]

    out = []
    for msg in raw_msgs:
        if not isinstance(msg, dict) or msg.get('type') != 'message':
            continue
        text = _flatten_tg_text(msg.get('text')).strip()
        tags: list[str] = []
        fwd = str(msg.get('forwarded_from') or '').strip()
        if fwd:
            tags.append(f'[转发自 {fwd}]')
        reply_id = msg.get('reply_to_message_id')
        if reply_id is not None:
            ref = snippet_by_id.get(str(reply_id), '')
            tags.append(f'[回复 #{reply_id}: {ref}]' if ref else f'[回复 #{reply_id}]')

        kind = 'text'
        if msg.get('photo'):
            tags.append(f"[图片 {msg.get('photo')}]")
            if not text:
                kind = '图片'
        elif msg.get('file'):
            mtype = str(msg.get('media_type') or 'file')
            fname = str(msg.get('file_name') or msg.get('file') or '')
            if 'voice' in mtype or 'audio' in mtype:
                tags.append(f'[语音 {fname}]')
                if not text:
                    kind = '语音'
            elif 'video' in mtype:
                tags.append(f'[视频 {fname}]')
                if not text:
                    kind = '视频'
            else:
                tags.append(f'[文件 {fname}]')
                if not text:
                    kind = '文件/链接/卡片'

        combined = ' '.join(p for p in [' '.join(tags), text] if p).strip()
        if not combined:
            continue
        ts = str(msg.get('date') or '').strip()
        if not ts and msg.get('date_unixtime'):
            ts = _epoch_to_local(msg.get('date_unixtime'))
        sender = str(msg.get('from') or msg.get('actor') or 'Unknown').strip()
        out.append({
            'time': ts,
            'sender': sender,
            'content': combined,
            'group': chat_name,
            'chat_id': chat_id,
            'chat_type': chat_type,
            'kind': kind,
        })
    return out


def convert_discord_export(raw_text: str, *, group_name: str = '') -> list[dict]:
    """Convert DiscordChatExporter JSON or Discord official Data Package (JSON/CSV)."""
    stripped = raw_text.lstrip('\ufeff').strip()
    # Official Discord Data Package CSV format: ID,Timestamp,Contents,Attachments
    if stripped and not stripped.startswith(('{', '[')):
        reader = csv.DictReader(io.StringIO(stripped))
        headers = set(reader.fieldnames or [])
        if {'Timestamp', 'Contents'}.issubset(headers):
            chat_name = group_name or 'Discord Data Package'
            out = []
            for row in reader:
                content = str(row.get('Contents') or '').strip()
                att = str(row.get('Attachments') or '').strip()
                if att:
                    content = (content + f'\n[附件] {att}').strip()
                if not content:
                    continue
                out.append({
                    'time': str(row.get('Timestamp') or '').strip(),
                    'sender': 'DiscordSelf',
                    'content': content,
                    'group': chat_name,
                    'chat_id': f'dc_pkg:{chat_name}',
                    'chat_type': 'private',
                    'kind': 'text',
                })
            return out

    data = json.loads(stripped)
    channel = data.get('channel') if isinstance(data, dict) else {}
    chat_name = group_name or str((channel or {}).get('name') or 'Discord Channel').strip()
    chat_id = f"dc_{(channel or {}).get('id', 'channel')}"
    msgs = data.get('messages', []) if isinstance(data, dict) else data
    out = []
    for msg in msgs:
        if not isinstance(msg, dict):
            continue
        # Handle both DiscordChatExporter (content/timestamp/author) & official package JSON (Contents/Timestamp)
        content = str(msg.get('content') if 'content' in msg else (msg.get('Contents') or '')).strip()
        extras: list[str] = []
        ref = msg.get('reference') or {}
        if isinstance(ref, dict) and ref.get('messageId'):
            extras.append(f"[回复 #{ref['messageId']}]")
        for att in (msg.get('attachments') or []):
            if isinstance(att, dict):
                extras.append(f"[附件 {att.get('fileName') or att.get('filename') or ''} {att.get('url') or ''}]".strip())
            elif isinstance(att, str) and att.strip():
                extras.append(f'[附件 {att.strip()}]')
        if isinstance(msg.get('Attachments'), str) and msg['Attachments'].strip():
            extras.append(f"[附件 {msg['Attachments'].strip()}]")
        for emb in (msg.get('embeds') or []):
            if isinstance(emb, dict):
                etitle = str(emb.get('title') or '').strip()
                eurl = str(emb.get('url') or '').strip()
                edesc = str(emb.get('description') or '').strip()[:240]
                part = ' '.join(x for x in (etitle, edesc, eurl) if x)
                if part:
                    extras.append(f'[卡片] {part}')

        combined = '\n'.join(p for p in [content, ' '.join(extras)] if p).strip()
        if not combined:
            continue
        author = msg.get('author') or {}
        sender = str(
            (author.get('nickname') or author.get('name') or author.get('username'))
            if isinstance(author, dict) else (msg.get('author') or 'DiscordUser')
        ).strip() or 'DiscordUser'
        ts = str(msg.get('timestamp') or msg.get('Timestamp') or '').strip()
        out.append({
            'time': ts,
            'sender': sender,
            'content': combined,
            'group': chat_name,
            'chat_id': chat_id,
            'chat_type': 'group',
            'kind': 'text',
        })
    return out


def convert_slack_export(raw_json: str, *, group_name: str = 'Slack Channel') -> list[dict]:
    """Convert Slack workspace channel daily JSON export."""
    items = json.loads(raw_json)
    if isinstance(items, dict):
        items = items.get('messages', [])
    chat_name = group_name or 'Slack Channel'
    out = []
    for msg in items:
        if not isinstance(msg, dict) or msg.get('type') not in (None, 'message'):
            continue
        text = str(msg.get('text') or '').strip()
        files = msg.get('files') or []
        fdesc = ' '.join(f"[文件 {f.get('name') or f.get('title') or ''}]" for f in files if isinstance(f, dict))
        combined = ' '.join(p for p in (text, fdesc) if p).strip()
        if not combined:
            continue
        profile = msg.get('user_profile') or {}
        sender = str(
            profile.get('display_name') or profile.get('real_name')
            or msg.get('username') or msg.get('user') or 'SlackUser'
        ).strip()
        ts = _epoch_to_local(msg.get('ts'))
        out.append({
            'time': ts,
            'sender': sender,
            'content': combined,
            'group': chat_name,
            'chat_id': f'slack:{chat_name}',
            'chat_type': 'group',
            'kind': 'text',
        })
    return out


def convert_github_issues_json(raw_json: str, *, group_name: str = 'GitHub Issues') -> list[dict]:
    """Convert GitHub Issues / PRs JSON array or search API response."""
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
        state = str(item.get('state') or '').strip()
        is_pr = bool(item.get('pull_request'))
        labels = [
            str(lb.get('name') if isinstance(lb, dict) else lb)
            for lb in (item.get('labels') or [])
            if (lb.get('name') if isinstance(lb, dict) else lb)
        ]
        tag_str = ' '.join(f'[{x}]' for x in (['PR' if is_pr else 'Issue'] + ([state] if state else []) + labels[:5]))
        content = f"{tag_str} #{item.get('number', '')} {title}\n{body}\n{url}".strip()
        if content:
            out.append({
                'time': ts,
                'sender': str(user),
                'content': content,
                'group': group_name,
                'chat_id': f'gh:{group_name}',
                'chat_type': 'web_feed',
                'kind': 'github_pr' if is_pr else 'github_issue',
            })
        for comment in (item.get('comments_list') or []):
            if not isinstance(comment, dict):
                continue
            cbody = str(comment.get('body') or '').strip()[:1000]
            if not cbody:
                continue
            cuser = (comment.get('user') or {}).get('login') or 'github'
            cts = str(comment.get('created_at') or ts).strip()
            out.append({
                'time': cts,
                'sender': str(cuser),
                'content': f"[评论 #{item.get('number', '')}] {cbody}",
                'group': group_name,
                'chat_id': f'gh:{group_name}',
                'chat_type': 'web_feed',
                'kind': 'github_comment',
            })
    return out


def convert_markdown_notes(raw_text: str, *, group_name: str = 'Markdown Notes') -> list[dict]:
    """Import bullet/heading notes from Markdown/Obsidian files (frontmatter & headings aware)."""
    out = []
    lines = raw_text.splitlines()
    current_day = datetime.now().strftime('%Y-%m-%d')
    current_heading = ''
    idx_start = 0

    # Parse optional YAML frontmatter for date/title
    if lines and lines[0].strip() == '---':
        for i in range(1, min(len(lines), 40)):
            if lines[i].strip() == '---':
                for fm in lines[1:i]:
                    m_date = re.match(r'^date\s*:\s*["\']?(\d{4}-\d{2}-\d{2})', fm.strip(), re.IGNORECASE)
                    if m_date:
                        current_day = m_date.group(1)
                    m_title = re.match(r'^title\s*:\s*["\']?(.+?)["\']?$', fm.strip(), re.IGNORECASE)
                    if m_title and group_name == 'Markdown Notes':
                        group_name = m_title.group(1).strip()
                idx_start = i + 1
                break

    date_re = re.compile(r'^#+\s*(\d{4}-\d{2}-\d{2})(.*)$')
    heading_re = re.compile(r'^(#+)\s+(.+)$')
    in_fence = False
    for idx, line in enumerate(lines[idx_start:], 1):
        stripped = line.strip()
        if stripped.startswith('```'):
            in_fence = not in_fence
            continue
        if not in_fence:
            dm = date_re.match(stripped)
            if dm:
                current_day = dm.group(1)
                rest = dm.group(2).strip(' -—:|')
                current_heading = rest
                continue
            hm = heading_re.match(stripped)
            if hm:
                current_heading = hm.group(2).strip()
                continue
        if not stripped:
            continue
        cleaned = stripped
        if not in_fence and cleaned.startswith(('- ', '* ', '- [ ] ', '- [x] ', '- [X] ')):
            cleaned = re.sub(r'^[-*]\s+(?:\[[ xX]\]\s+)?', '', cleaned)
        if len(cleaned) < 2:
            continue
        if current_heading and not cleaned.startswith(f'[{current_heading}]'):
            content = f'[{current_heading}] {cleaned}'
        else:
            content = cleaned
        sec = (idx - 1) % 60
        minute = ((idx - 1) // 60) % 60
        hour = ((idx - 1) // 3600) % 24
        out.append({
            'time': f'{current_day} {hour:02d}:{minute:02d}:{sec:02d}',
            'sender': '本地笔记',
            'content': content,
            'group': group_name,
            'chat_id': f'md:{group_name}',
            'chat_type': 'self',
            'kind': 'note',
        })
    return out


SUPPORTED_SOCIAL_PLATFORMS = [
    {'id': 'wechat', 'name': '微信 (WeChat)', 'formats': ['csv', 'json', 'txt', 'local_ro_sync'], 'prefix': 'wx:'},
    {'id': 'qq', 'name': 'QQ 消息导出', 'formats': ['txt', 'json'], 'prefix': 'qq:'},
    {'id': 'douyin', 'name': '抖音评论 / 私信', 'formats': ['json', 'csv'], 'prefix': 'dy:'},
    {'id': 'telegram', 'name': 'Telegram Desktop', 'formats': ['json'], 'prefix': 'tg_'},
    {'id': 'discord', 'name': 'Discord', 'formats': ['json', 'csv'], 'prefix': 'dc_'},
    {'id': 'slack', 'name': 'Slack', 'formats': ['json'], 'prefix': 'slack_'},
    {'id': 'github', 'name': 'GitHub Issues / PR', 'formats': ['json'], 'prefix': 'gh_'},
    {'id': 'markdown', 'name': 'Markdown / Obsidian', 'formats': ['md', 'txt'], 'prefix': 'md:'},
]

_QQ_HEADER_RE = re.compile(r'^(\d{4}-\d{2}-\d{2}\s+\d{1,2}:\d{2}:\d{2})\s+(.+?)(?:[\(<]([^\)>]+)[\)>])?\s*$')

def convert_qq_export(raw_text: str, *, group_name: str = 'QQ 会话') -> list[dict]:
    text_s = raw_text.lstrip()
    gname = group_name or 'QQ 会话'
    cid = f'qq:{gname}'
    if text_s.startswith('{') or text_s.startswith('['):
        data = json.loads(text_s)
        items = data.get('messages', data) if isinstance(data, dict) else data
        if isinstance(data, dict) and data.get('title') and not group_name:
            gname = str(data['title']).strip()
            cid = f'qq:{gname}'
        out = []
        for m in (items if isinstance(items, list) else []):
            if not isinstance(m, dict):
                continue
            body = str(m.get('content') or m.get('text') or m.get('msg') or '').strip()
            if not body:
                continue
            ts = str(m.get('time') or m.get('ts') or m.get('timestamp') or '').replace('T', ' ')[:19]
            if not ts and m.get('epoch'):
                ts = _epoch_to_local(m.get('epoch'))
            sender = str(m.get('sender') or m.get('nickname') or m.get('uin') or 'QQ成员').strip()
            out.append({'time': ts or datetime.now().strftime('%Y-%m-%d %H:%M:%S'), 'sender': sender, 'content': body, 'group': gname, 'chat_id': cid, 'chat_type': 'group', 'kind': 'text'})
        return out
    out = []
    cur_ts, cur_sender, buf = '', '', []
    def flush() -> None:
        body = '\n'.join(buf).strip()
        if cur_ts and body:
            out.append({'time': cur_ts, 'sender': cur_sender or 'QQ成员', 'content': body, 'group': gname, 'chat_id': cid, 'chat_type': 'group', 'kind': 'text'})
        buf.clear()
    for line in raw_text.splitlines():
        m = _QQ_HEADER_RE.match(line.strip())
        if m:
            flush()
            cur_ts = m.group(1).strip()
            cur_sender = m.group(2).strip()
        elif cur_ts:
            buf.append(line)
    flush()
    return out

def convert_douyin_export(raw_text: str, *, group_name: str = '抖音互动') -> list[dict]:
    text_s = raw_text.lstrip()
    gname = group_name or '抖音互动'
    cid = f'dy:{gname}'
    if text_s.startswith('{') or text_s.startswith('['):
        data = json.loads(text_s)
        items = (data.get('comments') or data.get('messages') or data.get('items') or []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        if isinstance(data, dict) and data.get('title') and not group_name:
            gname = str(data['title']).strip()
            cid = f'dy:{gname}'
        out = []
        for m in items:
            if not isinstance(m, dict):
                continue
            body = str(m.get('text') or m.get('content') or m.get('comment') or m.get('desc') or '').strip()
            if not body:
                continue
            u = m.get('user') if isinstance(m.get('user'), dict) else {}
            sender = str(m.get('sender') or m.get('nickname') or u.get('nickname') or m.get('author') or '抖音用户').strip()
            ts = str(m.get('time') or m.get('ts') or m.get('create_time_str') or '').replace('T', ' ')[:19] or _epoch_to_local(m.get('create_time'))
            out.append({'time': ts or datetime.now().strftime('%Y-%m-%d %H:%M:%S'), 'sender': sender, 'content': body, 'group': gname, 'chat_id': cid, 'chat_type': 'group', 'kind': 'text'})
        return out
    out = []
    for row in csv.DictReader(io.StringIO(raw_text)):
        n = {k.strip().lower(): (v or '').strip() for k, v in row.items() if k}
        body = n.get('text') or n.get('content') or n.get('comment') or n.get('评论内容') or n.get('内容') or ''
        if not body:
            continue
        sender = n.get('nickname') or n.get('user') or n.get('author') or n.get('昵称') or '抖音用户'
        ts = (n.get('time') or n.get('ts') or n.get('时间') or '').replace('T', ' ')[:19]
        row_g = n.get('video') or n.get('视频') or gname
        out.append({'time': ts or datetime.now().strftime('%Y-%m-%d %H:%M:%S'), 'sender': sender, 'content': body, 'group': row_g, 'chat_id': f'dy:{row_g}', 'chat_type': 'group', 'kind': 'text'})
    return out

def detect_adapter_format(raw_text: str) -> str:
    s = raw_text.lstrip()
    if s.startswith('{') or s.startswith('['):
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            return 'markdown'
        if isinstance(obj, dict):
            if 'messages' in obj and 'name' in obj and 'type' in obj:
                return 'telegram'
            if 'guild' in obj or ('channel' in obj and 'messages' in obj):
                return 'discord'
            if 'comments' in obj or obj.get('platform') == 'douyin':
                return 'douyin'
            if obj.get('platform') == 'qq':
                return 'qq'
            if 'number' in obj and 'body' in obj:
                return 'github'
        if isinstance(obj, list) and obj and isinstance(obj[0], dict):
            first = obj[0]
            if 'aweme_id' in first or 'comment' in first:
                return 'douyin'
            if 'ts' in first and 'user' in first and 'text' in first:
                return 'slack'
            if 'number' in first and 'body' in first:
                return 'github'
            if 'uin' in first or 'nickname' in first:
                return 'qq'
    for ln in s.splitlines()[:8]:
        if _QQ_HEADER_RE.match(ln.strip()):
            return 'qq'
    return 'markdown'

def import_via_adapter(conn, fmt: str, raw_text: str, *, group_name: str = '') -> dict:
    fmt = str(fmt or '').strip().lower()
    if fmt in ('', 'auto'):
        fmt = detect_adapter_format(raw_text)
    if fmt == 'telegram':
        records = convert_telegram_export(raw_text, group_name=group_name)
    elif fmt == 'qq':
        records = convert_qq_export(raw_text, group_name=group_name or 'QQ 会话')
    elif fmt == 'douyin':
        records = convert_douyin_export(raw_text, group_name=group_name or '抖音互动')
    elif fmt == 'discord':
        records = convert_discord_export(raw_text, group_name=group_name)
    elif fmt == 'slack':
        records = convert_slack_export(raw_text, group_name=group_name or 'Slack Channel')
    elif fmt == 'github':
        records = convert_github_issues_json(raw_text, group_name=group_name or 'GitHub Issues')
    elif fmt == 'markdown':
        records = convert_markdown_notes(raw_text, group_name=group_name or 'Markdown Notes')
    else:
        raise ValueError('适配器格式必须是 auto、qq、douyin、telegram、discord、slack、github 或 markdown')
    if not records:
        raise ValueError('未从输入数据中解析出有效消息')
    res = import_data(conn, f'adapter_{fmt}.json', json.dumps(records, ensure_ascii=False))
    res['adapter_format'] = fmt
    return res
