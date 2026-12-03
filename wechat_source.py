"""Parent-side coordination for explicitly authorized local WeChat chat imports."""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
from pathlib import Path

from core import DATA_ROOT, app_resource_root, connect, get_chat_watermark
from reports import data_coverage
from wechat_ingest import ingest_wechat_rows

ROOT = app_resource_root()
TARGET_GROUP = os.environ.get('WBOT_GROUP', '').strip()


def get_authorized_chats() -> list[str]:
    """Return authorized chat names/IDs from WBOT_CHATS and legacy WBOT_GROUP."""
    items: list[str] = []
    raw_chats = os.environ.get('WBOT_CHATS', '').strip()
    if raw_chats:
        if raw_chats.startswith('['):
            try:
                loaded = json.loads(raw_chats)
                if isinstance(loaded, list):
                    items.extend(str(x).strip() for x in loaded if str(x).strip())
            except json.JSONDecodeError:
                pass
        else:
            for part in raw_chats.split(';;'):
                if part.strip():
                    items.append(part.strip())
    if TARGET_GROUP and TARGET_GROUP not in items:
        items.append(TARGET_GROUP)
    return list(dict.fromkeys(items))


def allow_any_chat() -> bool:
    return os.environ.get('WBOT_ALLOW_ANY_CHAT', '').strip() == '1'


def is_chat_authorized(chat_name: str) -> bool:
    clean = str(chat_name or '').strip()
    if not clean:
        return False
    return allow_any_chat() or (clean in get_authorized_chats())


@contextlib.contextmanager
def _sync_lock():
    """Keep two user-triggered readers from sharing the temporary workspace."""
    lock = DATA_ROOT / 'runtime' / 'wechat_sync.lock'
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open('a+b') as stream:
        if stream.tell() == 0:
            stream.write(b'0')
            stream.flush()
        stream.seek(0)
        if os.name == 'nt':
            import msvcrt
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError('已有微信同步正在运行，请等待结束') from exc
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError('已有微信同步正在运行，请等待结束') from exc
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _run_worker(payload_obj: dict) -> dict:
    temp_root = DATA_ROOT / 'runtime' / 'wechat_tmp'
    temp_root.mkdir(parents=True, exist_ok=True)
    if not temp_root.resolve().is_relative_to(DATA_ROOT):
        raise RuntimeError('临时目录超出指定数据目录')
    if any(p.is_dir() and p.name.startswith('session_') for p in temp_root.iterdir()):
        raise RuntimeError('发现上次未清理的临时目录，请先检查 runtime/wechat_tmp')
    env = os.environ.copy()
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    if getattr(sys, 'frozen', False):
        cmd = [sys.executable, '--mode', 'worker']
    else:
        py_exe = Path(sys.executable)
        if py_exe.name.lower() == 'pythonw.exe' and py_exe.with_name('python.exe').is_file():
            py_exe = py_exe.with_name('python.exe')
        cmd = [str(py_exe), '-B', str(ROOT / 'wechat_reader_worker.py')]
    try:
        process = subprocess.run(
            cmd,
            input=json.dumps(payload_obj, ensure_ascii=False).encode('utf-8'),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(ROOT), env=env,
            timeout=300, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('微信历史读取超时；请检查 runtime/wechat_tmp 是否有未清理的临时副本') from exc
    try:
        payload = json.loads(process.stdout.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError('读取进程未返回有效结果；请检查临时目录') from exc
    if process.returncode != 0 or not payload.get('ok'):
        raise RuntimeError(payload.get('error') or '微信历史读取失败')
    return payload['result']


def list_wechat_chats() -> dict:
    if not os.environ.get('WBOT_WECHAT_DIR', '').strip():
        raise ValueError('请先通过 --wechat-dir 指定微信本地数据目录')
    with _sync_lock():
        result = _run_worker({'action': 'list_chats'})
    return {
        'chats': result.get('chats', []),
        'self_info': result.get('self_info', {}),
        'source_shards': result.get('source_shards', 0),
        'wal_committed_frames': result.get('wal_committed_frames', 0),
        'note': '仅列出本机已有消息记录的微信会话元数据，未读取消息正文。',
    }


def sync_target_chat(chat, *, allow_any=None, conflict_policy='abort', incremental: bool = True):
    chat = (chat or '').strip()
    if not chat:
        raise ValueError('请指定要读取的会话名称或微信号/群 ID')
    authorized = get_authorized_chats()
    any_allowed = allow_any_chat() if allow_any is None else bool(allow_any)
    if not any_allowed:
        if not authorized:
            raise ValueError('请先通过 --chat 或 --group 指定有权读取的会话，或开启 --allow-all-chats')
        if chat not in authorized:
            raise ValueError('只能读取启动时明确授权的会话（可加 --allow-all-chats 或 --chat 指定）')
    if not os.environ.get('WBOT_WECHAT_DIR', '').strip():
        raise ValueError('请先通过 --wechat-dir 指定微信本地数据目录')
    with _sync_lock():
        return _sync_locked(chat, conflict_policy=conflict_policy, incremental=incremental)


def sync_target_group(group):
    """Backward-compatible wrapper for single-group sync."""
    return sync_target_chat(group)


def sync_batch_chats(chats: list[str], *, allow_any=None, conflict_policy='abort', incremental: bool = True) -> dict:
    """Sync multiple chats in one WeChat snapshot + single decryption pass."""
    clean_chats = list(dict.fromkeys(str(c or '').strip() for c in chats if str(c or '').strip()))
    if not clean_chats:
        raise ValueError('请至少指定一个要同步的会话')
    authorized = get_authorized_chats()
    any_allowed = allow_any_chat() if allow_any is None else bool(allow_any)
    if not any_allowed:
        for ch in clean_chats:
            if not authorized or ch not in authorized:
                raise ValueError(f'会话 {ch} 未获启动授权')
    if not os.environ.get('WBOT_WECHAT_DIR', '').strip():
        raise ValueError('请先通过 --wechat-dir 指定微信本地数据目录')

    db = connect()
    try:
        batch_req = [
            {'chat': ch, 'since_seq': get_chat_watermark(db, ch) if incremental else 0}
            for ch in clean_chats
        ]
    finally:
        db.close()

    with _sync_lock():
        res = _run_worker({'action': 'sync_batch', 'items': batch_req})

    db = connect()
    results = []
    try:
        for item in res.get('items', []):
            cname = item.get('chat', '')
            if not item.get('ok'):
                results.append({'chat': cname, 'ok': False, 'error': item.get('error', '读取失败')})
                continue
            chat_id = str(item.get('chat_id') or '').strip()
            rows = item.get('rows')
            if not chat_id or not isinstance(rows, list) or len(rows) != item.get('source_rows'):
                results.append({'chat': cname, 'ok': False, 'error': '读取结果数量或身份无法核对'})
                continue
            stored_name = cname if cname != chat_id else (item.get('display_name') or cname)
            counts = ingest_wechat_rows(
                db, stored_name, chat_id, rows,
                chat_type=item.get('chat_type'), conflict_policy=conflict_policy,
            )
            coverage = data_coverage(db, stored_name)
            results.append({
                'ok': True,
                'group': stored_name,
                'chat': stored_name,
                'chat_id': chat_id,
                'chat_type': counts.get('chat_type', 'group'),
                'source_rows': item['source_rows'],
                'since_seq': item.get('since_seq', 0),
                **counts,
                'coverage': coverage,
            })
    finally:
        db.close()
    return {
        'items': results,
        'source_shards': res.get('source_shards', 0),
        'wal_committed_frames': res.get('wal_committed_frames', 0),
    }


def _sync_locked(chat, *, conflict_policy='abort', incremental: bool = True):
    since_seq = 0
    if incremental:
        db_wm = connect()
        try:
            since_seq = get_chat_watermark(db_wm, chat)
        finally:
            db_wm.close()
    result = _run_worker({'action': 'sync_chat', 'chat': chat, 'since_seq': since_seq})
    chat_id = str(result.get('chat_id') or result.get('group_id') or '').strip()
    if not chat_id or (result.get('chat', result.get('group')) != chat):
        raise RuntimeError('读取结果的会话身份无法确认，未导入')
    rows = result.get('rows')
    if not isinstance(rows, list) or len(rows) != result.get('source_rows'):
        raise RuntimeError('读取结果数量无法核对，未导入')
    stored_name = chat if chat != chat_id else (result.get('display_name') or chat)
    db = connect()
    try:
        counts = ingest_wechat_rows(
            db, stored_name, chat_id, rows,
            chat_type=result.get('chat_type'), conflict_policy=conflict_policy,
        )
        coverage = data_coverage(db, stored_name)
    finally:
        db.close()
    return {
        'group': stored_name,
        'chat': stored_name,
        'chat_id': chat_id,
        'chat_type': counts.get('chat_type', result.get('chat_type', 'group')),
        'source_rows': result['source_rows'],
        'source_shards': result['source_shards'],
        'matched_shards': result['matched_shards'],
        'wal_committed_frames': result['wal_committed_frames'],
        'since_seq': since_seq,
        **counts,
        'coverage': coverage,
        'note': '只导入本机快照中的目标会话；未同步到本机的历史、媒体正文及无法解析的信息可能缺失。',
    }
