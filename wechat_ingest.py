"""Normalize already-authorized WeChat rows; this module does not access WeChat."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from core import (
    get_report_timezone, sync_action_items_for_rows,
    tokenize_cjk_bigrams, upsert_chat_meta,
)
from wechat_msg_parser import dumps_media_meta, parse_wechat_rich_content


def infer_chat_type(chat_id: str, explicit_type: str | None = None) -> str:
    if explicit_type in ('group', 'private', 'self', 'service', 'imported', 'web_feed'):
        return explicit_type
    if not isinstance(chat_id, str):
        return 'private'
    if chat_id.endswith('@chatroom'):
        return 'group'
    if chat_id in ('filehelper', 'weixin') or chat_id.startswith('gh_'):
        return 'service'
    return 'private'


def _identity(chat_id, row):
    if not isinstance(chat_id, str) or not chat_id.strip():
        raise ValueError('会话标识无效，拒绝导入')
    shard, local_id, sequence = row.get('shard'), row.get('local_id'), row.get('sort_seq')
    if not isinstance(shard, str) or not shard or local_id is None or sequence is None:
        raise ValueError('来源缺少分片、消息编号或排序号，拒绝猜测去重')
    payload = json.dumps([chat_id.strip(), shard, str(local_id), str(sequence), str(row.get('type', ''))],
                         ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def _timestamp(value):
    if isinstance(value, bool):
        return None
    try:
        seconds = int(value)
        if seconds <= 0 or seconds > 253402300799:
            return None
        instant = datetime.fromtimestamp(seconds, tz=timezone.utc)
        local = instant.astimezone(ZoneInfo(get_report_timezone()))
        return (local.strftime('%Y-%m-%d %H:%M:%S'), instant.isoformat(timespec='seconds'))
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def normalize_content(kind, value, username):
    """Remove a verified sender prefix and parse XML/rich payloads when present."""
    source_content = None
    if isinstance(value, str) and username:
        prefix = str(username) + ':\n'
        if value.startswith(prefix):
            source_content, value = value, value[len(prefix):]
    if not isinstance(value, str) or not value.strip():
        return '[' + kind + '：无可用文本]', 'placeholder', source_content, None
    if value == '[' + kind + ']':
        return value, 'placeholder', source_content, None

    parsed_text, meta = parse_wechat_rich_content(kind, value)
    if meta is not None and source_content is None and parsed_text != value:
        source_content = value

    if kind in ('文本', 'text', '文字'):
        return parsed_text, 'provided_text', source_content, meta
    if meta and meta.get('appmsg_type') == '57' and parsed_text:
        return parsed_text, 'provided_text', source_content, meta
    if kind in ('系统消息', 'system') and '撤回' in parsed_text:
        return parsed_text, 'nontext_metadata', source_content, meta
    if parsed_text.startswith('[') and parsed_text.endswith(']') and not meta:
        return parsed_text, 'placeholder', source_content, meta
    return parsed_text, 'nontext_metadata', source_content, meta


def _existing_lookup(conn, identities: list[str]) -> tuple[dict, dict]:
    """Batch-query existing dated and undated rows in chunks of 400."""
    dated_map: dict[str, dict] = {}
    undated_map: dict[str, dict] = {}
    for start in range(0, len(identities), 400):
        chunk = identities[start:start + 400]
        placeholders = ','.join('?' for _ in chunk)
        for r in conn.execute(
            f'SELECT source_identity, ts, content, kind FROM messages WHERE source_identity IN ({placeholders})',
            chunk,
        ):
            dated_map[r['source_identity']] = dict(r)
        for r in conn.execute(
            f'SELECT source_identity, raw_timestamp, content, kind FROM undated_messages WHERE source_identity IN ({placeholders})',
            chunk,
        ):
            undated_map[r['source_identity']] = dict(r)
    return dated_map, undated_map


def ingest_wechat_rows(conn, chat_name, chat_id, rows, *, chat_type=None, conflict_policy='abort'):
    """Store a single chat's rows by stable source identity, atomically per batch."""
    if not isinstance(chat_name, str) or not chat_name.strip():
        raise ValueError('会话名称不能为空')
    if not isinstance(chat_id, str) or not chat_id.strip():
        raise ValueError('会话标识不能为空')
    if conflict_policy not in ('abort', 'skip'):
        raise ValueError('conflict_policy 必须是 abort 或 skip')
    clean_name = chat_name.strip()
    clean_id = chat_id.strip()
    resolved_type = infer_chat_type(clean_id, chat_type)

    prepared = []
    max_seq = 0
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('来源记录格式错误，整批已回滚')
        identity = _identity(clean_id, row)
        seq = int(row.get('sort_seq') or 0)
        if seq > max_seq:
            max_seq = seq
        prepared.append((identity, row))

    existing_dated, existing_undated = _existing_lookup(conn, [p[0] for p in prepared])

    added = duplicates = undated = conflicts = upgraded = 0
    conflict_records = []
    pending_dated = []
    pending_undated = []
    pending_upgrades = []
    inserted_meta_rows = []
    imported_at = datetime.now().astimezone().isoformat(timespec='seconds')

    for identity, row in prepared:
        sender = row.get('sender_name') or row.get('sender_username') or '未知发送者'
        sender = str(sender).strip() or '未知发送者'
        username = row.get('sender_username')
        sender_identity = (hashlib.sha256(str(username).encode('utf-8')).hexdigest()
                           if username else None)
        kind = str(row.get('type') or '未知类型')
        value = row.get('content')
        content, content_status, source_content, meta = normalize_content(kind, value, username)
        meta_json = dumps_media_meta(meta)

        exists_dated = existing_dated.get(identity)
        exists_undated = existing_undated.get(identity)
        timestamp = _timestamp(row.get('create_time'))

        if exists_dated or exists_undated:
            old_val = exists_dated['content'] if exists_dated else ''
            same_dated = (
                exists_dated and timestamp
                and exists_dated['ts'] == timestamp[0]
                and (
                    old_val == content
                    or (source_content is not None and old_val == source_content)
                    or (isinstance(value, str) and (old_val == value or value.endswith(':\n' + old_val)))
                )
                and exists_dated['kind'] == kind
            )
            old_uval = exists_undated['content'] if exists_undated else ''
            same_undated = (
                exists_undated and not timestamp
                and exists_undated['raw_timestamp'] == str(row.get('create_time', ''))
                and (
                    old_uval == content
                    or (source_content is not None and old_uval == source_content)
                    or (isinstance(value, str) and (old_uval == value or value.endswith(':\n' + old_uval)))
                )
                and exists_undated['kind'] == kind
            )
            if same_dated or same_undated:
                duplicates += 1
                if same_dated and exists_dated['content'] != content and meta_json is not None:
                    # Upgrade legacy raw XML row in-place to parsed readable text + metadata
                    fts_tok = tokenize_cjk_bigrams(content) if content_status == 'provided_text' else ''
                    pending_upgrades.append((content, content_status, source_content, meta_json, fts_tok, identity))
            else:
                conflicts += 1
                conflict_records.append((
                    imported_at, clean_name, clean_id, identity,
                    exists_dated['ts'] if exists_dated else (exists_undated['raw_timestamp'] if exists_undated else None),
                    timestamp[0] if timestamp else str(row.get('create_time', '')),
                    exists_dated['content'] if exists_dated else (exists_undated['content'] if exists_undated else None),
                    content,
                    exists_dated['kind'] if exists_dated else (exists_undated['kind'] if exists_undated else None),
                    kind,
                    '源记录与本地已导入内容或时间不一致（可能是撤回/编辑或分片重组）',
                ))
            continue

        if timestamp is None:
            pending_undated.append((
                identity, clean_name, clean_id, clean_id, resolved_type, sender, sender_identity,
                str(row.get('create_time', '')), content, kind, content_status,
                source_content, meta_json, '时间缺失或无法可靠转换',
            ))
            continue

        ts, original = timestamp
        digest = hashlib.sha256(('wechat:' + identity).encode('ascii')).hexdigest()
        fts_tok = tokenize_cjk_bigrams(content) if content_status == 'provided_text' else ''
        pending_dated.append((
            digest, clean_name, clean_id, clean_id, resolved_type, sender, sender_identity,
            ts, content, kind, imported_at, 'wechat_local', original,
            'epoch_utc_converted', identity, content_status, source_content, meta_json, fts_tok,
        ))
        inserted_meta_rows.append({
            'group_name': clean_name, 'chat_key': clean_id, 'chat_type': resolved_type,
            'sender': sender, 'ts': ts, 'content': content, 'content_status': content_status,
            'source_identity': identity,
        })

    if conflicts and conflict_policy == 'abort':
        with conn:
            conn.executemany(
                'INSERT INTO sync_conflicts(detected_at,group_name,chat_id,source_identity,old_ts,new_ts,old_content,new_content,old_kind,new_kind,reason) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                conflict_records,
            )
        return {
            'added': 0, 'duplicates': duplicates, 'undated': 0,
            'conflicts': conflicts, 'conflict_aborted': True,
            'chat_id': clean_id, 'chat_key': clean_id, 'chat_type': resolved_type,
            'max_sort_seq': max_seq,
        }

    with conn:
        if conflict_records:
            conn.executemany(
                'INSERT INTO sync_conflicts(detected_at,group_name,chat_id,source_identity,old_ts,new_ts,old_content,new_content,old_kind,new_kind,reason) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                conflict_records,
            )
        if pending_upgrades:
            conn.executemany(
                'UPDATE messages SET content=?, content_status=?, source_content=?, media_meta=?, fts_tokens=? WHERE source_identity=?',
                pending_upgrades,
            )
            upgraded = len(pending_upgrades)
        if pending_undated:
            conn.executemany(
                'INSERT INTO undated_messages(source_identity,group_name,chat_key,chat_id,chat_type,sender,sender_identity,raw_timestamp,content,kind,content_status,source_content,media_meta,reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                pending_undated,
            )
            undated = len(pending_undated)
        if pending_dated:
            conn.executemany(
                'INSERT INTO messages(digest,group_name,chat_key,chat_id,chat_type,sender,sender_identity,ts,content,kind,imported_at,source,original_timestamp,timestamp_basis,source_identity,content_status,source_content,media_meta,fts_tokens) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                pending_dated,
            )
            added = len(pending_dated)
            # Link persisted action items for newly inserted rows
            identities_added = [r['source_identity'] for r in inserted_meta_rows]
            id_map = {}
            for start in range(0, len(identities_added), 400):
                chunk = identities_added[start:start + 400]
                ph = ','.join('?' for _ in chunk)
                for row_id_rec in conn.execute(
                    f'SELECT id, source_identity FROM messages WHERE source_identity IN ({ph})', chunk
                ):
                    id_map[row_id_rec['source_identity']] = row_id_rec['id']
            for item in inserted_meta_rows:
                item['id'] = id_map.get(item['source_identity'])
            sync_action_items_for_rows(conn, [r for r in inserted_meta_rows if r.get('id')])
        upsert_chat_meta(conn, clean_id, clean_name, resolved_type, last_sort_seq=max_seq, synced=True)

    return {
        'added': added, 'duplicates': duplicates, 'upgraded': upgraded, 'undated': undated,
        'conflicts': conflicts, 'conflict_aborted': False,
        'chat_id': clean_id, 'chat_key': clean_id, 'chat_type': resolved_type,
        'max_sort_seq': max_seq,
    }
