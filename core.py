"""W-BOT Lab: offline, read-only chat analytics core. Python 3.10+, stdlib only."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import secrets
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
_data_root = os.environ.get('WBOT_DATA_DIR', '').strip()
if not _data_root or not Path(_data_root).is_absolute():
    raise RuntimeError('请通过 --data-dir 或 WBOT_DATA_DIR 指定绝对路径作为数据目录')
DATA_ROOT = Path(_data_root).resolve()
DB_PATH = DATA_ROOT / 'data' / 'messages.sqlite3'
DEFAULT_TIMEZONE = 'Asia/Singapore'


def get_report_timezone() -> str:
    tz = os.environ.get('WBOT_TIMEZONE', '').strip() or DEFAULT_TIMEZONE
    ZoneInfo(tz)
    return tz


REPORT_TIMEZONE = get_report_timezone()

TOPICS = {
    '模型与推理': ['GPT', 'ChatGPT', 'OpenAI', 'Claude', 'Gemini', 'Qwen', 'DeepSeek', '模型', '推理', 'Astra', 'Sonnet', 'Kimi', 'Grok', '豆包', '通义千问', '大模型', '上下文', '提示词'],
    '额度与订阅': ['额度', '订阅', '套餐', '会员', '付费', '价格', '重置', 'token', '限额', '配额', '续费', '账号'],
    '编程与 Agent': ['Codex', 'Agent', 'MCP', 'Python', 'Git', '代码', '脚本', 'API', '调试', '仓库', '部署', '编程'],
    'Bug 与排障': ['bug', '报错', '异常', '崩溃', '闪退', '卡死', '失败', '修复', 'fix', 'error', 'exception', 'traceback', 'issue', '待办', 'todo', 'fixme', '排查'],
    '科研与模拟': ['GROMACS', 'Q-Chem', 'Gaussian', '分子', '模拟', '结晶', 'PM6', '受体', '论文', '数据分析'],
    '视频与创作': ['视频', '剪辑', '图片', '绘图', 'Blender', 'ComfyUI', '生成', '封面'],
    '系统与硬件': ['硬盘', '显卡', '内存', 'Windows', 'Linux', '电脑', '驱动', '磁盘', '网络', '服务器'],
}

AI_TERMS = [
    'ChatGPT', 'GPT', 'Claude', 'Gemini', 'DeepSeek', 'Qwen', 'Kimi', 'Grok', '豆包',
    'Codex', 'Agent', 'MCP', 'API', '模型', '额度', '订阅', '重置', '价格', '视频', '图片',
    'bug', '报错', 'TODO', '修复',
]

_BUG_KEYWORDS = (
    'bug', '报错', '异常', '崩溃', '闪退', '卡死', '失败', '修复', '修一下', '有问题',
    '不对', '无效', '超时', '挂了', 'error', 'exception', 'traceback', 'errno', 'exit code',
    'fixme', 'issue', 'broken', 'crash', 'failed',
)
_TODO_KEYWORDS = (
    'todo', 'fixme', '待办', '记得', '需要修', '回头', '别忘了', '下一步', '计划', '准备改',
    '待处理', '待核查', '-[ ]', '[ ]',
)
_URL_RE = re.compile(r'https?://[^\s<>"\'）\]]+', re.IGNORECASE)
_PATH_RE = re.compile(r'(?:[A-Za-z]:\\[^\s"\'<>|]+|/(?:[\w.-]+/)+[\w.-]+\.(?:py|js|ts|tsx|rs|json|md|yml|yaml|bat|sh|sql))')
_CODE_HINT_RE = re.compile(r'(```|`[^`\n]{2,120}`|\b(?:python|pip|npm|npx|node|git|cargo|pytest|pwsh)\s+[^\n]+)', re.IGNORECASE)
_FTS5_SUPPORTED = None


def topics_config_path() -> Path:
    return DATA_ROOT / 'data' / 'topics.json'


def load_topics() -> dict[str, list[str]]:
    merged = {k: list(v) for k, v in TOPICS.items()}
    path = topics_config_path()
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(raw, dict):
                for name, words in raw.items():
                    if isinstance(name, str) and name.strip() and isinstance(words, list):
                        cleaned = [str(w).strip() for w in words if str(w).strip()]
                        if cleaned:
                            merged[name.strip()] = cleaned
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            pass
    return merged


def save_custom_topics(topics_dict: dict[str, list[str]]) -> dict[str, list[str]]:
    if not isinstance(topics_dict, dict) or len(topics_dict) > 64:
        raise ValueError('话题配置必须是包含不超过 64 项的 JSON 对象')
    cleaned: dict[str, list[str]] = {}
    for name, words in topics_dict.items():
        key = str(name).strip()
        if not key or len(key) > 60 or not isinstance(words, list):
            raise ValueError('话题名与关键词列表格式无效')
        items = [str(w).strip() for w in words if str(w).strip()][:100]
        if items:
            cleaned[key] = items
    path = topics_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + secrets.token_hex(4) + '.tmp')
    tmp.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, path)
    return load_topics()


def _supports_fts5(conn: sqlite3.Connection) -> bool:
    global _FTS5_SUPPORTED
    if _FTS5_SUPPORTED is not None:
        return _FTS5_SUPPORTED
    try:
        opts = {row[0] for row in conn.execute('PRAGMA compile_options')}
        _FTS5_SUPPORTED = any('ENABLE_FTS5' in opt for opt in opts)
    except sqlite3.Error:
        _FTS5_SUPPORTED = False
    return _FTS5_SUPPORTED


def _ensure_fts5(conn: sqlite3.Connection) -> bool:
    if not _supports_fts5(conn):
        return False
    try:
        existed = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='messages_fts'"
        ).fetchone() is not None
        conn.executescript('''
        CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
          content, sender, group_name,
          content='messages', content_rowid='id',
          tokenize='unicode61'
        );
        CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
          INSERT INTO messages_fts(rowid, content, sender, group_name)
          VALUES (new.id, new.content, new.sender, new.group_name);
        END;
        CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
          INSERT INTO messages_fts(messages_fts, rowid, content, sender, group_name)
          VALUES ('delete', old.id, old.content, old.sender, old.group_name);
        END;
        CREATE TRIGGER IF NOT EXISTS messages_au AFTER UPDATE ON messages BEGIN
          INSERT INTO messages_fts(messages_fts, rowid, content, sender, group_name)
          VALUES ('delete', old.id, old.content, old.sender, old.group_name);
          INSERT INTO messages_fts(rowid, content, sender, group_name)
          VALUES (new.id, new.content, new.sender, new.group_name);
        END;
        ''')
        if not existed:
            msg_count = conn.execute('SELECT COUNT(*) FROM messages').fetchone()[0]
            if msg_count:
                conn.execute("INSERT INTO messages_fts(messages_fts) VALUES('rebuild')")
        return True
    except sqlite3.Error:
        return False


def connect(db_path=DB_PATH):
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.executescript('''
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS messages (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      digest TEXT UNIQUE NOT NULL,
      group_name TEXT NOT NULL,
      chat_id TEXT,
      chat_type TEXT NOT NULL DEFAULT 'group',
      sender TEXT NOT NULL,
      ts TEXT NOT NULL,
      content TEXT NOT NULL,
      kind TEXT NOT NULL DEFAULT 'text',
      imported_at TEXT NOT NULL,
      source TEXT NOT NULL,
      original_timestamp TEXT,
      timestamp_basis TEXT NOT NULL DEFAULT 'legacy_unknown',
      source_identity TEXT,
      sender_identity TEXT,
      content_status TEXT NOT NULL DEFAULT 'provided_text',
      source_content TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_message_group_ts ON messages(group_name,ts);
    CREATE INDEX IF NOT EXISTS idx_message_group_sender ON messages(group_name,sender);
    CREATE TABLE IF NOT EXISTS screen_captures (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      group_name TEXT NOT NULL,
      captured_at TEXT NOT NULL,
      saved_at TEXT NOT NULL,
      source TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS screen_lines (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      capture_id INTEGER NOT NULL REFERENCES screen_captures(id),
      line_number INTEGER NOT NULL,
      content TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_screen_captures_group ON screen_captures(group_name,id);
    CREATE INDEX IF NOT EXISTS idx_screen_lines_capture ON screen_lines(capture_id,line_number);
    CREATE TABLE IF NOT EXISTS undated_messages (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      source_identity TEXT UNIQUE NOT NULL,
      group_name TEXT NOT NULL,
      chat_id TEXT,
      chat_type TEXT NOT NULL DEFAULT 'group',
      sender TEXT NOT NULL,
      sender_identity TEXT,
      raw_timestamp TEXT,
      content TEXT NOT NULL,
      kind TEXT NOT NULL,
      content_status TEXT NOT NULL,
      source_content TEXT,
      reason TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS sync_conflicts (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      detected_at TEXT NOT NULL,
      group_name TEXT NOT NULL,
      chat_id TEXT,
      source_identity TEXT NOT NULL,
      old_ts TEXT,
      new_ts TEXT,
      old_content TEXT,
      new_content TEXT,
      old_kind TEXT,
      new_kind TEXT,
      reason TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS alerts (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      created_at TEXT NOT NULL,
      rule_name TEXT NOT NULL,
      severity TEXT NOT NULL DEFAULT 'info',
      group_name TEXT NOT NULL,
      chat_type TEXT NOT NULL DEFAULT 'group',
      message_id INTEGER,
      source_identity TEXT,
      ts TEXT NOT NULL,
      sender TEXT NOT NULL,
      snippet TEXT NOT NULL,
      matched_terms TEXT NOT NULL DEFAULT '[]',
      is_read INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX IF NOT EXISTS idx_alerts_read_id ON alerts(is_read, id DESC);
    ''')
    columns = {row[1] for row in conn.execute('PRAGMA table_info(messages)')}
    for name, definition in [
        ('chat_id', 'TEXT'),
        ('chat_type', "TEXT NOT NULL DEFAULT 'group'"),
        ('original_timestamp', 'TEXT'),
        ('timestamp_basis', "TEXT NOT NULL DEFAULT 'legacy_unknown'"),
        ('source_identity', 'TEXT'),
        ('sender_identity', 'TEXT'),
        ('content_status', "TEXT NOT NULL DEFAULT 'provided_text'"),
        ('source_content', 'TEXT'),
    ]:
        if name not in columns:
            try:
                conn.execute(f'ALTER TABLE messages ADD COLUMN {name} {definition}')
            except sqlite3.OperationalError as exc:
                if 'duplicate column name' not in str(exc).lower():
                    raise
    undated_columns = {row[1] for row in conn.execute('PRAGMA table_info(undated_messages)')}
    for name, definition in [
        ('chat_id', 'TEXT'),
        ('chat_type', "TEXT NOT NULL DEFAULT 'group'"),
        ('sender_identity', 'TEXT'),
        ('source_content', 'TEXT'),
    ]:
        if name not in undated_columns:
            try:
                conn.execute(f'ALTER TABLE undated_messages ADD COLUMN {name} {definition}')
            except sqlite3.OperationalError as exc:
                if 'duplicate column name' not in str(exc).lower():
                    raise
    conn.execute('CREATE INDEX IF NOT EXISTS idx_message_chat_id ON messages(chat_id,ts)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_message_chat_type ON messages(chat_type,group_name,ts)')
    conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_message_source_identity ON messages(source_identity) WHERE source_identity IS NOT NULL')
    _ensure_fts5(conn)
    return conn


def normalize_timestamp_info(value):
    s = str(value or '').strip()
    if not s:
        raise ValueError('缺少时间字段')
    s = s.replace('年', '-').replace('月', '-').replace('日', '').replace('/', '-').replace('T', ' ')
    s = re.sub(r'\s+', ' ', s.strip())
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%d'):
        try:
            parsed = datetime.strptime(s, fmt)
            basis = 'date_only' if fmt == '%Y-%m-%d' else 'naive_assumed_local'
            return parsed.strftime('%Y-%m-%d %H:%M:%S'), basis
        except ValueError:
            pass
    try:
        parsed = datetime.fromisoformat(s)
        if parsed.utcoffset() is not None:
            parsed = parsed.astimezone(ZoneInfo(get_report_timezone()))
            return parsed.strftime('%Y-%m-%d %H:%M:%S'), 'offset_converted'
        return parsed.strftime('%Y-%m-%d %H:%M:%S'), 'naive_assumed_local'
    except ValueError:
        raise ValueError(f'无法识别时间：{str(value)[:80]}')


def normalize_timestamp(value):
    return normalize_timestamp_info(value)[0]


def parse_records(filename, data):
    ext = Path(filename).suffix.lower()
    pre_errors = []
    if ext == '.csv':
        reader = csv.DictReader(io.StringIO(data.lstrip('\ufeff')))
        if not reader.fieldnames:
            raise ValueError('CSV 无表头')
        raw = list(reader)
    elif ext == '.json':
        loaded = json.loads(data)
        raw = loaded.get('messages', []) if isinstance(loaded, dict) else loaded
        if not isinstance(raw, list):
            raise ValueError('JSON 应为消息数组或 {"messages": [...]}')
    elif ext == '.txt':
        pattern = re.compile(r'^\s*\[?(\d{4}[-/]\d{1,2}[-/]\d{1,2}[ T]\d{1,2}:\d{2}(?::\d{2})?)\]?\s+(.{1,80}?)\s*[:：]\s*(.*)$')
        raw = []
        for line_number, line in enumerate(data.splitlines(), 1):
            match = pattern.match(line)
            if match:
                raw.append({'time': match.group(1), 'sender': match.group(2), 'content': match.group(3)})
            elif raw:
                raw[-1]['content'] += '\n' + line
            elif line.strip():
                pre_errors.append(f'第 {line_number} 行：首条消息前的内容无法识别')
        if not raw:
            raise ValueError('TXT 格式不匹配，请使用：[2026-11-06 14:22] 张三: 消息内容')
    else:
        raise ValueError('只支持 CSV、JSON、TXT')

    def pick(row, keys, preserve=False):
        for k in keys:
            v = row.get(k)
            if v is not None and str(v).strip():
                return str(v) if preserve else str(v).strip()
        return ''

    parsed = []
    errors = pre_errors
    for i, row in enumerate(raw, 1):
        try:
            if not isinstance(row, dict):
                raise ValueError('不是对象')
            original_timestamp = pick(row, ['original_timestamp', 'time', 'ts', 'timestamp', 'datetime', 'date', '时间', '发送时间'])
            ts, timestamp_basis = normalize_timestamp_info(original_timestamp)
            if row.get('timestamp_basis') == 'legacy_unknown' and 'original_timestamp' in row and row['original_timestamp'] is None:
                original_timestamp = None
                timestamp_basis = 'legacy_unknown'
            sender = pick(row, ['sender', 'author', 'member', 'nickname', 'from', '发送人', '昵称', '成员'])
            content = pick(row, ['content', 'text', 'message', 'body', '内容', '消息'], preserve=True)
            source_content = row.get('source_content')
            if source_content is not None and not isinstance(source_content, str):
                raise ValueError('来源正文格式无效')
            group = pick(row, ['group', 'group_name', 'chat', 'chat_name', 'room', '群聊', '群名', '会话']) or '默认群聊'
            chat_id = pick(row, ['chat_id']) or None
            chat_type = pick(row, ['chat_type']) or ('private' if chat_id and not chat_id.endswith('@chatroom') else 'group')
            if chat_type not in ('group', 'private', 'self', 'service', 'imported', 'web_feed'):
                chat_type = 'group'
            kind = pick(row, ['kind', 'type', '消息类型']) or 'text'
            content_status = row.get('content_status', 'provided_text')
            if content_status not in ('provided_text', 'placeholder', 'nontext_metadata'):
                raise ValueError('内容状态无效')
            if not sender:
                raise ValueError('缺少成员')
            if not content:
                raise ValueError('缺少内容')
            if any(len(v) > 1000 for v in [sender, group, kind]):
                raise ValueError('字段超长')
            parsed.append({
                'ts': ts, 'original_timestamp': original_timestamp, 'timestamp_basis': timestamp_basis,
                'content_status': content_status, 'sender': sender, 'content': content,
                'source_content': source_content, 'group_name': group, 'chat_id': chat_id,
                'chat_type': chat_type, 'kind': kind,
            })
        except Exception as e:
            errors.append(f'第 {i} 行：{e}')
    return parsed, errors


def import_data(conn, filename, data):
    parsed, errors = parse_records(filename, data)
    if not parsed:
        raise ValueError('没有有效消息：' + '；'.join(errors[:3]))
    added = 0
    imported_at = datetime.now().isoformat(timespec='seconds')
    with conn:
        for rec in parsed:
            raw = json.dumps([rec['group_name'], rec['sender'], rec['ts'], rec['content'], rec['kind']], ensure_ascii=False)
            digest = hashlib.sha256(raw.encode('utf-8')).hexdigest()
            cur = conn.execute(
                'INSERT OR IGNORE INTO messages(digest,group_name,chat_id,chat_type,sender,ts,content,kind,imported_at,source,original_timestamp,timestamp_basis,content_status,source_content) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (digest, rec['group_name'], rec['chat_id'], rec['chat_type'], rec['sender'], rec['ts'], rec['content'],
                 rec['kind'], imported_at, filename[:255], rec['original_timestamp'], rec['timestamp_basis'],
                 rec['content_status'], rec['source_content']),
            )
            added += cur.rowcount
    return {'parsed': len(parsed), 'added': added, 'duplicates': len(parsed) - added, 'invalid': len(errors), 'errors': errors[:8]}


def groups(conn, chat_type=''):
    cond = []
    values = []
    if chat_type:
        cond.append('chat_type=?')
        values.append(chat_type)
    where = 'WHERE ' + ' AND '.join(cond) if cond else ''
    sql = (
        'SELECT group_name as name, MAX(chat_id) as chat_id, MAX(chat_type) as chat_type, '
        'COUNT(*) as count, COUNT(DISTINCT sender) as members, '
        'MIN(ts) as from_time, MAX(ts) as to_time '
        f'FROM messages {where} GROUP BY group_name ORDER BY count DESC'
    )
    return [dict(row) for row in conn.execute(sql, values)]


def _build_query_clauses(group='', day='', member='', keyword='', start='', end='', chat_type='', kind=''):
    cond = []
    values = []
    if group:
        cond.append('group_name=?')
        values.append(group)
    if chat_type:
        cond.append('chat_type=?')
        values.append(chat_type)
    if kind:
        cond.append('kind=?')
        values.append(kind)
    if day:
        cond.append('substr(ts,1,10)=?')
        values.append(day)
    if start:
        cond.append('ts>=?')
        values.append(start + ' 00:00:00')
    if end:
        cond.append('ts<?')
        values.append(end + ' 00:00:00')
    if member:
        cond.append('sender=?')
        values.append(member)
    if keyword:
        terms = [t for t in str(keyword).strip().split() if t]
        for term in terms or [str(keyword)]:
            escaped = term.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
            cond.append("content LIKE ? ESCAPE '\\'")
            values.append('%' + escaped + '%')
    return cond, values


def _query(conn, group='', day='', member='', keyword='', limit=10000, offset=0,
           *, start='', end='', chat_type='', kind=''):
    cond, values = _build_query_clauses(group, day, member, keyword, start, end, chat_type, kind)
    where = 'WHERE ' + ' AND '.join(cond) if cond else ''
    sql = (
        'SELECT id,group_name,chat_id,chat_type,sender,sender_identity,ts,content,'
        'source_content,kind,source,original_timestamp,timestamp_basis,content_status '
        'FROM messages ' + where + ' ORDER BY ts ASC,id ASC'
    )
    if limit is not None:
        sql += ' LIMIT ? OFFSET ?'
        values += [min(max(int(limit), 1), 10000), max(int(offset), 0)]
    return [dict(r) for r in conn.execute(sql, values)]


def topic_counts(messages, topics=None):
    topics = topics or load_topics()
    c = Counter()
    examples = defaultdict(list)
    for msg in messages:
        try:
            status = msg['content_status']
        except (KeyError, IndexError):
            status = 'provided_text'
        if status != 'provided_text':
            continue
        txt = msg['content'].lower()
        for topic, words in topics.items():
            if any(w.lower() in txt for w in words):
                c[topic] += 1
                if len(examples[topic]) < 3:
                    examples[topic].append({
                        'id': msg['id'], 'sender': msg['sender'],
                        'ts': msg['ts'], 'content': msg['content'][:180],
                    })
    return [{'topic': k, 'count': v, 'examples': examples[k]} for k, v in c.most_common()]


def stats(conn, group='', chat_type=''):
    msgs = _query(conn, group, limit=None, chat_type=chat_type)
    total = len(msgs)
    members = Counter(x['sender'] for x in msgs)
    daily = Counter(x['ts'][:10] for x in msgs)
    kind = Counter(x['kind'] for x in msgs)
    output = [
        {
            'name': k, 'count': v, 'share': round(v / total * 100, 2) if total else 0,
            'days': len({m['ts'][:10] for m in msgs if m['sender'] == k}),
        }
        for k, v in members.most_common()
    ]
    return {
        'total': total, 'members': len(members),
        'from': msgs[0]['ts'] if msgs else None, 'to': msgs[-1]['ts'] if msgs else None,
        'ranking': output, 'daily': [{'day': k, 'count': v} for k, v in sorted(daily.items())],
        'topics': topic_counts(msgs), 'kinds': dict(kind), 'truncated': False,
        'timezone': get_report_timezone(),
    }


def daily_report(conn, group, day):
    msgs = _query(conn, group, day=day, limit=None)
    by_sender = Counter(m['sender'] for m in msgs)
    by_hour = Counter(m['ts'][11:13] for m in msgs)
    topics = topic_counts(msgs)
    return {
        'day': day, 'group': group, 'total': len(msgs), 'members': len(by_sender),
        'top_members': [{'name': k, 'count': v} for k, v in by_sender.most_common(10)],
        'hours': [{'hour': h, 'count': by_hour.get(f'{h:02d}', 0)} for h in range(24)],
        'topics': topics,
        'samples': [{'id': m['id'], 'ts': m['ts'], 'sender': m['sender'], 'content': m['content'][:220]} for m in msgs[:10]],
        'method': '关键词规则计数（可重复命中）；不是大模型推断。原文引用保留消息 ID。',
        'timezone': get_report_timezone(),
    }


def member_profile(conn, group, member):
    all_msgs = _query(conn, group, limit=None)
    msgs = [m for m in all_msgs if m['sender'] == member]
    c = Counter(m['ts'][:10] for m in msgs)
    return {
        'member': member, 'group': group, 'count': len(msgs),
        'share': round(100 * len(msgs) / len(all_msgs), 2) if all_msgs else 0,
        'active_days': len(c), 'daily': [{'day': k, 'count': v} for k, v in sorted(c.items())],
        'topics': topic_counts(msgs),
        'recent': [{'id': m['id'], 'ts': m['ts'], 'content': m['content'][:220]} for m in msgs[-8:]][::-1],
        'method': '仅描述可核验的聊天行为，不推断成员性格、心理或身份。',
    }


def search(conn, group='', keyword='', member='', day='', limit=100, offset=0,
           *, start='', end='', chat_type='', kind='', regex=False, newest_first=False):
    limit = min(max(int(limit), 1), 10000)
    offset = max(int(offset), 0)
    if regex and keyword:
        if len(keyword) > 300:
            raise ValueError('正则表达式过长（最多 300 字符）')
        try:
            pattern = re.compile(keyword, re.IGNORECASE)
        except re.error as exc:
            raise ValueError(f'正则表达式语法无效：{exc}') from exc
        cond, values = _build_query_clauses(group, day, member, '', start, end, chat_type, kind)
        where = 'WHERE ' + ' AND '.join(cond) if cond else ''
        order = 'ORDER BY ts DESC,id DESC' if newest_first else 'ORDER BY ts ASC,id ASC'
        sql = (
            'SELECT id,group_name,chat_id,chat_type,sender,sender_identity,ts,content,'
            'source_content,kind,source,original_timestamp,timestamp_basis,content_status '
            'FROM messages ' + where + ' ' + order
        )
        matched = [dict(r) for r in conn.execute(sql, values) if pattern.search(r['content'] or '')]
        total = len(matched)
        rows = matched[offset:offset + limit]
        return {'messages': rows, 'total': total, 'limit': limit, 'offset': offset,
                'has_more': offset + len(rows) < total}

    cond, values = _build_query_clauses(group, day, member, keyword, start, end, chat_type, kind)
    where = 'WHERE ' + ' AND '.join(cond) if cond else ''
    total = conn.execute('SELECT COUNT(*) FROM messages ' + where, values).fetchone()[0]
    order = 'ORDER BY ts DESC,id DESC' if newest_first else 'ORDER BY ts ASC,id ASC'
    sql = (
        'SELECT id,group_name,chat_id,chat_type,sender,sender_identity,ts,content,'
        'source_content,kind,source,original_timestamp,timestamp_basis,content_status '
        'FROM messages ' + where + ' ' + order + ' LIMIT ? OFFSET ?'
    )
    rows = [dict(r) for r in conn.execute(sql, values + [limit, offset])]
    return {'messages': rows, 'total': total, 'limit': limit, 'offset': offset,
            'has_more': offset + len(rows) < total}


def get_chat_context(conn, message_id, before=5, after=5):
    try:
        mid = int(message_id)
    except (TypeError, ValueError) as exc:
        raise ValueError('message_id 必须是整数') from exc
    before = min(max(int(before), 0), 50)
    after = min(max(int(after), 0), 50)
    target = conn.execute(
        'SELECT id,group_name,chat_id,chat_type,sender,sender_identity,ts,content,kind,content_status '
        'FROM messages WHERE id=?', (mid,),
    ).fetchone()
    if not target:
        raise ValueError(f'未找到消息 #{mid}')
    prev_rows = [dict(r) for r in conn.execute(
        'SELECT id,group_name,chat_id,chat_type,sender,ts,content,kind,content_status '
        'FROM messages WHERE group_name=? AND (ts<? OR (ts=? AND id<?)) '
        'ORDER BY ts DESC, id DESC LIMIT ?',
        (target['group_name'], target['ts'], target['ts'], target['id'], before),
    )][::-1]
    next_rows = [dict(r) for r in conn.execute(
        'SELECT id,group_name,chat_id,chat_type,sender,ts,content,kind,content_status '
        'FROM messages WHERE group_name=? AND (ts>? OR (ts=? AND id>?)) '
        'ORDER BY ts ASC, id ASC LIMIT ?',
        (target['group_name'], target['ts'], target['ts'], target['id'], after),
    )]
    return {'target': dict(target), 'before': prev_rows, 'after': next_rows}


def extract_action_items(conn, group='', *, chat_type='', start='', end='', category='', keyword='', limit=100):
    limit = min(max(int(limit), 1), 500)
    cond, values = _build_query_clauses(group, '', '', keyword, start, end, chat_type, '')
    cond.append("content_status='provided_text'")
    where = 'WHERE ' + ' AND '.join(cond)
    rows = conn.execute(
        'SELECT id,group_name,chat_id,chat_type,sender,ts,content,kind '
        f'FROM messages {where} ORDER BY ts DESC, id DESC',
        values,
    )
    counts = Counter()
    items = []
    for row in rows:
        text = row['content'] or ''
        lower = text.lower()
        cats = []
        if any(k in lower for k in _BUG_KEYWORDS):
            cats.append('bug')
        if any(k in lower for k in _TODO_KEYWORDS):
            cats.append('todo')
        urls = _URL_RE.findall(text)
        if urls:
            cats.append('link')
        paths = _PATH_RE.findall(text)
        if paths or _CODE_HINT_RE.search(text):
            cats.append('code')
        if not cats:
            continue
        if category and category not in cats:
            continue
        for cat in cats:
            counts[cat] += 1
        if len(items) < limit:
            items.append({
                'id': row['id'],
                'group_name': row['group_name'],
                'chat_id': row['chat_id'],
                'chat_type': row['chat_type'],
                'sender': row['sender'],
                'ts': row['ts'],
                'categories': cats,
                'summary': text.replace('\n', ' ')[:180],
                'content': text,
                'urls': urls[:5],
                'paths': paths[:5],
            })
    return {
        'group': group,
        'chat_type': chat_type,
        'total_matched': sum(counts.values()) if category else len(items) if len(items) < limit else None,
        'category_counts': dict(counts),
        'items': items,
        'method': '本地零联网规则提取（识别 Bug/报错/待办/代码路径/链接），不代表语义完成状态。',
    }


def export_messages(conn, group='', day=''):
    return {
        'schema_version': 2,
        'timezone': get_report_timezone(),
        'messages': _query(conn, group, day=day, limit=None),
        'note': '包含所选有日期消息，不含无日期记录、来源身份和屏幕识别记录；单次导入请求上限为 15 MB。请使用 SQLite 备份保存完整数据。',
    }


def save_screen_capture(conn, group, captured_at, lines):
    """Store reviewed OCR snippets separately from actual imported messages."""
    if not isinstance(group, str) or not group.strip() or len(group) > 1000:
        raise ValueError('会话名称无效')
    if not isinstance(captured_at, str) or not captured_at:
        raise ValueError('采集时间无效')
    if not isinstance(lines, list) or not lines or len(lines) > 1000:
        raise ValueError('请保留 1 至 1000 条经过核对的识别文本')
    if any(not isinstance(line, str) or not line.strip() or len(line) > 100000 for line in lines):
        raise ValueError('识别文本为空、格式错误或单条超过 100000 字符')
    saved_at = datetime.now().astimezone().isoformat(timespec='seconds')
    with conn:
        cur = conn.execute(
            'INSERT INTO screen_captures(group_name,captured_at,saved_at,source) VALUES (?,?,?,?)',
            (group.strip(), captured_at, saved_at, '微信可见画面 OCR，保存前人工核对'),
        )
        capture_id = cur.lastrowid
        conn.executemany(
            'INSERT INTO screen_lines(capture_id,line_number,content) VALUES (?,?,?)',
            [(capture_id, i, line.strip()) for i, line in enumerate(lines, 1)],
        )
    return {'capture_id': capture_id, 'lines': len(lines), 'captured_at': captured_at}


def screen_summary(conn, group):
    rows = [dict(r) for r in conn.execute('''
        SELECT l.id,l.capture_id,l.line_number,l.content,c.captured_at
        FROM screen_lines l JOIN screen_captures c ON c.id=l.capture_id
        WHERE c.group_name=? ORDER BY l.id DESC''', (group,))]
    capture_count = conn.execute('SELECT COUNT(*) FROM screen_captures WHERE group_name=?', (group,)).fetchone()[0]
    as_messages = [{'id': r['id'], 'sender': '未识别', 'ts': r['captured_at'], 'content': r['content']} for r in rows]
    keyword_counts = Counter()
    for row in rows:
        content = row['content'].casefold()
        for term in AI_TERMS:
            if term.casefold() in content:
                keyword_counts[term] += 1
    return {
        'group': group, 'captures': capture_count, 'lines': len(rows),
        'topics': topic_counts(as_messages),
        'keywords': [{'term': k, 'count': v} for k, v in keyword_counts.most_common()],
        'recent': rows[:100],
        'note': '统计单位是人工核对后的屏幕识别文本行，不等于消息数；同一画面重复采集会重复计数。',
    }


def screen_search(conn, group, keyword='', offset=0, limit=100):
    offset = max(int(offset), 0)
    limit = min(max(int(limit), 1), 200)
    clauses = ['c.group_name=?']
    values = [group]
    if keyword:
        clauses.append('l.content LIKE ? ESCAPE "\\"')
        values.append('%' + keyword.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%')
    where = ' AND '.join(clauses)
    base = ' FROM screen_lines l JOIN screen_captures c ON c.id=l.capture_id WHERE ' + where
    total = conn.execute('SELECT COUNT(*)' + base, values).fetchone()[0]
    rows = [dict(r) for r in conn.execute(
        'SELECT l.id,l.capture_id,l.line_number,l.content,c.captured_at' + base +
        ' ORDER BY l.id DESC LIMIT ? OFFSET ?', values + [limit, offset])]
    return {'lines': rows, 'total': total, 'offset': offset, 'limit': limit}


def list_alerts(conn, *, unread_only: bool = False, group: str = '', severity: str = '', limit: int = 100) -> dict:
    limit = min(max(int(limit), 1), 500)
    cond = []
    values = []
    if unread_only:
        cond.append('is_read=0')
    if group:
        cond.append('group_name=?')
        values.append(group)
    if severity:
        cond.append('severity=?')
        values.append(severity)
    where = 'WHERE ' + ' AND '.join(cond) if cond else ''
    rows = [dict(r) for r in conn.execute(
        f'SELECT * FROM alerts {where} ORDER BY id DESC LIMIT ?', values + [limit]
    )]
    unread_total = conn.execute('SELECT COUNT(*) FROM alerts WHERE is_read=0').fetchone()[0]
    return {'alerts': rows, 'unread_count': unread_total}


def mark_alerts_read(conn, alert_ids: list[int] | None = None) -> dict:
    with conn:
        if alert_ids:
            clean = [int(x) for x in alert_ids]
            placeholders = ','.join('?' for _ in clean)
            cur = conn.execute(f'UPDATE alerts SET is_read=1 WHERE id IN ({placeholders})', clean)
        else:
            cur = conn.execute('UPDATE alerts SET is_read=1 WHERE is_read=0')
    unread_total = conn.execute('SELECT COUNT(*) FROM alerts WHERE is_read=0').fetchone()[0]
    return {'updated': cur.rowcount, 'unread_count': unread_total}


def backup_database(conn, destination=None):
    """Create a verified SQLite online backup without overwriting prior files."""
    folder = Path(destination) if destination is not None else DATA_ROOT / 'backups'
    folder.mkdir(parents=True, exist_ok=True)
    name = 'wbot_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '_' + secrets.token_hex(3) + '.sqlite3'
    path = folder / name
    with path.open('xb'):
        pass
    copy = sqlite3.connect(str(path))
    try:
        conn.backup(copy)
        check = copy.execute('PRAGMA integrity_check').fetchone()[0]
        if check != 'ok':
            raise ValueError('备份完整性检查未通过：' + str(check))
    finally:
        copy.close()
    return {'path': str(path), 'integrity': 'ok'}
