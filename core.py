"""W-BOT Hub: offline, read-only chat & intelligence analytics core. Python 3.10+, stdlib only."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import secrets
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


def app_resource_root() -> Path:
    """Resolve bundled UI/vendor assets both from source checkout and PyInstaller frozen exe."""
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        return Path(sys._MEIPASS).resolve()
    return Path(__file__).resolve().parent


ROOT = app_resource_root()
APP_VERSION = '1.1.2'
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
_CJK_SPAN_RE = re.compile(r'[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]{2,}')
_WORD_RE = re.compile(r'[A-Za-z0-9_./:-]{2,}')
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


def tokenize_cjk_bigrams(text: str) -> str:
    """Produce space-separated ASCII/word tokens plus CJK character bigrams for FTS5."""
    if not text:
        return ''
    tokens: list[str] = []
    for m in _WORD_RE.finditer(text):
        tokens.append(m.group(0).lower())
    for m in _CJK_SPAN_RE.finditer(text):
        span = m.group(0)
        for i in range(len(span) - 1):
            tokens.append(span[i:i + 2])
    for ch in text:
        if '\u4e00' <= ch <= '\u9fff':
            tokens.append(ch)
    return ' '.join(tokens[:4000])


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
        cols = [r[1] for r in conn.execute("PRAGMA table_info(messages_fts)").fetchall()]
        trig_sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name='messages_au'").fetchone()
        has_unindexed_null = conn.execute(
            "SELECT 1 FROM messages WHERE fts_tokens IS NULL AND (content_status='provided_text' OR media_text IS NOT NULL) LIMIT 1"
        ).fetchone() is not None
        needs_recreate = (
            (bool(cols) and 'fts_tokens' not in cols)
            or (trig_sql is not None and 'COALESCE' in (trig_sql[0] or ''))
            or (bool(cols) and has_unindexed_null)
        )
        if needs_recreate:
            conn.executescript('''
            DROP TRIGGER IF EXISTS messages_ai;
            DROP TRIGGER IF EXISTS messages_ad;
            DROP TRIGGER IF EXISTS messages_au;
            DROP TABLE IF EXISTS messages_fts;
            ''')
        existed = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='messages_fts'"
        ).fetchone() is not None
        if not existed:
            # Backfill BEFORE creating triggers so FTS5 never tries to delete unindexed NULL/stale entries
            missing = conn.execute(
                "SELECT COUNT(*) FROM messages WHERE fts_tokens IS NULL AND (content_status='provided_text' OR media_text IS NOT NULL)"
            ).fetchone()[0]
            if missing and missing <= 200000:
                rows = conn.execute(
                    "SELECT id, content, content_status, media_text FROM messages WHERE fts_tokens IS NULL AND (content_status='provided_text' OR media_text IS NOT NULL)"
                ).fetchall()
                updates = []
                for r in rows:
                    parts = []
                    if r['content_status'] == 'provided_text' and r['content']:
                        parts.append(str(r['content']))
                    if r['media_text']:
                        parts.append(str(r['media_text']))
                    updates.append((tokenize_cjk_bigrams('\n'.join(parts)), r['id']))
                conn.executemany('UPDATE messages SET fts_tokens=? WHERE id=?', updates)
        conn.executescript('''
        CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
          content, fts_tokens, sender, group_name,
          content='messages', content_rowid='id',
          tokenize='unicode61'
        );
        CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
          INSERT INTO messages_fts(rowid, content, fts_tokens, sender, group_name)
          VALUES (new.id, new.content, new.fts_tokens, new.sender, new.group_name);
        END;
        CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
          INSERT INTO messages_fts(messages_fts, rowid, content, fts_tokens, sender, group_name)
          VALUES ('delete', old.id, old.content, old.fts_tokens, old.sender, old.group_name);
        END;
        CREATE TRIGGER IF NOT EXISTS messages_au AFTER UPDATE ON messages BEGIN
          INSERT INTO messages_fts(messages_fts, rowid, content, fts_tokens, sender, group_name)
          VALUES ('delete', old.id, old.content, old.fts_tokens, old.sender, old.group_name);
          INSERT INTO messages_fts(rowid, content, fts_tokens, sender, group_name)
          VALUES (new.id, new.content, new.fts_tokens, new.sender, new.group_name);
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
    PRAGMA temp_store=MEMORY;
    CREATE TABLE IF NOT EXISTS chats (
      chat_key TEXT PRIMARY KEY,
      display_name TEXT NOT NULL,
      chat_type TEXT NOT NULL DEFAULT 'group',
      alias_names TEXT NOT NULL DEFAULT '[]',
      last_sort_seq INTEGER NOT NULL DEFAULT 0,
      last_sync_at TEXT,
      updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS messages (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      digest TEXT UNIQUE NOT NULL,
      group_name TEXT NOT NULL,
      chat_key TEXT,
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
      source_content TEXT,
      media_meta TEXT,
      media_text TEXT,
      fts_tokens TEXT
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
      chat_key TEXT,
      chat_id TEXT,
      chat_type TEXT NOT NULL DEFAULT 'group',
      sender TEXT NOT NULL,
      sender_identity TEXT,
      raw_timestamp TEXT,
      content TEXT NOT NULL,
      kind TEXT NOT NULL,
      content_status TEXT NOT NULL,
      source_content TEXT,
      media_meta TEXT,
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
      reason TEXT NOT NULL,
      resolution TEXT NOT NULL DEFAULT 'open',
      resolved_at TEXT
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
      dedup_key TEXT,
      hit_count INTEGER NOT NULL DEFAULT 1,
      is_read INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX IF NOT EXISTS idx_alerts_read_id ON alerts(is_read, id DESC);
    CREATE TABLE IF NOT EXISTS action_items (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      message_id INTEGER UNIQUE,
      group_name TEXT NOT NULL,
      chat_key TEXT,
      chat_type TEXT NOT NULL DEFAULT 'group',
      sender TEXT NOT NULL,
      ts TEXT NOT NULL,
      category TEXT NOT NULL,
      categories TEXT NOT NULL DEFAULT '[]',
      title TEXT NOT NULL,
      content TEXT NOT NULL,
      urls TEXT NOT NULL DEFAULT '[]',
      paths TEXT NOT NULL DEFAULT '[]',
      status TEXT NOT NULL DEFAULT 'open',
      priority TEXT NOT NULL DEFAULT 'medium',
      note TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_action_items_status ON action_items(status, id DESC);
    CREATE TABLE IF NOT EXISTS media_jobs (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      message_id INTEGER UNIQUE NOT NULL,
      chat_key TEXT,
      media_type TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'pending',
      result_text TEXT,
      error TEXT,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS briefings (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      created_at TEXT NOT NULL,
      period TEXT NOT NULL,
      start_date TEXT NOT NULL,
      end_date TEXT NOT NULL,
      scope TEXT NOT NULL,
      model TEXT NOT NULL,
      summary TEXT NOT NULL,
      cited_ids TEXT NOT NULL DEFAULT '[]',
      unverified_ids TEXT NOT NULL DEFAULT '[]',
      stats_json TEXT NOT NULL DEFAULT '{}'
    );
    CREATE TABLE IF NOT EXISTS message_embeddings (
      message_id INTEGER PRIMARY KEY,
      model TEXT NOT NULL,
      dim INTEGER NOT NULL,
      vector BLOB NOT NULL,
      content_hash TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_embeddings_model ON message_embeddings(model);
    CREATE TABLE IF NOT EXISTS background_jobs (
      id TEXT PRIMARY KEY,
      job_type TEXT NOT NULL,
      title TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'queued',
      progress INTEGER NOT NULL DEFAULT 0,
      message TEXT NOT NULL DEFAULT '',
      params_json TEXT NOT NULL DEFAULT '{}',
      result_json TEXT,
      error TEXT,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_bg_jobs_status ON background_jobs(status, updated_at DESC);
    ''')

    columns = {row[1] for row in conn.execute('PRAGMA table_info(messages)')}
    for name, definition in [
        ('chat_key', 'TEXT'),
        ('chat_id', 'TEXT'),
        ('chat_type', "TEXT NOT NULL DEFAULT 'group'"),
        ('original_timestamp', 'TEXT'),
        ('timestamp_basis', "TEXT NOT NULL DEFAULT 'legacy_unknown'"),
        ('source_identity', 'TEXT'),
        ('sender_identity', 'TEXT'),
        ('content_status', "TEXT NOT NULL DEFAULT 'provided_text'"),
        ('source_content', 'TEXT'),
        ('media_meta', 'TEXT'),
        ('media_text', 'TEXT'),
        ('fts_tokens', 'TEXT'),
    ]:
        if name not in columns:
            try:
                conn.execute(f'ALTER TABLE messages ADD COLUMN {name} {definition}')
            except sqlite3.OperationalError as exc:
                if 'duplicate column name' not in str(exc).lower():
                    raise

    undated_columns = {row[1] for row in conn.execute('PRAGMA table_info(undated_messages)')}
    for name, definition in [
        ('chat_key', 'TEXT'),
        ('chat_id', 'TEXT'),
        ('chat_type', "TEXT NOT NULL DEFAULT 'group'"),
        ('sender_identity', 'TEXT'),
        ('source_content', 'TEXT'),
        ('media_meta', 'TEXT'),
    ]:
        if name not in undated_columns:
            try:
                conn.execute(f'ALTER TABLE undated_messages ADD COLUMN {name} {definition}')
            except sqlite3.OperationalError as exc:
                if 'duplicate column name' not in str(exc).lower():
                    raise

    chats_columns = {row[1] for row in conn.execute('PRAGMA table_info(chats)')}
    for name, definition in [
        ('last_sort_seq', 'INTEGER NOT NULL DEFAULT 0'),
        ('last_sync_at', 'TEXT'),
    ]:
        if name not in chats_columns:
            try:
                conn.execute(f'ALTER TABLE chats ADD COLUMN {name} {definition}')
            except sqlite3.OperationalError as exc:
                if 'duplicate column name' not in str(exc).lower():
                    raise

    conflict_columns = {row[1] for row in conn.execute('PRAGMA table_info(sync_conflicts)')}
    for name, definition in [('resolution', "TEXT NOT NULL DEFAULT 'open'"), ('resolved_at', 'TEXT')]:
        if name not in conflict_columns:
            try:
                conn.execute(f'ALTER TABLE sync_conflicts ADD COLUMN {name} {definition}')
            except sqlite3.OperationalError as exc:
                if 'duplicate column name' not in str(exc).lower():
                    raise

    alert_columns = {row[1] for row in conn.execute('PRAGMA table_info(alerts)')}
    for name, definition in [('dedup_key', 'TEXT'), ('hit_count', 'INTEGER NOT NULL DEFAULT 1')]:
        if name not in alert_columns:
            try:
                conn.execute(f'ALTER TABLE alerts ADD COLUMN {name} {definition}')
            except sqlite3.OperationalError as exc:
                if 'duplicate column name' not in str(exc).lower():
                    raise

    conn.execute('CREATE INDEX IF NOT EXISTS idx_message_chat_id ON messages(chat_id,ts)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_message_chat_key ON messages(chat_key,ts)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_message_chat_type ON messages(chat_type,group_name,ts)')
    conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_message_source_identity ON messages(source_identity) WHERE source_identity IS NOT NULL')
    conn.execute("UPDATE messages SET chat_key = COALESCE(NULLIF(chat_id,''), group_name) WHERE chat_key IS NULL")
    _ensure_fts5(conn)
    return conn


def upsert_chat_meta(conn, chat_key: str, display_name: str, chat_type: str, *, last_sort_seq: int | None = None, synced: bool = False) -> None:
    now = datetime.now().astimezone().isoformat(timespec='seconds')
    existing = conn.execute('SELECT display_name, alias_names, last_sort_seq, last_sync_at FROM chats WHERE chat_key=?', (chat_key,)).fetchone()
    if existing:
        aliases = []
        try:
            aliases = json.loads(existing['alias_names'] or '[]')
        except json.JSONDecodeError:
            aliases = []
        if existing['display_name'] != display_name and existing['display_name'] not in aliases:
            aliases.append(existing['display_name'])
        new_seq = max(int(existing['last_sort_seq'] or 0), int(last_sort_seq or 0)) if last_sort_seq is not None else int(existing['last_sort_seq'] or 0)
        sync_ts = now if synced else existing['last_sync_at']
        conn.execute(
            'UPDATE chats SET display_name=?, chat_type=?, alias_names=?, last_sort_seq=?, last_sync_at=?, updated_at=? WHERE chat_key=?',
            (display_name, chat_type, json.dumps(aliases[-10:], ensure_ascii=False), new_seq, sync_ts, now, chat_key),
        )
    else:
        conn.execute(
            'INSERT INTO chats(chat_key, display_name, chat_type, alias_names, last_sort_seq, last_sync_at, updated_at) VALUES (?,?,?,?,?,?,?)',
            (chat_key, display_name, chat_type, '[]', int(last_sort_seq or 0), now if synced else None, now),
        )


def get_chat_watermark(conn, chat_key_or_name: str) -> int:
    row = conn.execute(
        'SELECT last_sort_seq FROM chats WHERE chat_key=? OR display_name=? ORDER BY last_sort_seq DESC LIMIT 1',
        (chat_key_or_name, chat_key_or_name),
    ).fetchone()
    return int(row['last_sort_seq']) if row and row['last_sort_seq'] else 0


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
            chat_key = pick(row, ['chat_key']) or chat_id or group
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
                'source_content': source_content, 'group_name': group, 'chat_key': chat_key,
                'chat_id': chat_id, 'chat_type': chat_type, 'kind': kind,
                'media_meta': row.get('media_meta') if isinstance(row.get('media_meta'), str) else None,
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
    seen_chats: dict[str, tuple[str, str]] = {}
    new_rows: list[dict] = []
    with conn:
        for rec in parsed:
            raw = json.dumps([rec['group_name'], rec['sender'], rec['ts'], rec['content'], rec['kind']], ensure_ascii=False)
            digest = hashlib.sha256(raw.encode('utf-8')).hexdigest()
            fts_tok = tokenize_cjk_bigrams(rec['content']) if rec['content_status'] == 'provided_text' else ''
            cur = conn.execute(
                'INSERT OR IGNORE INTO messages(digest,group_name,chat_key,chat_id,chat_type,sender,ts,content,kind,imported_at,source,original_timestamp,timestamp_basis,content_status,source_content,media_meta,fts_tokens) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (digest, rec['group_name'], rec['chat_key'], rec['chat_id'], rec['chat_type'],
                 rec['sender'], rec['ts'], rec['content'], rec['kind'], imported_at, filename[:255],
                 rec['original_timestamp'], rec['timestamp_basis'], rec['content_status'],
                 rec['source_content'], rec['media_meta'], fts_tok),
            )
            if cur.rowcount:
                added += cur.rowcount
                seen_chats[rec['chat_key']] = (rec['group_name'], rec['chat_type'])
                new_rows.append({
                    'id': cur.lastrowid,
                    'group_name': rec['group_name'],
                    'chat_key': rec['chat_key'],
                    'chat_type': rec['chat_type'],
                    'sender': rec['sender'],
                    'ts': rec['ts'],
                    'content': rec['content'],
                    'content_status': rec['content_status'],
                })
        for ck, (gname, ctype) in seen_chats.items():
            upsert_chat_meta(conn, ck, gname, ctype, synced=False)
        if new_rows:
            sync_action_items_for_rows(conn, new_rows)
    return {'parsed': len(parsed), 'added': added, 'duplicates': len(parsed) - added, 'invalid': len(errors), 'errors': errors[:8]}


def groups(conn, chat_type=''):
    cond = []
    values = []
    if chat_type:
        cond.append('m.chat_type=?')
        values.append(chat_type)
    where = 'WHERE ' + ' AND '.join(cond) if cond else ''
    sql = (
        'SELECT COALESCE(MAX(c.display_name), m.group_name) as name, '
        'COALESCE(m.chat_key, m.group_name) as chat_key, '
        'MAX(m.chat_id) as chat_id, MAX(m.chat_type) as chat_type, '
        'MAX(COALESCE(c.last_sort_seq, 0)) as last_sort_seq, '
        'COUNT(*) as count, COUNT(DISTINCT m.sender) as members, '
        'MIN(m.ts) as from_time, MAX(m.ts) as to_time '
        f'FROM messages m LEFT JOIN chats c ON c.chat_key = m.chat_key {where} '
        'GROUP BY COALESCE(m.chat_key, m.group_name) ORDER BY count DESC'
    )
    return [dict(row) for row in conn.execute(sql, values)]


def _build_query_clauses(group='', day='', member='', keyword='', start='', end='', chat_type='', kind='', *, chat_key=''):
    cond = []
    values = []
    if chat_key:
        cond.append('(chat_key=? OR group_name=?)')
        values.extend([chat_key, chat_key])
    elif group:
        cond.append('(group_name=? OR chat_key=?)')
        values.extend([group, group])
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
            cond.append("(content LIKE ? ESCAPE '\\' OR COALESCE(media_text,'') LIKE ? ESCAPE '\\')")
            values.extend(['%' + escaped + '%', '%' + escaped + '%'])
    return cond, values


def _query(conn, group='', day='', member='', keyword='', limit=10000, offset=0,
           *, start='', end='', chat_type='', kind='', chat_key=''):
    cond, values = _build_query_clauses(group, day, member, keyword, start, end, chat_type, kind, chat_key=chat_key)
    where = 'WHERE ' + ' AND '.join(cond) if cond else ''
    sql = (
        'SELECT id,group_name,chat_key,chat_id,chat_type,sender,sender_identity,ts,content,'
        'source_content,kind,source,original_timestamp,timestamp_basis,content_status,media_meta,media_text '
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
        txt = (msg['content'] or '').lower()
        for topic, words in topics.items():
            if any(w.lower() in txt for w in words):
                c[topic] += 1
                if len(examples[topic]) < 3:
                    examples[topic].append({
                        'id': msg['id'], 'sender': msg['sender'],
                        'ts': msg['ts'], 'content': (msg['content'] or '')[:180],
                    })
    return [{'topic': k, 'count': v, 'examples': examples[k]} for k, v in c.most_common()]


def stats(conn, group='', chat_type='', *, chat_key=''):
    """SQL-pushed aggregate statistics, avoiding loading full rows into Python."""
    cond, values = _build_query_clauses(group, '', '', '', '', '', chat_type, '', chat_key=chat_key)
    where = 'WHERE ' + ' AND '.join(cond) if cond else ''
    agg = conn.execute(
        'SELECT COUNT(*) AS total, COUNT(DISTINCT sender) AS members, '
        f'MIN(ts) AS min_ts, MAX(ts) AS max_ts FROM messages {where}',
        values,
    ).fetchone()
    total = int(agg['total'] or 0)
    ranking = [
        {
            'name': r['sender'],
            'count': r['cnt'],
            'share': round(r['cnt'] / total * 100, 2) if total else 0,
            'days': r['active_days'],
        }
        for r in conn.execute(
            'SELECT sender, COUNT(*) AS cnt, COUNT(DISTINCT substr(ts,1,10)) AS active_days '
            f'FROM messages {where} GROUP BY sender ORDER BY cnt DESC, sender ASC',
            values,
        )
    ]
    daily = [
        {'day': r['day'], 'count': r['cnt']}
        for r in conn.execute(
            f'SELECT substr(ts,1,10) AS day, COUNT(*) AS cnt FROM messages {where} GROUP BY substr(ts,1,10) ORDER BY day ASC',
            values,
        )
    ]
    kinds = {
        r['kind']: r['cnt']
        for r in conn.execute(f'SELECT kind, COUNT(*) AS cnt FROM messages {where} GROUP BY kind', values)
    }
    text_cond = list(cond) + ["content_status='provided_text'"]
    text_where = 'WHERE ' + ' AND '.join(text_cond)
    topics_dict = load_topics()
    topics_lower = {k: [w.lower() for w in v] for k, v in topics_dict.items()}
    tc = Counter()
    examples = defaultdict(list)
    cursor = conn.execute(
        f'SELECT id, sender, ts, content FROM messages {text_where} ORDER BY ts ASC, id ASC',
        values,
    )
    while True:
        chunk = cursor.fetchmany(2000)
        if not chunk:
            break
        for row in chunk:
            txt = (row['content'] or '').lower()
            for tname, words in topics_lower.items():
                if any(w in txt for w in words):
                    tc[tname] += 1
                    if len(examples[tname]) < 3:
                        examples[tname].append({
                            'id': row['id'], 'sender': row['sender'],
                            'ts': row['ts'], 'content': (row['content'] or '')[:180],
                        })
    topics = [{'topic': k, 'count': v, 'examples': examples[k]} for k, v in tc.most_common()]
    return {
        'total': total, 'members': int(agg['members'] or 0),
        'from': agg['min_ts'], 'to': agg['max_ts'],
        'ranking': ranking, 'daily': daily,
        'topics': topics, 'kinds': kinds, 'truncated': False,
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
    cond, values = _build_query_clauses(group)
    where = 'WHERE ' + ' AND '.join(cond) if cond else ''
    total_all = conn.execute(f'SELECT COUNT(*) FROM messages {where}', values).fetchone()[0]
    msgs = _query(conn, group, member=member, limit=None)
    c = Counter(m['ts'][:10] for m in msgs)
    return {
        'member': member, 'group': group, 'count': len(msgs),
        'share': round(100 * len(msgs) / total_all, 2) if total_all else 0,
        'active_days': len(c), 'daily': [{'day': k, 'count': v} for k, v in sorted(c.items())],
        'topics': topic_counts(msgs),
        'recent': [{'id': m['id'], 'ts': m['ts'], 'content': m['content'][:220]} for m in msgs[-8:]][::-1],
        'method': '仅描述可核验的聊天行为，不推断成员性格、心理或身份。',
    }


def _build_fts_query(keyword: str) -> str:
    tokens: list[str] = []
    for raw in str(keyword).strip().split():
        for m in _WORD_RE.finditer(raw):
            tok = m.group(0).replace('"', '')
            if tok:
                tokens.append(f'"{tok}"')
        for m in _CJK_SPAN_RE.finditer(raw):
            span = m.group(0)
            for i in range(len(span) - 1):
                tokens.append(f'"{span[i:i + 2]}"')
        if len(raw) == 1 and '\u4e00' <= raw <= '\u9fff':
            tokens.append(f'"{raw}"')
    if not tokens:
        return ''
    # Scope MATCH strictly to the fts_tokens column for fast index lookup
    joined = ' AND '.join(dict.fromkeys(tokens))
    return f'fts_tokens:({joined})'


def search(conn, group='', keyword='', member='', day='', limit=100, offset=0,
           *, start='', end='', chat_type='', kind='', regex=False, newest_first=False, mode='auto'):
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
            'SELECT id,group_name,chat_key,chat_id,chat_type,sender,sender_identity,ts,content,'
            'source_content,kind,source,original_timestamp,timestamp_basis,content_status,media_meta,media_text '
            'FROM messages ' + where + ' ' + order
        )
        matched = [dict(r) for r in conn.execute(sql, values) if pattern.search((r['content'] or '') + '\n' + (r['media_text'] or ''))]
        total = len(matched)
        rows = matched[offset:offset + limit]
        return {'messages': rows, 'total': total, 'limit': limit, 'offset': offset,
                'has_more': offset + len(rows) < total, 'mode': 'regex'}

    fts_query = _build_fts_query(keyword) if (keyword and mode in ('auto', 'fts') and _supports_fts5(conn)) else ''
    if fts_query:
        cond, values = _build_query_clauses(group, day, member, '', start, end, chat_type, kind)
        m_cond = ['m.' + c if not c.startswith('(') else c.replace('chat_key=?', 'm.chat_key=?').replace('group_name=?', 'm.group_name=?') for c in cond]
        m_cond.append('messages_fts MATCH ?')
        values_fts = list(values) + [fts_query]
        where = 'WHERE ' + ' AND '.join(m_cond)
        try:
            # Fetch bounded candidates from FTS5 first without forcing full-corpus sort/join
            if not cond:
                total = conn.execute('SELECT COUNT(*) FROM messages_fts WHERE messages_fts MATCH ?', (fts_query,)).fetchone()[0]
                if total > 0 or mode == 'fts':
                    sub_sql = (
                        'SELECT rowid FROM messages_fts WHERE messages_fts MATCH ? '
                        + ('ORDER BY rowid DESC ' if newest_first else ('ORDER BY rank ' if total <= 3000 else 'ORDER BY rowid ASC '))
                        + 'LIMIT ? OFFSET ?'
                    )
                    rids = [r[0] for r in conn.execute(sub_sql, (fts_query, limit, offset))]
                    if rids:
                        ph = ','.join('?' for _ in rids)
                        rows_map = {
                            r['id']: dict(r)
                            for r in conn.execute(
                                'SELECT id,group_name,chat_key,chat_id,chat_type,sender,sender_identity,'
                                'ts,content,source_content,kind,source,original_timestamp,timestamp_basis,'
                                f'content_status,media_meta,media_text FROM messages WHERE id IN ({ph})',
                                rids,
                            )
                        }
                        rows = [rows_map[rid] for rid in rids if rid in rows_map]
                    else:
                        rows = []
                    return {'messages': rows, 'total': total, 'limit': limit, 'offset': offset,
                            'has_more': offset + len(rows) < total, 'mode': 'fts5'}
            else:
                # Filter by chat/date first if FTS matches are broad, or FTS join with LIMIT
                total = conn.execute(
                    'SELECT COUNT(*) FROM messages m WHERE m.id IN (SELECT rowid FROM messages_fts WHERE messages_fts MATCH ?) AND '
                    + ' AND '.join(c.replace('chat_key=?', 'm.chat_key=?').replace('group_name=?', 'm.group_name=?') for c in cond),
                    [fts_query] + list(values),
                ).fetchone()[0]
                if total > 0 or mode == 'fts':
                    order = 'ORDER BY m.ts DESC, m.id DESC' if newest_first else 'ORDER BY m.ts ASC, m.id ASC'
                    sql = (
                        'SELECT m.id,m.group_name,m.chat_key,m.chat_id,m.chat_type,m.sender,m.sender_identity,'
                        'm.ts,m.content,m.source_content,m.kind,m.source,m.original_timestamp,m.timestamp_basis,'
                        'm.content_status,m.media_meta,m.media_text '
                        'FROM messages m WHERE m.id IN (SELECT rowid FROM messages_fts WHERE messages_fts MATCH ?) AND '
                        + ' AND '.join(c.replace('chat_key=?', 'm.chat_key=?').replace('group_name=?', 'm.group_name=?') for c in cond)
                        + f' {order} LIMIT ? OFFSET ?'
                    )
                    rows = [dict(r) for r in conn.execute(sql, [fts_query] + list(values) + [limit, offset])]
                    return {'messages': rows, 'total': total, 'limit': limit, 'offset': offset,
                            'has_more': offset + len(rows) < total, 'mode': 'fts5'}
        except sqlite3.Error:
            pass

    cond, values = _build_query_clauses(group, day, member, keyword, start, end, chat_type, kind)
    where = 'WHERE ' + ' AND '.join(cond) if cond else ''
    total = conn.execute('SELECT COUNT(*) FROM messages ' + where, values).fetchone()[0]
    order = 'ORDER BY ts DESC,id DESC' if newest_first else 'ORDER BY ts ASC,id ASC'
    sql = (
        'SELECT id,group_name,chat_key,chat_id,chat_type,sender,sender_identity,ts,content,'
        'source_content,kind,source,original_timestamp,timestamp_basis,content_status,media_meta,media_text '
        'FROM messages ' + where + ' ' + order + ' LIMIT ? OFFSET ?'
    )
    rows = [dict(r) for r in conn.execute(sql, values + [limit, offset])]
    return {'messages': rows, 'total': total, 'limit': limit, 'offset': offset,
            'has_more': offset + len(rows) < total, 'mode': 'like'}


def get_chat_context(conn, message_id, before=5, after=5):
    try:
        mid = int(message_id)
    except (TypeError, ValueError) as exc:
        raise ValueError('message_id 必须是整数') from exc
    before = min(max(int(before), 0), 50)
    after = min(max(int(after), 0), 50)
    target = conn.execute(
        'SELECT id,group_name,chat_key,chat_id,chat_type,sender,sender_identity,ts,content,kind,content_status,media_meta,media_text '
        'FROM messages WHERE id=?', (mid,),
    ).fetchone()
    if not target:
        raise ValueError(f'未找到消息 #{mid}')
    key_col = 'chat_key' if target['chat_key'] else 'group_name'
    key_val = target['chat_key'] or target['group_name']
    prev_rows = [dict(r) for r in conn.execute(
        f'SELECT id,group_name,chat_key,chat_id,chat_type,sender,ts,content,kind,content_status '
        f'FROM messages WHERE {key_col}=? AND (ts<? OR (ts=? AND id<?)) '
        'ORDER BY ts DESC, id DESC LIMIT ?',
        (key_val, target['ts'], target['ts'], target['id'], before),
    )][::-1]
    next_rows = [dict(r) for r in conn.execute(
        f'SELECT id,group_name,chat_key,chat_id,chat_type,sender,ts,content,kind,content_status '
        f'FROM messages WHERE {key_col}=? AND (ts>? OR (ts=? AND id>?)) '
        'ORDER BY ts ASC, id ASC LIMIT ?',
        (key_val, target['ts'], target['ts'], target['id'], after),
    )]
    return {'target': dict(target), 'before': prev_rows, 'after': next_rows}


def classify_action_row(content: str) -> tuple[list[str], list[str], list[str]]:
    text = content or ''
    lower = text.lower()
    cats: list[str] = []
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
    return cats, urls[:5], paths[:5]


def sync_action_items_for_rows(conn, rows: list[dict]) -> int:
    """Persist detected action items idempotently without overwriting user edits."""
    now = datetime.now().astimezone().isoformat(timespec='seconds')
    inserted = 0
    for row in rows:
        if row.get('content_status', 'provided_text') != 'provided_text':
            continue
        msg_id = row.get('id')
        if msg_id is None:
            continue
        cats, urls, paths = classify_action_row(row.get('content') or '')
        if not cats:
            continue
        primary_cat = cats[0]
        priority = 'high' if 'bug' in cats else ('medium' if 'todo' in cats else 'info')
        summary = str(row.get('content') or '').replace('\r', ' ').replace('\n', ' ')[:180]
        cur = conn.execute(
            'INSERT OR IGNORE INTO action_items(message_id,group_name,chat_key,chat_type,sender,ts,category,categories,title,content,urls,paths,status,priority,note,created_at,updated_at) '
            'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (
                int(msg_id), str(row.get('group_name') or ''), row.get('chat_key') or str(row.get('group_name') or ''),
                str(row.get('chat_type') or 'group'), str(row.get('sender') or ''), str(row.get('ts') or ''),
                primary_cat, json.dumps(cats, ensure_ascii=False), summary, str(row.get('content') or ''),
                json.dumps(urls, ensure_ascii=False), json.dumps(paths, ensure_ascii=False),
                'open', priority, '', now, now,
            ),
        )
        inserted += cur.rowcount
    return inserted


def manage_action_items(
    conn,
    *,
    group: str = '',
    chat_type: str = '',
    category: str = '',
    status: str = '',
    keyword: str = '',
    limit: int = 100,
) -> dict:
    limit = min(max(int(limit), 1), 500)
    # Backfill if action_items is empty while messages has content
    existing_cnt = conn.execute('SELECT COUNT(*) FROM action_items').fetchone()[0]
    if existing_cnt == 0:
        msg_rows = [dict(r) for r in conn.execute(
            "SELECT id,group_name,chat_key,chat_type,sender,ts,content,content_status FROM messages WHERE content_status='provided_text' ORDER BY id DESC LIMIT 5000"
        )]
        if msg_rows:
            with conn:
                sync_action_items_for_rows(conn, msg_rows)

    cond = []
    values = []
    if group:
        cond.append('(group_name=? OR chat_key=?)')
        values.extend([group, group])
    if chat_type:
        cond.append('chat_type=?')
        values.append(chat_type)
    if category:
        cond.append('categories LIKE ?')
        values.append(f'%"{category}"%')
    if status:
        cond.append('status=?')
        values.append(status)
    if keyword:
        esc_kw = keyword.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        cond.append("(content LIKE ? ESCAPE '\\' OR title LIKE ? ESCAPE '\\' OR note LIKE ? ESCAPE '\\')")
        values.extend(['%' + esc_kw + '%'] * 3)
    where = 'WHERE ' + ' AND '.join(cond) if cond else ''
    rows = [dict(r) for r in conn.execute(f'SELECT * FROM action_items {where} ORDER BY ts DESC, id DESC LIMIT ?', values + [limit])]
    for r in rows:
        for field in ('categories', 'urls', 'paths'):
            try:
                r[field] = json.loads(r[field] or '[]')
            except json.JSONDecodeError:
                r[field] = []
    status_counts = {
        r['status']: r['cnt']
        for r in conn.execute('SELECT status, COUNT(*) AS cnt FROM action_items GROUP BY status')
    }
    return {'items': rows, 'status_counts': status_counts}


def update_action_item(conn, item_id: int, *, status: str | None = None, priority: str | None = None, note: str | None = None, title: str | None = None) -> dict:
    item_id = int(item_id)
    row = conn.execute('SELECT * FROM action_items WHERE id=?', (item_id,)).fetchone()
    if not row:
        raise ValueError(f'未找到行动条目 #{item_id}')
    updates = []
    values = []
    if status is not None:
        if status not in ('open', 'in_progress', 'done', 'ignored'):
            raise ValueError('状态必须是 open、in_progress、done 或 ignored')
        updates.append('status=?')
        values.append(status)
    if priority is not None:
        if priority not in ('high', 'medium', 'info'):
            raise ValueError('优先级必须是 high、medium 或 info')
        updates.append('priority=?')
        values.append(priority)
    if note is not None:
        updates.append('note=?')
        values.append(str(note)[:2000])
    if title is not None and str(title).strip():
        updates.append('title=?')
        values.append(str(title).strip()[:300])
    if not updates:
        raise ValueError('未提供要更新的字段')
    updates.append('updated_at=?')
    values.append(datetime.now().astimezone().isoformat(timespec='seconds'))
    values.append(item_id)
    with conn:
        conn.execute(f"UPDATE action_items SET {', '.join(updates)} WHERE id=?", values)
    updated = dict(conn.execute('SELECT * FROM action_items WHERE id=?', (item_id,)).fetchone())
    for field in ('categories', 'urls', 'paths'):
        try:
            updated[field] = json.loads(updated[field] or '[]')
        except json.JSONDecodeError:
            updated[field] = []
    return updated


def create_manual_action_item(conn, *, title: str, category: str = 'todo', priority: str = 'medium', group: str = '个人待办', note: str = '') -> dict:
    title = str(title or '').strip()
    if not title:
        raise ValueError('标题不能为空')
    if category not in ('bug', 'todo', 'idea', 'link', 'code'):
        category = 'todo'
    if priority not in ('high', 'medium', 'info'):
        priority = 'medium'
    now = datetime.now().astimezone().isoformat(timespec='seconds')
    ts = datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S')
    with conn:
        cur = conn.execute(
            'INSERT INTO action_items(message_id,group_name,chat_key,chat_type,sender,ts,category,categories,title,content,urls,paths,status,priority,note,created_at,updated_at) '
            'VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (group, group, 'self', '本地用户', ts, category, json.dumps([category]), title[:300], title, '[]', '[]', 'open', priority, note[:2000], now, now),
        )
        new_id = cur.lastrowid
    row = dict(conn.execute('SELECT * FROM action_items WHERE id=?', (new_id,)).fetchone())
    for field in ('categories', 'urls', 'paths'):
        row[field] = json.loads(row[field] or '[]')
    return row


def extract_action_items(conn, group='', *, chat_type='', start='', end='', category='', keyword='', limit=100):
    limit = min(max(int(limit), 1), 500)
    cond, values = _build_query_clauses(group, '', '', keyword, start, end, chat_type, '')
    cond.append("content_status='provided_text'")
    where = 'WHERE ' + ' AND '.join(cond)
    rows = conn.execute(
        'SELECT id,group_name,chat_key,chat_id,chat_type,sender,ts,content,kind '
        f'FROM messages {where} ORDER BY ts DESC, id DESC',
        values,
    )
    counts = Counter()
    items = []
    for row in rows:
        text = row['content'] or ''
        cats, urls, paths = classify_action_row(text)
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
                'chat_key': row['chat_key'],
                'chat_id': row['chat_id'],
                'chat_type': row['chat_type'],
                'sender': row['sender'],
                'ts': row['ts'],
                'categories': cats,
                'summary': text.replace('\n', ' ')[:180],
                'content': text,
                'urls': urls,
                'paths': paths,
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
        'schema_version': 3,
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


def list_conflicts(conn, *, resolution: str = '', limit: int = 100) -> dict:
    limit = min(max(int(limit), 1), 500)
    cond = []
    values = []
    if resolution:
        cond.append('resolution=?')
        values.append(resolution)
    where = 'WHERE ' + ' AND '.join(cond) if cond else ''
    rows = [dict(r) for r in conn.execute(
        f'SELECT * FROM sync_conflicts {where} ORDER BY id DESC LIMIT ?', values + [limit]
    )]
    open_cnt = conn.execute("SELECT COUNT(*) FROM sync_conflicts WHERE resolution='open'").fetchone()[0]
    return {'conflicts': rows, 'open_count': open_cnt}


def resolve_conflict(conn, conflict_id: int, action: str) -> dict:
    """Resolve an open sync conflict: keep_old | accept_new | ignore."""
    if action not in ('keep_old', 'accept_new', 'ignore'):
        raise ValueError('处理方式必须是 keep_old、accept_new 或 ignore')
    cid = int(conflict_id)
    row = conn.execute('SELECT * FROM sync_conflicts WHERE id=?', (cid,)).fetchone()
    if not row:
        raise ValueError(f'未找到冲突记录 #{cid}')
    now = datetime.now().astimezone().isoformat(timespec='seconds')
    with conn:
        if action == 'accept_new':
            fts = tokenize_cjk_bigrams(row['new_content'] or '')
            conn.execute(
                'UPDATE messages SET ts=?, content=?, kind=?, fts_tokens=? WHERE source_identity=?',
                (row['new_ts'], row['new_content'], row['new_kind'], fts, row['source_identity']),
            )
        conn.execute(
            'UPDATE sync_conflicts SET resolution=?, resolved_at=? WHERE id=?',
            (action, now, cid),
        )
    return {'id': cid, 'resolution': action, 'resolved_at': now}


def backup_database(conn, destination=None, *, keep_last: int = 20):
    """Create a verified SQLite online backup and prune older backups beyond keep_last."""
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
    if keep_last and keep_last > 0:
        all_backups = sorted(folder.glob('wbot_*.sqlite3'), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in all_backups[keep_last:]:
            try:
                old.unlink()
            except OSError:
                pass
    return {'path': str(path), 'integrity': 'ok'}
