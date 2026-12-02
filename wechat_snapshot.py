"""Create a read-only, consistency-checked copy of one WeChat account's DB files."""
from __future__ import annotations

import os
import re
import shutil
import string
import sys
import time
from pathlib import Path

from wal_guard import verify_snapshot


def auto_detect_wechat_dirs() -> list[dict]:
    """Read-only discovery of local WeChat 4.x xwechat_files directories on Windows (zero hardcoded personal paths)."""
    raw_candidates: list[Path] = []
    if sys.platform == 'win32':
        try:
            import winreg
            for subkey in (r'Software\Tencent\WeChat', r'Software\Tencent\Weixin'):
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as key:
                        val, _ = winreg.QueryValueEx(key, 'FileSavePath')
                        if isinstance(val, str) and val.strip() and val.strip() != 'MyDocument:':
                            base = Path(val.strip())
                            raw_candidates.extend([base / 'xwechat_files', base])
                except OSError:
                    continue
        except Exception:
            pass

    home = Path.home()
    raw_candidates.extend([
        home / 'Documents' / 'xwechat_files',
        home / 'Documents' / 'WeChat Files' / 'xwechat_files',
    ])

    if sys.platform == 'win32':
        for letter in string.ascii_uppercase:
            drive = Path(f'{letter}:\\')
            try:
                if not drive.exists():
                    continue
            except OSError:
                continue
            for common in ('xwechat_files', 'WeChatData\\xwechat_files', 'WeChat Files\\xwechat_files', 'Tencent\\xwechat_files'):
                raw_candidates.append(drive / common)
            try:
                for child in drive.iterdir():
                    if not child.is_dir():
                        continue
                    low = child.name.lower()
                    if 'wechat' in low or 'weixin' in low:
                        raw_candidates.append(child / 'xwechat_files')
                        raw_candidates.append(child)
            except OSError:
                continue

    seen: set[str] = set()
    found: list[dict] = []
    for cand in raw_candidates:
        try:
            if not cand.is_dir():
                continue
            resolved = str(cand.resolve())
        except OSError:
            continue
        key = os.path.normcase(resolved)
        if key in seen:
            continue
        seen.add(key)
        try:
            accts = list_wechat_accounts(resolved)
        except Exception:
            continue
        if accts:
            found.append({
                'path': resolved,
                'accounts': len(accts),
                'shards': sum(a['shards'] for a in accts),
            })
    return found


def find_weixin_pids() -> list[int]:
    """Enumerate running Weixin.exe / WeChat.exe PIDs via pure Win32 Toolhelp32Snapshot (zero subprocess)."""
    if sys.platform != 'win32':
        return []
    import ctypes
    from ctypes import wintypes

    TH32CS_SNAPPROCESS = 0x00000002
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ('dwSize', wintypes.DWORD),
            ('cntUsage', wintypes.DWORD),
            ('th32ProcessID', wintypes.DWORD),
            ('th32DefaultHeapID', ctypes.c_size_t),
            ('th32ModuleID', wintypes.DWORD),
            ('cntThreads', wintypes.DWORD),
            ('th32ParentProcessID', wintypes.DWORD),
            ('pcPriClassBase', wintypes.LONG),
            ('dwFlags', wintypes.DWORD),
            ('szExeFile', wintypes.WCHAR * 260),
        ]

    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.Process32FirstW.restype = wintypes.BOOL
    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32NextW.restype = wintypes.BOOL
    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]

    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE_VALUE:
        return []
    pids: list[int] = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            name = str(entry.szExeFile).lower()
            if name in ('weixin.exe', 'wechat.exe'):
                pids.append(int(entry.th32ProcessID))
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    return pids


def is_wechat_running() -> bool:
    """Check whether desktop WeChat/Weixin is currently running."""
    try:
        return bool(find_weixin_pids())
    except Exception:
        return False


class SnapshotError(RuntimeError):
    pass


def list_wechat_accounts(root) -> list[dict]:
    """List all WeChat account directories containing contact.db and message shards."""
    root = Path(root).resolve(strict=True)
    found = []
    for account in sorted(root.iterdir(), key=lambda p: p.name):
        if not account.is_dir():
            continue
        storage = account / 'db_storage'
        contact = storage / 'contact' / 'contact.db'
        folder = storage / 'message'
        if not contact.is_file() or not folder.is_dir():
            continue
        shards = sorted(p for p in folder.iterdir() if p.is_file() and re.fullmatch(r'message_\d+\.db', p.name))
        if shards and any(p.stat().st_size > 4096 for p in shards):
            total_size = sum(p.stat().st_size for p in shards)
            latest_mtime = max(p.stat().st_mtime for p in shards)
            found.append({
                'account': account.name,
                'shards': len(shards),
                'size_bytes': total_size,
                'latest_mtime': int(latest_mtime),
            })
    return found


def discover_account(root, account_filter=None):
    root = Path(root).resolve(strict=True)
    account_filter = (account_filter if account_filter is not None else os.environ.get('WBOT_WECHAT_ACCOUNT', '')).strip()
    candidates = []
    for account in root.iterdir():
        if not account.is_dir():
            continue
        if account_filter and account.name != account_filter:
            continue
        storage = account / 'db_storage'
        contact = storage / 'contact' / 'contact.db'
        folder = storage / 'message'
        if not contact.is_file() or not folder.is_dir():
            continue
        shards = sorted(p for p in folder.iterdir() if p.is_file() and re.fullmatch(r'message_\d+\.db', p.name))
        if shards and any(p.stat().st_size > 4096 for p in shards):
            candidates.append((account, contact, shards))
    if len(candidates) != 1:
        names = [c[0].name for c in candidates]
        hint = f'（检测到 {len(names)} 个候选账号：{", ".join(names[:5])}）' if len(names) > 1 else ''
        raise SnapshotError(f'无法唯一确定有消息数据的微信账号目录{hint}；请核对本机账号或设置 --account')
    account, contact, shards = candidates[0]
    for path in [contact] + shards:
        if not path.resolve(strict=True).is_relative_to(account.resolve(strict=True)):
            raise SnapshotError('微信数据库路径超出所选账号目录')
    return account, contact, shards


def _stat(path):
    if not path.exists():
        return None
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns


def _source_state(databases):
    state = {}
    for path in databases:
        wal = Path(str(path) + '-wal')
        shm = Path(str(path) + '-shm')
        wal_stat = _stat(wal)
        shm_header = b''
        if wal_stat and wal_stat[0] > 0:
            if not shm.is_file():
                raise SnapshotError('微信数据库有 WAL 但缺少共享索引，无法验证快照')
            with shm.open('rb') as stream:
                shm_header = stream.read(96)
        state[str(path)] = {'db': _stat(path), 'wal': wal_stat, 'shm_header': shm_header}
    return state


def wechat_db_fingerprint(source_root, account_filter=None):
    """Lightweight stat-only fingerprint of contact/message DBs and WALs."""
    account, contact, shards = discover_account(source_root, account_filter=account_filter)
    parts = []
    for path in [contact] + shards:
        parts.append((str(path), _stat(path), _stat(Path(str(path) + '-wal'))))
    return account.name, parts


def snapshot_account(source_root, session_dir, attempts=3, account_filter=None):
    """Copy only contact + message shards; refuse unstable or unverifiable WALs."""
    account, contact, shards = discover_account(source_root, account_filter=account_filter)
    original = [contact] + shards
    session = Path(session_dir).resolve(strict=True)
    last_error = '微信数据库正在变化'
    for attempt in range(1, attempts + 1):
        destination_root = session / ('encrypted_snapshot_' + str(attempt))
        target_storage = destination_root / 'account_0001' / 'db_storage'
        try:
            before = _source_state(original)
            wal_states = {}
            for src in original:
                rel = src.relative_to(account / 'db_storage')
                dst = target_storage / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
                wal_src = Path(str(src) + '-wal')
                wal_dst = Path(str(dst) + '-wal')
                if before[str(src)]['wal'] and before[str(src)]['wal'][0] > 0:
                    shutil.copyfile(wal_src, wal_dst)
                    wal_states[str(wal_dst)] = verify_snapshot(wal_dst, before[str(src)]['shm_header'])
            after = _source_state(original)
            current_shards = sorted(
                p for p in (account / 'db_storage' / 'message').iterdir()
                if p.is_file() and re.fullmatch(r'message_\d+\.db', p.name)
            )
            if before != after or current_shards != shards:
                raise SnapshotError('复制期间微信数据库发生变化')
            return destination_root, 'account_0001', wal_states, len(shards)
        except (OSError, ValueError, SnapshotError) as exc:
            last_error = str(exc)
            if attempt < attempts:
                time.sleep(0.15)
    raise SnapshotError('无法建立一致的微信数据快照：' + last_error)
