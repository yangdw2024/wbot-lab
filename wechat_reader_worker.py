"""Local, read-only WeChat snapshot worker. Output is consumed only by parent."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import traceback
import types
from pathlib import Path

import wechat_crypto_guard as crypto_guard
from core import DATA_ROOT, app_resource_root
from wechat_snapshot import SnapshotError, discover_account, find_weixin_pids, snapshot_account
from wal_guard import WalError

ROOT = app_resource_root()
VENDOR = ROOT / 'vendor' / 'wechat_db_source' / 'db.py'
VENDOR_SHA256 = 'e67f961e006f8b1333bfdd54d0709d03060a0b8035852aba41d68b2c827970bd'
DEFAULT_SOURCE = os.environ.get('WBOT_WECHAT_DIR', '').strip()
STAGE = '初始化'


class ReadError(RuntimeError):
    pass


class QuietLogger:
    def __init__(self):
        self.warnings = 0

    def debug(self, *args, **kwargs): pass
    def info(self, *args, **kwargs): pass
    def warning(self, *args, **kwargs): self.warnings += 1
    def error(self, *args, **kwargs): self.warnings += 1
    def critical(self, *args, **kwargs): self.warnings += 1


def _offline_guard(event, args):
    if event.startswith('socket.'):
        raise PermissionError('历史读取工作进程不允许网络访问')


def _load_vendor():
    if not VENDOR.is_file() or hashlib.sha256(VENDOR.read_bytes()).hexdigest() != VENDOR_SHA256:
        raise ReadError('已审查的数据库读取模块缺失或校验不一致')
    package = types.ModuleType('wechatauto')
    package.__path__ = [str(VENDOR.parent)]
    logger = types.ModuleType('wechatauto.logger')
    logger.wxlog = QuietLogger()
    sys.modules['wechatauto'] = package
    sys.modules['wechatauto.logger'] = logger
    spec = importlib.util.spec_from_file_location('wechatauto.db', VENDOR)
    module = importlib.util.module_from_spec(spec)
    sys.modules['wechatauto.db'] = module
    spec.loader.exec_module(module)
    return module, logger.wxlog


def _restricted_db(module, wal_states):
    class RestrictedDB(module.WeChatDB):
        def _find_weixin_pids(self):
            pids = find_weixin_pids()
            return pids if pids else super()._find_weixin_pids()

        def _save_keys(self):
            return None

        def _stable_key_dirs(self):
            return []

        def _try_other_accounts(self):
            return False

        def _select_account_by_keys(self, candidates):
            return False

        def _all_key_candidates(self):
            return set()

        def extract_master_key(self):
            return None

        def _auto_diagnose_key_failure(self, rel):
            return None

        def _decrypt_file(self, src, dst, key):
            return crypto_guard.decrypt_database(src, dst, key, module._decrypt_page)

        def _merge_wal(self, dst, wal_path, key, from_frame):
            if from_frame != 0:
                raise ReadError('增量 WAL 状态不适用于一次性快照')
            state = wal_states.get(str(Path(wal_path)))
            if state is None:
                raise ReadError('缺少 WAL 提交范围校验结果')
            with Path(str(wal_path)[:-4]).open('rb') as source:
                first_page = source.read(4096)
            return crypto_guard.apply_committed_wal(dst, wal_path, key, first_page, state, module._decrypt_page)

        def _open(self, rel):
            conn = super()._open(rel)
            src = self._db_path(rel)
            state = wal_states.get(str(Path(src + '-wal')))
            if state is not None:
                stamp = Path(self.workdir) / (rel.replace(os.sep, '__') + '.stamp')
                try:
                    applied = int(stamp.read_text(encoding='utf-8').split(',')[-1])
                except Exception:
                    conn.close()
                    raise ReadError('无法核验 WAL 合并状态')
                if applied != state['committed_frames']:
                    conn.close()
                    raise ReadError('WAL 合并不完整，已停止读取')
            return conn

    return RestrictedDB


def _md5_hex(text: str) -> str:
    return hashlib.md5(text.encode('utf-8')).hexdigest()


def _classify_chat(chat_id: str, self_wxid: str = '') -> str:
    if chat_id.endswith('@chatroom'):
        return 'group'
    if self_wxid and chat_id == self_wxid:
        return 'self'
    if chat_id in ('filehelper', 'weixin') or chat_id.startswith('gh_'):
        return 'service'
    return 'private'


def _contact_rows(contact):
    cols = {row[1] for row in contact.execute('PRAGMA table_info(contact)')}
    alias_col = 'alias' if 'alias' in cols else "'' AS alias"
    return contact.execute(f'SELECT username, nick_name, remark, {alias_col} FROM contact').fetchall()


def _self_identity(db, contact, real_wxid=''):
    wxid = ''
    nick = ''
    remark = ''
    try:
        info = db.get_self_info()
        cand = info.get('username') or ''
        if cand and cand not in ('account', 'account_0001'):
            wxid = cand
            nick = info.get('nick_name') or ''
            remark = info.get('remark') or ''
    except Exception:
        pass
    if not wxid and real_wxid:
        wxid = real_wxid
        try:
            row = contact.execute(
                'SELECT nick_name, remark FROM contact WHERE username=? LIMIT 1', (wxid,)
            ).fetchone()
            if row:
                nick = row['nick_name'] or ''
                remark = row['remark'] or ''
        except Exception:
            pass
    return {'username': wxid, 'nick_name': nick, 'remark': remark}


def _list_chats(db, real_wxid=''):
    contact_rel = next((rel for rel, path, _ in db._db_files if Path(path).name == 'contact.db'), None)
    if not contact_rel:
        raise ReadError('快照中缺少联系人库')
    contact = db._open(contact_rel)
    try:
        rows = _contact_rows(contact)
        contacts_by_user = {}
        md5_to_user = {}
        for r in rows:
            u = r['username'] or ''
            if not u:
                continue
            contacts_by_user[u] = {
                'username': u,
                'nick_name': r['nick_name'] or '',
                'remark': r['remark'] or '',
                'alias': r['alias'] or '',
            }
            md5_to_user.setdefault(_md5_hex(u), u)
        md5_to_user.setdefault(_md5_hex('filehelper'), 'filehelper')
        contacts_by_user.setdefault('filehelper', {
            'username': 'filehelper', 'nick_name': '文件传输助手', 'remark': '', 'alias': '',
        })
        self_info = _self_identity(db, contact, real_wxid=real_wxid)
        if self_info['username']:
            md5_to_user.setdefault(_md5_hex(self_info['username']), self_info['username'])

        counts = {}
        for rel in db._message_dbs():
            conn = db._open(rel)
            try:
                for (tname,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'Msg_%'"):
                    md5 = tname[4:]
                    if not re.fullmatch(r'[0-9a-fA-F]{32}', md5):
                        continue
                    try:
                        cnt = conn.execute('SELECT COUNT(*) FROM ' + tname).fetchone()[0]
                    except Exception:
                        continue
                    counts[md5] = counts.get(md5, 0) + cnt
            finally:
                conn.close()

        chats = []
        for md5, cnt in counts.items():
            if cnt <= 0:
                continue
            username = md5_to_user.get(md5, '')
            cinfo = contacts_by_user.get(username, {})
            display = cinfo.get('remark') or cinfo.get('nick_name') or username or f'未知会话({md5[:8]})'
            chat_type = _classify_chat(username or md5, self_info.get('username', ''))
            chats.append({
                'chat_id': username or md5,
                'md5': md5,
                'display_name': display,
                'nick_name': cinfo.get('nick_name', ''),
                'remark': cinfo.get('remark', ''),
                'alias': cinfo.get('alias', ''),
                'chat_type': chat_type,
                'message_count': cnt,
                'resolved': bool(username),
            })
        chats.sort(key=lambda item: (-item['message_count'], item['display_name']))
        return chats, self_info
    finally:
        contact.close()


def _resolve_target_chat(db, contact, target, real_wxid=''):
    cols = {row[1] for row in contact.execute('PRAGMA table_info(contact)')}
    alias_clause = ' OR alias=?' if 'alias' in cols else ''
    params = (target, target, target, target) if 'alias' in cols else (target, target, target)
    matches = contact.execute(
        f'SELECT username, nick_name, remark FROM contact WHERE username=? OR remark=? OR nick_name=?{alias_clause}',
        params,
    ).fetchall()

    candidates = []
    seen = set()
    for m in matches:
        u = m['username']
        if u and u not in seen:
            seen.add(u)
            candidates.append({'username': u, 'nick_name': m['nick_name'] or '', 'remark': m['remark'] or ''})

    if target in ('filehelper', '文件传输助手') and 'filehelper' not in seen:
        candidates.append({'username': 'filehelper', 'nick_name': '文件传输助手', 'remark': ''})
        seen.add('filehelper')

    self_info = _self_identity(db, contact, real_wxid=real_wxid)
    if self_info['username'] and target in (self_info['username'], self_info['nick_name'], self_info['remark']):
        if self_info['username'] not in seen:
            candidates.append(self_info)
            seen.add(self_info['username'])

    if not candidates:
        like_pat = f'%{target[:20]}%'
        hints = contact.execute(
            'SELECT username, nick_name, remark FROM contact WHERE nick_name LIKE ? OR remark LIKE ? LIMIT 5',
            (like_pat, like_pat),
        ).fetchall()
        if not hints and len(target) >= 2:
            short_pat = f'%{target[:2]}%'
            hints = contact.execute(
                'SELECT username, nick_name, remark FROM contact WHERE nick_name LIKE ? OR remark LIKE ? LIMIT 5',
                (short_pat, short_pat),
            ).fetchall()
        hint_txt = '；相近候选：' + ', '.join(
            f"{h['remark'] or h['nick_name']}({h['username']})" for h in hints
        ) if hints else ''
        raise ReadError('未在本机微信联系人或群聊中找到目标会话，请检查名称、备注或微信号' + hint_txt)

    with_tables = []
    for item in candidates:
        tables = db._msg_conns(item['username'])
        if tables:
            with_tables.append((item, tables))
        else:
            for c, _ in tables:
                c.close()

    if not with_tables:
        raise ReadError('找到目标联系人/群，但在本机消息分片中没有可验证的记录')

    if len(with_tables) > 1:
        for _, tables in with_tables:
            for c, _ in tables:
                c.close()
        names = ', '.join(item['username'] for item, _ in with_tables[:5])
        raise ReadError(f'目标名称匹配到多个有消息记录的会话，请改用具体微信号或群 ID 指定：{names}')

    chosen, tables = with_tables[0]
    return chosen, tables, self_info


def _read_chat(db, target, logger, real_wxid='', since_seq: int = 0):
    contact_rel = next((rel for rel, path, _ in db._db_files if Path(path).name == 'contact.db'), None)
    if not contact_rel:
        raise ReadError('快照中缺少联系人库')
    contact = db._open(contact_rel)
    try:
        chosen, tables, self_info = _resolve_target_chat(db, contact, target, real_wxid=real_wxid)
        chat_id = chosen['username']
        if not isinstance(chat_id, str) or not chat_id.strip():
            raise ReadError('目标会话标识无效')
        chat_type = _classify_chat(chat_id, self_info.get('username', ''))
        display_name = chosen.get('remark') or chosen.get('nick_name') or target
        since_seq = max(int(since_seq or 0), 0)
        try:
            expected = 0
            sql_ext = 'WHERE sort_seq > ?' if since_seq > 0 else ''
            params = (since_seq,) if since_seq > 0 else ()
            for conn, table in tables:
                if not re.fullmatch(r'Msg_[0-9a-fA-F]{32}', table):
                    raise ReadError('消息表名称无法验证')
                expected += conn.execute(f'SELECT COUNT(*) FROM {table} {sql_ext}', params).fetchone()[0]
            maps = db._shard_maps(tables)
            raw = db._shard_rows(tables, sql_ext, params=params, order_ext='ORDER BY sort_seq ASC,local_id ASC')
            if len(raw) != expected or logger.warnings:
                raise ReadError('消息分片读取不完整，已停止导入')
            rows = [db._msg_row_to_dict(row, maps) for row in raw]
        finally:
            for conn, _ in tables:
                conn.close()
        names = {}
        for row in rows:
            username = row.get('sender_username')
            if not username and chat_type == 'self':
                username = chat_id
                row['sender_username'] = username
            if not username:
                continue
            if username not in names:
                found = contact.execute('SELECT nick_name,remark FROM contact WHERE username=? LIMIT 1', (username,)).fetchone()
                label = (found['remark'] or found['nick_name']) if found else ''
                if not label and username == chosen['username']:
                    label = display_name
                names[username] = label or ('未命名成员_' + hashlib.sha256(username.encode('utf-8')).hexdigest()[:8])
            row['sender_name'] = names[username]
        return chat_id, chat_type, display_name, rows, expected, len(tables)
    finally:
        contact.close()


def _safe_cleanup(session, base):
    session = Path(session).resolve(strict=True)
    base = Path(base).resolve(strict=True)
    if session.parent != base or not session.name.startswith('session_'):
        raise ReadError('临时目录路径未通过安全校验')
    shutil.rmtree(session)


def run(target='', source_root=DEFAULT_SOURCE, *, action='sync_chat', since_seq: int = 0, batch_items=None):
    global STAGE
    if sys.platform != 'win32':
        raise ReadError('仅支持 Windows 微信')
    if action not in ('sync_chat', 'sync_batch', 'list_chats'):
        raise ReadError('不支持的读取动作')
    if action == 'sync_chat' and (not isinstance(target, str) or not target.strip() or len(target) > 120):
        raise ReadError('目标会话名称无效')
    if action == 'sync_batch' and (not isinstance(batch_items, list) or not batch_items):
        raise ReadError('批量同步参数无效')
    if not source_root or not Path(source_root).is_absolute():
        raise ReadError('请通过 --wechat-dir 指定微信数据的绝对路径')
    base = DATA_ROOT / 'runtime' / 'wechat_tmp'
    base.mkdir(parents=True, exist_ok=True)
    base = base.resolve(strict=True)
    if not base.is_relative_to(DATA_ROOT):
        raise ReadError('临时目录必须位于指定的数据目录内')
    session = Path(tempfile.mkdtemp(prefix='session_', dir=str(base))).resolve()
    result = None
    try:
        STAGE = '临时环境'
        for name in ('tmp', 'appdata', 'localappdata', 'profile'):
            (session / name).mkdir()
        os.environ.update({
            'TMP': str(session / 'tmp'), 'TEMP': str(session / 'tmp'), 'TMPDIR': str(session / 'tmp'),
            'APPDATA': str(session / 'appdata'), 'LOCALAPPDATA': str(session / 'localappdata'),
            'USERPROFILE': str(session / 'profile'), 'WECHATAUTO_KEYS_DIR': str(session / 'no_key_cache'),
        })
        tempfile.tempdir = str(session / 'tmp')
        STAGE = '数据库快照'
        real_account, _, _ = discover_account(source_root)
        real_wxid = re.sub(r'_\w{4}$', '', real_account.name)
        snapshot, account, wal_states, shard_count = snapshot_account(source_root, session)
        STAGE = '加载读取模块'
        module, logger = _load_vendor()
        RestrictedDB = _restricted_db(module, wal_states)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            STAGE = '读取并验证密钥'
            db = RestrictedDB(
                db_dir=str(snapshot), account=account, workdir=str(session / 'decrypted'),
                keys_file=str(session / 'no_key_cache' / 'keys.json'),
            )
            if db.unkeyed:
                raise ReadError('部分数据库密钥无法验证；未读取或导入聊天记录')
            wal_frames = sum(s['committed_frames'] for s in wal_states.values())
            if action == 'list_chats':
                STAGE = '列出可读取会话'
                chats, self_info = _list_chats(db, real_wxid=real_wxid)
                result = {
                    'action': 'list_chats',
                    'chats': chats,
                    'self_info': self_info,
                    'source_shards': shard_count,
                    'wal_committed_frames': wal_frames,
                }
            elif action == 'sync_batch':
                STAGE = '批量增量读取多会话'
                items_out = []
                for entry in batch_items:
                    cname = str(entry.get('chat') or '').strip()
                    cseq = int(entry.get('since_seq') or 0)
                    try:
                        chat_id, chat_type, display_name, rows, expected, matched = _read_chat(
                            db, cname, logger, real_wxid=real_wxid, since_seq=cseq,
                        )
                        items_out.append({
                            'ok': True, 'chat': cname, 'chat_id': chat_id, 'chat_type': chat_type,
                            'display_name': display_name, 'rows': rows, 'source_rows': expected,
                            'matched_shards': matched, 'since_seq': cseq,
                        })
                    except Exception as exc:
                        items_out.append({'ok': False, 'chat': cname, 'error': str(exc)})
                result = {
                    'action': 'sync_batch',
                    'items': items_out,
                    'source_shards': shard_count,
                    'wal_committed_frames': wal_frames,
                }
            else:
                STAGE = '匹配目标会话并读取分片'
                clean_target = target.strip()
                chat_id, chat_type, display_name, rows, expected, matched = _read_chat(
                    db, clean_target, logger, real_wxid=real_wxid, since_seq=since_seq,
                )
                result = {
                    'action': 'sync_chat',
                    'group': clean_target,
                    'chat': clean_target,
                    'group_id': chat_id,
                    'chat_id': chat_id,
                    'chat_type': chat_type,
                    'display_name': display_name,
                    'rows': rows,
                    'source_rows': expected,
                    'source_shards': shard_count,
                    'matched_shards': matched,
                    'since_seq': int(since_seq or 0),
                    'wal_committed_frames': wal_frames,
                }
    finally:
        try:
            _safe_cleanup(session, base)
        except Exception as exc:
            raise ReadError('临时副本清理失败，请检查数据目录：' + str(session)) from exc
    return result


def main():
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    sys.addaudithook(_offline_guard)
    try:
        request = json.loads(sys.stdin.read())
        action = request.get('action') or 'sync_chat'
        target = request.get('chat') if 'chat' in request else request.get('group', '')
        since_seq = int(request.get('since_seq') or 0)
        batch_items = request.get('items')
        result = run(target, action=action, since_seq=since_seq, batch_items=batch_items)
        sys.stdout.write(json.dumps({'ok': True, 'result': result}, ensure_ascii=False))
    except ReadError as exc:
        sys.stdout.write(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        sys.exit(1)
    except (SnapshotError, WalError, crypto_guard.CryptoError) as exc:
        sys.stdout.write(json.dumps({'ok': False, 'error': '快照或数据库校验失败：' + str(exc)}, ensure_ascii=False))
        sys.exit(1)
    except Exception as exc:
        frames = traceback.extract_tb(exc.__traceback__)
        location = ' > '.join(Path(f.filename).name + ':' + str(f.lineno) + ':' + f.name for f in frames[-8:]) if frames else '未知位置'
        sys.stdout.write(json.dumps({'ok': False, 'error': '本地读取未完成（' + type(exc).__name__ + '；阶段：' + STAGE + '；位置：' + location + '），未导入。'}, ensure_ascii=False))
        sys.exit(1)


if __name__ == '__main__':
    main()
