"""Industrial operations: structured JSONL logging, PII-redacted diagnostic bundle, backup rotation & DB recovery."""
from __future__ import annotations

import json
import os
import platform
import re
import sqlite3
import sys
import threading
import zipfile
from datetime import datetime
from pathlib import Path

from core import DATA_ROOT, DB_PATH, backup_database, connect, get_report_timezone

_LOG_LOCK = threading.Lock()
_MAX_LOG_BYTES = 5 * 1024 * 1024
_MAX_LOG_FILES = 5

_REDACT_PATTERNS = (
    (re.compile(r'\bwxid_[A-Za-z0-9_-]{4,}\b', re.IGNORECASE), '[REDACTED_WXID]'),
    (re.compile(r'\b\d{6,}@chatroom\b', re.IGNORECASE), '[REDACTED_CHATROOM]'),
    (re.compile(r'\b(?:sk|ghp|gho|ghu|npm|AIza|AKIA)[A-Za-z0-9_-]{8,}\b'), '[REDACTED_SECRET]'),
    (re.compile(r'Bearer\s+[A-Za-z0-9._-]{8,}', re.IGNORECASE), 'Bearer [REDACTED_TOKEN]'),
    (re.compile(r'\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b'), '[REDACTED_LAN_IP]'),
    (re.compile(r'[A-Za-z]:\\Users\\[^\\/\s"\']+', re.IGNORECASE), r'C:\Users\[REDACTED_USER]'),
)


def redact_text(text: str) -> str:
    """Scrub WeChat IDs, secrets, Bearer tokens, LAN IPs and OS usernames before exporting diagnostics."""
    out = str(text or '')
    for pattern, repl in _REDACT_PATTERNS:
        out = pattern.sub(lambda _m, r=repl: r, out)
    return out


def log_dir() -> Path:
    d = DATA_ROOT / 'runtime' / 'logs'
    d.mkdir(parents=True, exist_ok=True)
    return d


def log_path() -> Path:
    return log_dir() / 'wbot.jsonl'


def _rotate_logs_locked(path: Path) -> None:
    if not path.is_file():
        return
    try:
        if path.stat().st_size < _MAX_LOG_BYTES:
            return
    except OSError:
        return
    oldest = path.with_name(f'{path.name}.{_MAX_LOG_FILES}')
    if oldest.exists():
        try:
            oldest.unlink()
        except OSError:
            pass
    for idx in range(_MAX_LOG_FILES - 1, 0, -1):
        src = path.with_name(f'{path.name}.{idx}')
        dst = path.with_name(f'{path.name}.{idx + 1}')
        if src.exists():
            try:
                os.replace(src, dst)
            except OSError:
                pass
    try:
        os.replace(path, path.with_name(f'{path.name}.1'))
    except OSError:
        pass


def log_event(event: str, *, level: str = 'info', component: str = 'core', **fields) -> dict:
    """Append a structured, secret-redacted JSONL operational log record."""
    safe_fields = {}
    for k, v in fields.items():
        lk = str(k).lower()
        if any(s in lk for s in ('token', 'secret', 'password', 'api_key', 'authorization', 'cookie', 'content')):
            safe_fields[k] = '[REDACTED]'
        elif isinstance(v, str):
            safe_fields[k] = redact_text(v)[:400]
        elif isinstance(v, (int, float, bool)) or v is None:
            safe_fields[k] = v
        else:
            safe_fields[k] = redact_text(json.dumps(v, ensure_ascii=False, default=str))[:400]
    record = {
        'ts': datetime.now().astimezone().isoformat(timespec='seconds'),
        'level': str(level or 'info').lower(),
        'component': str(component or 'core'),
        'event': str(event),
        **safe_fields,
    }
    line = json.dumps(record, ensure_ascii=False) + '\n'
    with _LOG_LOCK:
        path = log_path()
        _rotate_logs_locked(path)
        try:
            with path.open('a', encoding='utf-8') as f:
                f.write(line)
        except OSError:
            pass
    return record


def read_recent_logs(limit: int = 100, *, level: str = '') -> list[dict]:
    """Read trailing structured operational logs (newest first)."""
    limit = min(max(int(limit), 1), 500)
    path = log_path()
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return []
    out = []
    want = str(level or '').strip().lower()
    for raw in reversed(lines):
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if want and str(obj.get('level', '')).lower() != want:
            continue
        out.append(obj)
        if len(out) >= limit:
            break
    return out


def rotate_backups(conn, *, keep: int = 7) -> dict:
    """Create a fresh online SQLite backup and prune old backup files beyond `keep`."""
    keep = min(max(int(keep), 1), 50)
    created = backup_database(conn)
    bdir = DATA_ROOT / 'backups'
    files = sorted(
        (p for p in bdir.glob('messages_*.sqlite3') if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    removed = []
    for old in files[keep:]:
        try:
            old.unlink()
            removed.append(old.name)
        except OSError:
            pass
    log_event('backup_rotated', component='ops', kept=min(len(files), keep), removed=len(removed))
    return {
        'created': created['path'],
        'kept': min(len(files), keep),
        'removed_count': len(removed),
        'backups': [{'name': p.name, 'size_bytes': p.stat().st_size} for p in files[:keep]],
    }


def list_backups() -> list[dict]:
    bdir = DATA_ROOT / 'backups'
    if not bdir.is_dir():
        return []
    files = sorted(
        (p for p in bdir.glob('messages_*.sqlite3') if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return [
        {
            'name': p.name,
            'size_bytes': p.stat().st_size,
            'mtime': datetime.fromtimestamp(p.stat().st_mtime).astimezone().isoformat(timespec='seconds'),
        }
        for p in files[:30]
    ]


def verify_and_recover_db(conn, *, rebuild_fts: bool = False) -> dict:
    """Run SQLite integrity check, WAL checkpoint, and optional FTS5 rebuild."""
    quick = [r[0] for r in conn.execute('PRAGMA quick_check').fetchall()]
    wal_ckpt = conn.execute('PRAGMA wal_checkpoint(PASSIVE)').fetchone()
    rebuilt = False
    if rebuild_fts:
        try:
            conn.execute("INSERT INTO messages_fts(messages_fts) VALUES('rebuild')")
            conn.commit()
            rebuilt = True
        except sqlite3.Error as exc:
            log_event('fts_rebuild_failed', level='error', component='ops', error=str(exc))
            raise
    summary = {
        'ok': quick == ['ok'],
        'quick_check': quick,
        'wal_checkpoint': tuple(wal_ckpt) if wal_ckpt else (),
        'fts_rebuilt': rebuilt,
        'db_size_bytes': DB_PATH.stat().st_size if DB_PATH.is_file() else 0,
    }
    log_event('db_verified', component='ops', ok=summary['ok'], fts_rebuilt=rebuilt)
    return summary


def export_diagnostic_bundle(*, out_dir: Path | None = None) -> dict:
    """Package redacted system, DB schema, doctor checks and operational logs into a support .zip."""
    from tray_app import run_doctor
    from plugins import list_connectors

    dest_dir = Path(out_dir) if out_dir else (DATA_ROOT / 'runtime' / 'diagnostics')
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    bundle_path = dest_dir / f'wbot_diagnostics_{stamp}.zip'

    doc = run_doctor()
    db_stats = {}
    db = connect()
    try:
        for tbl in ('messages', 'chats', 'action_items', 'alerts', 'sync_conflicts', 'briefings', 'media_jobs', 'message_embeddings', 'background_jobs'):
            try:
                db_stats[tbl] = db.execute(f'SELECT COUNT(*) FROM {tbl}').fetchone()[0]
            except sqlite3.Error:
                db_stats[tbl] = None
    finally:
        db.close()

    system_info = {
        'exported_at': datetime.now().astimezone().isoformat(timespec='seconds'),
        'platform': platform.platform(),
        'python_version': sys.version.split()[0],
        'frozen_exe': bool(getattr(sys, 'frozen', False)),
        'timezone': get_report_timezone(),
        'table_counts': db_stats,
        'connectors': list_connectors(),
    }

    recent_logs = read_recent_logs(limit=250)
    with zipfile.ZipFile(bundle_path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('system_info.json', redact_text(json.dumps(system_info, ensure_ascii=False, indent=2)))
        zf.writestr('doctor.json', redact_text(json.dumps(doc, ensure_ascii=False, indent=2)))
        zf.writestr('logs.jsonl', '\n'.join(redact_text(json.dumps(r, ensure_ascii=False)) for r in recent_logs))

    log_event('diagnostic_bundle_exported', component='ops', file=bundle_path.name)
    return {
        'path': str(bundle_path),
        'filename': bundle_path.name,
        'size_bytes': bundle_path.stat().st_size,
        'redacted': True,
        'included_files': ['system_info.json', 'doctor.json', 'logs.jsonl'],
    }
