"""Local chat analysis service. Project files and runtime data remain in chosen workspace."""
from __future__ import annotations

import json
import os
import socket
import queue
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class LocalThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = (sys.platform != 'win32')

    def server_bind(self):
        if sys.platform == 'win32' and hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _safe_int(raw, default: int, lo: int = 1, hi: int = 500) -> int:
    if raw is None or str(raw).strip() == '':
        return default
    try:
        val = int(str(raw).strip())
    except (TypeError, ValueError):
        raise ValueError(f'参数必须为整数：{raw!r}')
    return max(lo, min(hi, val))
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ai_summary import (
    ask_hub, build_agent_prompt_bundle, detect_ai_backends,
    generate_member_portrait, llm_config, save_ai_config,
    summarize_period_ai, summarize_range, test_ai_connection,
)
from adapters import import_via_adapter
from auto_reports import AutoReports
from briefing import generate_briefing, list_briefings
from core import (
    APP_VERSION, DATA_ROOT, app_resource_root, backup_database, connect, create_manual_action_item, daily_report,
    export_messages, extract_action_items, get_chat_context, get_report_timezone,
    groups, import_data, list_alerts, list_conflicts, load_topics,
    manage_action_items, mark_alerts_read, member_profile, resolve_conflict,
    save_custom_topics, save_screen_capture, screen_search, screen_summary,
    search, stats, update_action_item,
)
from media_pipeline import enqueue_media_jobs, list_media_jobs, submit_media_text
from monitor import IntelligenceMonitor, test_webhook
from ops import export_diagnostic_bundle, list_backups, log_event, read_recent_logs, rotate_backups, verify_and_recover_db
from plugins import list_connectors
from report_export import _markdown as report_to_markdown, export_all_reports, export_single_report_file
from reports import data_coverage, period_report
from semantic_search import build_semantic_index, embedding_config, hybrid_search
from sources import (
    add_source, load_alert_rules, load_sources, remove_source,
    save_alert_rules, update_source_status,
)
from task_queue import EVENT_BUS, TaskQueue, format_action_item_github, push_action_item_to_github, push_briefing_to_webhook
from visual_boards import build_boards, export_boards_html
from wechat_snapshot import auto_detect_wechat_dirs, is_wechat_running, list_wechat_accounts
from wechat_source import (
    TARGET_GROUP, allow_any_chat, get_authorized_chats,
    list_wechat_chats, sync_batch_chats, sync_target_chat,
)

ROOT = app_resource_root()
MAX_BODY = 15 * 1024 * 1024
SESSION_TOKEN = secrets.token_urlsafe(32)
_ORIG_BROWSER_ENV = {
    'USERPROFILE': os.environ.get('WBOT_ORIG_USERPROFILE') or os.environ.get('USERPROFILE', ''),
    'APPDATA': os.environ.get('WBOT_ORIG_APPDATA') or os.environ.get('APPDATA', ''),
    'LOCALAPPDATA': os.environ.get('WBOT_ORIG_LOCALAPPDATA') or os.environ.get('LOCALAPPDATA', ''),
    'TEMP': os.environ.get('WBOT_ORIG_TEMP') or os.environ.get('TEMP', ''),
    'TMP': os.environ.get('WBOT_ORIG_TEMP') or os.environ.get('TMP', ''),
}


def sync_target_group(group):
    """Compatibility alias for tests/patches targeting local_app.sync_target_group."""
    return sync_target_chat(group)


class CaptureJobs:
    """One user-triggered, in-memory preview at a time."""

    def __init__(self):
        self.lock = threading.Lock()
        self.job = None

    def start(self, group, delay):
        if not isinstance(group, str) or not group.strip() or len(group) > 120:
            raise ValueError('请填写完整会话名称')
        try:
            delay = int(delay)
        except (TypeError, ValueError):
            raise ValueError('倒计时必须是 5 到 30 秒')
        if not 5 <= delay <= 30:
            raise ValueError('倒计时必须是 5 到 30 秒')
        with self.lock:
            if self.job and self.job['status'] in ('waiting', 'capturing', 'recognizing', 'saving'):
                raise ValueError('已有采集任务正在运行，请等待结束')
            job = {'id': secrets.token_urlsafe(18), 'group': group.strip(),
                   'status': 'waiting', 'delay': delay}
            self.job = job
        threading.Thread(target=self._run, args=(job, delay), daemon=True).start()
        return {'id': job['id'], 'status': job['status'], 'delay': delay}

    def _phase(self, job, phase):
        with self.lock:
            if self.job is job:
                job['status'] = phase

    def _run(self, job, delay):
        try:
            time.sleep(delay)
            self._phase(job, 'capturing')
            from wechat_capture import capture_current_window
            result = capture_current_window(job['group'], lambda phase: self._phase(job, phase))
            with self.lock:
                if self.job is job:
                    job['result'] = result
                    job['status'] = 'ready'
        except Exception as exc:
            with self.lock:
                if self.job is job:
                    job['status'] = 'error'
                    job['error'] = str(exc)

    def get(self, job_id):
        with self.lock:
            if not self.job or not secrets.compare_digest(self.job['id'], str(job_id)):
                raise ValueError('采集任务不存在或已被新任务替换')
            return dict(self.job)

    def save(self, job_id, lines):
        with self.lock:
            if not self.job or not secrets.compare_digest(self.job['id'], str(job_id)):
                raise ValueError('采集任务不存在或已被新任务替换')
            if self.job['status'] != 'ready':
                raise ValueError('采集结果未就绪或已经保存')
            job = self.job
            job['status'] = 'saving'
        try:
            db = connect()
            try:
                saved = save_screen_capture(db, job['group'], job['result']['captured_at'], lines)
            finally:
                db.close()
        except Exception:
            self._phase(job, 'ready')
            raise
        self._phase(job, 'saved')
        return saved


JOBS = CaptureJobs()


class ReportJobs:
    def __init__(self):
        self.lock = threading.Lock()
        self.job = None

    def start(self, group):
        if not isinstance(group, str) or not group.strip() or len(group) > 120:
            raise ValueError('请填写完整会话名称')
        with self.lock:
            if self.job and self.job['status'] == 'running':
                raise ValueError('已有报告生成任务正在运行')
            job = {'id': secrets.token_urlsafe(18), 'group': group.strip(), 'status': 'running'}
            self.job = job
        threading.Thread(target=self._run, args=(job,), daemon=True).start()
        return {'id': job['id'], 'status': 'running'}

    def _run(self, job):
        db = None
        try:
            db = connect()
            result = export_all_reports(db, job['group'])
            with self.lock:
                if self.job is job:
                    job['result'] = result
                    job['status'] = 'ready'
        except Exception as exc:
            with self.lock:
                if self.job is job:
                    job['status'] = 'error'
                    job['error'] = str(exc)
        finally:
            if db is not None:
                db.close()

    def get(self, job_id):
        with self.lock:
            if not self.job or not secrets.compare_digest(self.job['id'], str(job_id)):
                raise ValueError('报告任务不存在或已被新任务替换')
            return dict(self.job)


REPORT_JOBS = ReportJobs()


class HistoryJobs:
    """Explicit user-triggered local history synchronization."""

    def __init__(self):
        self.lock = threading.Lock()
        self.job = None

    def start(self, chat):
        chat = (chat or '').strip()
        if not chat:
            raise ValueError('请填写要同步的会话名称或微信号/群 ID')
        authorized = get_authorized_chats()
        if not allow_any_chat() and (not authorized or chat not in authorized):
            raise ValueError('只能读取启动时明确授权的会话（可加 --allow-all-chats 或 --chat 指定）')
        with self.lock:
            if self.job and self.job['status'] == 'running':
                raise ValueError('已有微信同步正在运行')
            job = {'id': secrets.token_urlsafe(18), 'status': 'running', 'chat': chat}
            self.job = job
        threading.Thread(target=self._run, args=(job, chat), daemon=True).start()
        return {'id': job['id'], 'status': 'running'}

    def _run(self, job, chat):
        try:
            result = sync_target_group(chat)
            with self.lock:
                if self.job is job:
                    job['result'], job['status'] = result, 'ready'
        except Exception as exc:
            with self.lock:
                if self.job is job:
                    job['error'], job['status'] = str(exc), 'error'

    def get(self, job_id):
        with self.lock:
            if not self.job or not secrets.compare_digest(self.job['id'], str(job_id)):
                raise ValueError('同步任务不存在或已被新任务替换')
            return dict(self.job)


HISTORY_JOBS = HistoryJobs()
AUTO_REPORTS = AutoReports()
MONITOR = IntelligenceMonitor()
TASK_QUEUE = TaskQueue()


def _gui_settings_path() -> Path:
    from core import DATA_ROOT
    return DATA_ROOT / 'runtime' / 'gui_settings.json'


def load_gui_settings() -> dict:
    path = _gui_settings_path()
    data = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, json.JSONDecodeError):
            data = {}
    return {
        'wechat_dir': os.environ.get('WBOT_WECHAT_DIR', '').strip() or str(data.get('wechat_dir') or '').strip(),
        'allow_any_chat': allow_any_chat() or bool(data.get('allow_any_chat', False)),
        'timezone': get_report_timezone(),
        'authorized_chats': get_authorized_chats(),
        'wechat_running': is_wechat_running(),
    }


def save_gui_settings(patch: dict) -> dict:
    from zoneinfo import ZoneInfo
    path = _gui_settings_path()
    cur = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(loaded, dict):
                cur = loaded
        except (OSError, json.JSONDecodeError):
            cur = {}

    if 'wechat_dir' in patch:
        wdir = str(patch.get('wechat_dir') or '').strip()
        if wdir:
            p = Path(wdir)
            if not p.is_absolute() or not p.is_dir():
                raise ValueError('微信数据目录不存在，请选择有效的本机文件夹')
            wdir = str(p.resolve())
        cur['wechat_dir'] = wdir
        os.environ['WBOT_WECHAT_DIR'] = wdir

    if 'allow_any_chat' in patch:
        flag = bool(patch.get('allow_any_chat'))
        cur['allow_any_chat'] = flag
        os.environ['WBOT_ALLOW_ANY_CHAT'] = '1' if flag else ''

    if 'timezone' in patch:
        tz = str(patch.get('timezone') or '').strip()
        if tz:
            ZoneInfo(tz)
            cur['timezone'] = tz
            os.environ['WBOT_TIMEZONE'] = tz

    if 'authorized_chats' in patch and isinstance(patch['authorized_chats'], list):
        chats = list(dict.fromkeys(str(x).strip() for x in patch['authorized_chats'] if str(x).strip()))
        cur['authorized_chats'] = chats
        os.environ['WBOT_CHATS'] = json.dumps(chats, ensure_ascii=False)
        if chats and not os.environ.get('WBOT_GROUP'):
            os.environ['WBOT_GROUP'] = chats[0]

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + secrets.token_hex(4) + '.tmp')
    tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, path)
    log_event('gui_settings_saved', component='settings', wechat_configured=bool(cur.get('wechat_dir')), allow_any=bool(cur.get('allow_any_chat')))
    return load_gui_settings()


def apply_gui_settings_on_boot() -> None:
    """Restore persisted GUI settings on desktop launch so users never need CLI flags."""
    path = _gui_settings_path()
    loaded = {}
    if path.is_file():
        try:
            obj = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(obj, dict):
                loaded = obj
        except (OSError, json.JSONDecodeError):
            loaded = {}
    if not os.environ.get('WBOT_WECHAT_DIR', '').strip() and loaded.get('wechat_dir'):
        if Path(str(loaded['wechat_dir'])).is_dir():
            os.environ['WBOT_WECHAT_DIR'] = str(loaded['wechat_dir'])
    if not os.environ.get('WBOT_ALLOW_ANY_CHAT', '').strip() and loaded.get('allow_any_chat'):
        os.environ['WBOT_ALLOW_ANY_CHAT'] = '1'
    if not os.environ.get('WBOT_CHATS', '').strip() and isinstance(loaded.get('authorized_chats'), list) and loaded['authorized_chats']:
        os.environ['WBOT_CHATS'] = json.dumps(loaded['authorized_chats'], ensure_ascii=False)
    if loaded.get('timezone') and not os.environ.get('WBOT_TIMEZONE'):
        os.environ['WBOT_TIMEZONE'] = str(loaded['timezone'])
    # Privacy boundary: never silently probe host xwechat_files or enable WBOT_ALLOW_ANY_CHAT without explicit user opt-in.


def pick_folder_dialog() -> str:
    """Open a native Windows folder browser dialog from the GUI without extra dependencies."""
    if sys.platform != 'win32':
        raise RuntimeError('当前系统暂不支持原生文件夹选择弹窗，请直接粘贴路径')
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$f = New-Object System.Windows.Forms.FolderBrowserDialog; "
        "$f.Description = '选择微信本地数据目录（通常名为 xwechat_files）'; "
        "$f.ShowNewFolderButton = $false; "
        "if ($f.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $f.SelectedPath }"
    )
    proc = subprocess.run(
        ['powershell', '-NoProfile', '-STA', '-Command', ps_script],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_clean_browser_env(), timeout=120,
    )
    return proc.stdout.decode('utf-8', errors='replace').strip()


def _clean_browser_env() -> dict:
    """Restore clean host Windows profile/temp env and strip ALL PyInstaller paths/vars before launching Chrome/Edge."""
    env = os.environ.copy()
    for k, v in _ORIG_BROWSER_ENV.items():
        if v:
            env[k] = v
    for k in list(env.keys()):
        if k.startswith('_PYI_') or k in ('PYTHONHOME', 'PYTHONPATH', '_MEIPASS2', 'TCL_LIBRARY', 'TK_LIBRARY'):
            env.pop(k, None)
    meipass = getattr(sys, '_MEIPASS', '')
    if meipass and 'PATH' in env:
        meipass_norm = os.path.normcase(os.path.abspath(meipass))
        parts = []
        for p in env['PATH'].split(os.pathsep):
            if not p:
                continue
            p_norm = os.path.normcase(os.path.abspath(p))
            if p_norm == meipass_norm or p_norm.startswith(meipass_norm + os.sep):
                continue
            parts.append(p)
        env['PATH'] = os.pathsep.join(parts)
    return env


def _focus_wbot_window_windows() -> bool:
    """Bring any visible W-BOT Hub browser window to foreground with proper desktop size & icon."""
    if sys.platform != 'win32':
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        found: list[tuple[int, int]] = []

        def cb(hwnd, _lp):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value
                if 'W-BOT Hub' in title or '127.0.0.1' in title:
                    is_standalone = ('Microsoft' not in title and 'Google Chrome' not in title)
                    found.append((0 if is_standalone else 1, hwnd))
            return True

        user32.EnumWindows(WNDENUMPROC(cb), 0)
        if not found:
            return False
        found.sort(key=lambda item: item[0])
        hwnd = found[0][1]
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        else:
            user32.ShowWindow(hwnd, 5)  # SW_SHOW
        rect = wintypes.RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w < 1240 or h < 740 or h > w:
                user32.MoveWindow(hwnd, 80, 40, 1360, 860, True)
        ico_file = ROOT / 'docs' / 'assets' / 'wbot-hub.ico'
        if ico_file.is_file():
            try:
                h_small = user32.LoadImageW(None, str(ico_file), 1, 16, 16, 0x00000010)
                h_big = user32.LoadImageW(None, str(ico_file), 1, 32, 32, 0x00000010)
                if h_small:
                    user32.SendMessageW(hwnd, 0x0080, 0, h_small)
                if h_big:
                    user32.SendMessageW(hwnd, 0x0080, 1, h_big)
            except Exception:
                pass
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def _launch_browser_now(url: str) -> None:
    """Launch Edge/Chrome in native desktop app mode (--app) with clean env, then size & focus immediately."""
    import ctypes
    import webbrowser
    clean_env = _clean_browser_env()
    local_app = clean_env.get('LOCALAPPDATA', '')
    candidates = [
        Path(r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'),
        Path(r'C:\Program Files\Microsoft\Edge\Application\msedge.exe'),
        Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe'),
        Path(r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe'),
    ]
    if local_app:
        candidates.append(Path(local_app) / 'Microsoft' / 'Edge' / 'Application' / 'msedge.exe')
        candidates.append(Path(local_app) / 'Google' / 'Chrome' / 'Application' / 'chrome.exe')

    meipass = getattr(sys, '_MEIPASS', '') if sys.platform == 'win32' else ''

    for browser in candidates:
        if not browser.is_file():
            continue
        try:
            args = [
                str(browser), f'--app={url}', '--window-size=1360,860', '--window-position=80,40',
                '--no-first-run', '--no-default-browser-check',
            ]
            si = None
            if sys.platform == 'win32':
                si = subprocess.STARTUPINFO()
                si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                si.wShowWindow = 1  # SW_SHOWNORMAL
                if meipass:
                    try:
                        ctypes.windll.kernel32.SetDllDirectoryW(None)
                    except Exception:
                        pass
            try:
                proc = subprocess.Popen(
                    args, cwd=str(browser.parent), env=clean_env,
                    startupinfo=si,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            finally:
                if meipass:
                    try:
                        ctypes.windll.kernel32.SetDllDirectoryW(meipass)
                    except Exception:
                        pass
            # Poll every 40ms immediately so Edge window is resized & icon-stamped before first-second flash
            sized = False
            for step in range(45):
                time.sleep(0.05)
                rc = proc.poll()
                if rc is not None and rc != 0 and step >= 10 and not sized:
                    break
                if _focus_wbot_window_windows():
                    sized = True
                    if step >= 16:
                        return
            rc = proc.poll()
            if rc is None or rc == 0 or sized:
                return
            print(f'浏览器 {browser.name} 异常退出 (code={rc})，尝试下一个浏览器…', flush=True)
        except OSError as exc:
            print(f'启动 {browser.name} 失败：', exc, flush=True)

    try:
        if sys.platform == 'win32' and hasattr(os, 'startfile'):
            os.startfile(url)
            for _ in range(25):
                time.sleep(0.08)
                if _focus_wbot_window_windows():
                    break
            return
        webbrowser.open(url, new=1)
    except Exception as exc:
        print('启动浏览器失败，请手动打开本机地址：', url, exc, flush=True)


def open_isolated_browser(url):
    """Wait until local HTTP server is accepting connections, then open the browser window."""
    import socket
    parsed = urlparse(url)
    host = parsed.hostname or '127.0.0.1'
    port = parsed.port or 8765

    def _wait_and_open():
        for _ in range(30):
            try:
                with socket.create_connection((host, port), timeout=0.25):
                    break
            except OSError:
                time.sleep(0.1)
        _launch_browser_now(url)

    threading.Thread(target=_wait_and_open, name='wbot-open-browser', daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        if '--quiet' not in sys.argv and sys.stderr is not None:
            try:
                sys.stderr.write('%s %s\n' % (self.command, urlparse(self.path).path))
            except OSError:
                pass

    def _security_headers(self):
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; script-src 'self'; worker-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")

    def respond(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self._security_headers()
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _valid_host(self):
        value = self.headers.get('Host', '')
        try:
            parsed = urlparse('http://' + value)
            port = parsed.port
        except ValueError:
            return False
        return (parsed.hostname in ('127.0.0.1', 'localhost')
                and port == self.server.server_address[1]
                and not parsed.username and not parsed.password)

    def _allow_post(self):
        port = self.server.server_address[1]
        origin = self.headers.get('Origin')
        if origin and origin not in (f'http://127.0.0.1:{port}', f'http://localhost:{port}'):
            self.respond({'error': '请求来源不允许'}, 403)
            return False
        if self.headers.get('Content-Type', '').split(';', 1)[0].strip().lower() != 'application/json':
            self.respond({'error': '请求必须使用 application/json'}, 415)
            return False
        token = self.headers.get('X-WBOT-Token', '')
        if not secrets.compare_digest(token, SESSION_TOKEN):
            self.respond({'error': '会话验证失败，请刷新页面'}, 403)
            return False
        return True

    def do_GET(self):
        if not self._valid_host():
            return self.respond({'error': '无效的本机地址'}, 403)
        p = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(p.query).items()}
        if p.path == '/api/session':
            chats = get_authorized_chats()
            gui = load_gui_settings()
            return self.respond({
                'version': APP_VERSION,
                'token': SESSION_TOKEN,
                'group': TARGET_GROUP or (chats[0] if chats else ''),
                'chats': chats,
                'allow_any_chat': gui['allow_any_chat'],
                'wechat_configured': bool(gui['wechat_dir']),
                'gui_settings': gui,
                'timezone': gui['timezone'],
                'llm': llm_config(),
                'embedding': embedding_config(),
                'github_token_configured': bool(os.environ.get('WBOT_GITHUB_TOKEN', '').strip()),
            })
        if p.path == '/api/ai/config':
            res = llm_config()
            if q.get('detect') == '1':
                res['detected'] = detect_ai_backends()
            return self.respond(res)
        if p.path == '/api/events':
            once = q.get('once') == '1'
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('Connection', 'close' if once else 'keep-alive')
            self._security_headers()
            if once:
                body = b'event: hello\ndata: {"ok":true}\n\n'
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.end_headers()
            sub = EVENT_BUS.subscribe()
            try:
                self.wfile.write(b'event: hello\ndata: {"ok":true}\n\n')
                self.wfile.flush()
                for _ in range(120):
                    try:
                        evt = sub.get(timeout=10)
                        payload = json.dumps(evt, ensure_ascii=False).encode('utf-8')
                        self.wfile.write(b'event: ' + evt['type'].encode('utf-8') + b'\ndata: ' + payload + b'\n\n')
                    except queue.Empty:
                        self.wfile.write(b': heartbeat\n\n')
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                EVENT_BUS.unsubscribe(sub)
            return
        if p.path == '/api/connectors':
            return self.respond(list_connectors())
        if p.path == '/api/settings':
            info = load_gui_settings()
            if q.get('detect') == '1':
                info['detected_dirs'] = auto_detect_wechat_dirs()
            return self.respond(info)
        if p.path == '/api/settings/detect-wechat':
            return self.respond({'detected': auto_detect_wechat_dirs(), 'wechat_running': is_wechat_running()})
        if p.path == '/api/jobs':
            try:
                lim = _safe_int(q.get('limit'), default=30, lo=1, hi=500)
            except ValueError as exc:
                return self.respond({'error': str(exc)}, 400)
            return self.respond({'jobs': TASK_QUEUE.list_jobs(status=q.get('status', ''), limit=lim)})
        if p.path == '/api/ops/logs':
            try:
                lim = _safe_int(q.get('limit'), default=100, lo=1, hi=500)
            except ValueError as exc:
                return self.respond({'error': str(exc)}, 400)
            return self.respond({'logs': read_recent_logs(limit=lim, level=q.get('level', ''))})
        if p.path == '/api/ops/backups':
            return self.respond({'backups': list_backups()})
        if p.path == '/api/wechat/status':
            try:
                return self.respond(JOBS.get(q.get('id', '')))
            except Exception as exc:
                return self.respond({'error': str(exc)}, 400)
        if p.path == '/api/reports/status':
            try:
                return self.respond(REPORT_JOBS.get(q.get('id', '')))
            except Exception as exc:
                return self.respond({'error': str(exc)}, 400)
        if p.path == '/api/history/status':
            try:
                return self.respond(HISTORY_JOBS.get(q.get('id', '')))
            except Exception as exc:
                return self.respond({'error': str(exc)}, 400)
        if p.path == '/api/auto/status':
            return self.respond(AUTO_REPORTS.status())
        if p.path == '/api/monitor/status':
            return self.respond(MONITOR.status())
        if p.path == '/api/sources':
            return self.respond({'sources': load_sources()})
        if p.path == '/api/alert-rules':
            return self.respond({'rules': load_alert_rules()})
        if p.path == '/api/topics':
            return self.respond(load_topics())
        if p.path == '/api/wechat/accounts':
            wdir = os.environ.get('WBOT_WECHAT_DIR', '').strip()
            if not wdir:
                return self.respond({'accounts': [], 'selected': os.environ.get('WBOT_WECHAT_ACCOUNT', '').strip()})
            try:
                return self.respond({'accounts': list_wechat_accounts(wdir), 'selected': os.environ.get('WBOT_WECHAT_ACCOUNT', '').strip()})
            except Exception as exc:
                return self.respond({'error': str(exc)}, 400)
        if p.path.startswith('/api/'):
            db = None
            try:
                db = connect()
                if p.path == '/api/groups':
                    result = groups(db, chat_type=q.get('chat_type', ''))
                elif p.path == '/api/stats':
                    result = stats(db, q.get('group', ''), chat_type=q.get('chat_type', ''))
                elif p.path == '/api/daily':
                    result = daily_report(db, q.get('group', ''), q.get('day', ''))
                elif p.path == '/api/member':
                    result = member_profile(db, q.get('group', ''), q.get('member', ''))
                elif p.path == '/api/search':
                    result = search(
                        db, q.get('group', ''), q.get('keyword', ''),
                        q.get('member', ''), q.get('day', ''),
                        min(int(q.get('limit', '100')), 500), int(q.get('offset', '0')),
                        start=q.get('start', ''), end=q.get('end', ''),
                        chat_type=q.get('chat_type', ''), kind=q.get('kind', ''),
                        regex=q.get('regex', '') in ('1', 'true', 'yes'),
                        newest_first=q.get('newest', '') in ('1', 'true', 'yes'),
                    )
                elif p.path == '/api/search/hybrid':
                    result = hybrid_search(
                        db, q.get('keyword', ''),
                        group=q.get('group', ''), chat_type=q.get('chat_type', ''),
                        start=q.get('start', ''), end=q.get('end', ''),
                        limit=min(int(q.get('limit', '30')), 200),
                    )
                elif p.path == '/api/action-items/github-template':
                    result = format_action_item_github(db, int(q.get('id', '0')))
                elif p.path == '/api/context':
                    result = get_chat_context(
                        db, q.get('id', ''),
                        before=int(q.get('before', '5')), after=int(q.get('after', '5')),
                    )
                elif p.path == '/api/notes':
                    result = extract_action_items(
                        db, q.get('group', ''),
                        chat_type=q.get('chat_type', ''),
                        start=q.get('start', ''), end=q.get('end', ''),
                        category=q.get('category', ''), keyword=q.get('keyword', ''),
                        limit=min(int(q.get('limit', '100')), 500),
                    )
                elif p.path == '/api/conflicts':
                    result = list_conflicts(db, resolution=q.get('resolution', ''), limit=min(int(q.get('limit', '100')), 500))
                elif p.path == '/api/media-jobs':
                    result = list_media_jobs(
                        db, status=q.get('status', ''), group=q.get('group', ''),
                        limit=min(int(q.get('limit', '50')), 200),
                    )
                elif p.path == '/api/action-items':
                    result = manage_action_items(
                        db,
                        group=q.get('group', ''),
                        chat_type=q.get('chat_type', ''),
                        category=q.get('category', ''),
                        status=q.get('status', ''),
                        keyword=q.get('keyword', ''),
                        limit=min(int(q.get('limit', '100')), 500),
                    )
                elif p.path == '/api/briefings':
                    result = {'briefings': list_briefings(db, limit=min(int(q.get('limit', '20')), 100))}
                elif p.path == '/api/alerts':
                    result = list_alerts(
                        db,
                        unread_only=q.get('unread', '') in ('1', 'true', 'yes'),
                        group=q.get('group', ''),
                        severity=q.get('severity', ''),
                        limit=min(int(q.get('limit', '100')), 500),
                    )
                elif p.path == '/api/export':
                    result = export_messages(db, q.get('group', ''), q.get('day', ''))
                elif p.path == '/api/wechat/summary':
                    result = screen_summary(db, q.get('group', ''))
                elif p.path == '/api/wechat/search':
                    result = screen_search(db, q.get('group', ''), q.get('keyword', ''),
                                           q.get('offset', '0'), q.get('limit', '100'))
                elif p.path == '/api/coverage':
                    result = data_coverage(db, q.get('group', ''))
                elif p.path == '/api/report':
                    result = period_report(db, q.get('group', ''), q.get('period', ''), q.get('anchor', ''))
                elif p.path == '/api/boards':
                    result = build_boards(
                        db, q.get('group', ''),
                        chat_type=q.get('chat_type', ''),
                        start=q.get('start', ''), end=q.get('end', ''),
                        top_n=int(q.get('top_n', '20')),
                        anonymize=q.get('anonymize', '') in ('1', 'true', 'yes'),
                    )
                else:
                    return self.respond({'error': '接口不存在'}, 404)
                return self.respond(result)
            except Exception as exc:
                return self.respond({'error': str(exc)}, 400)
            finally:
                if db is not None:
                    db.close()
        if p.path in ('/favicon.ico', '/app-icon.svg'):
            svg_path = ROOT / 'icon.svg'
            svg = svg_path.read_bytes() if svg_path.is_file() else (
                b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
                b'<rect x="2" y="2" width="60" height="60" rx="15" fill="#171717"/>'
                b'<path d="M16 22a6 6 0 0 1 6-6h20a6 6 0 0 1 6 6v14a6 6 0 0 1-6 6H29l-8.5 6.5V42H22a6 6 0 0 1-6-6V22z" fill="none" stroke="#ffffff" stroke-width="3.2" stroke-linejoin="round"/>'
                b'<path d="M24 31v-3M32 33v-8M40 31v-5" stroke="#ffffff" stroke-width="3.2" stroke-linecap="round"/></svg>'
            )
            self.send_response(200)
            self.send_header('Content-Type', 'image/svg+xml')
            self._security_headers()
            self.send_header('Content-Length', str(len(svg)))
            self.end_headers()
            self.wfile.write(svg)
            return
        if p.path == '/app-icon.png':
            png_path = ROOT / 'docs' / 'assets' / 'wbot-hub.png'
            if png_path.is_file():
                data = png_path.read_bytes()
                self.send_response(200)
                self.send_header('Content-Type', 'image/png')
                self._security_headers()
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
        static = {
            '/': ('index.html', 'text/html'),
            '/style.css': ('style.css', 'text/css'),
            '/app.js': ('app.js', 'application/javascript'),
            '/manifest.json': ('manifest.json', 'application/manifest+json'),
            '/sw.js': ('sw.js', 'application/javascript'),
        }
        item = static.get(p.path)
        if not item:
            return self.respond({'error': '页面不存在'}, 404)
        name, content_type = item
        data = (ROOT / name).read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', content_type + '; charset=utf-8')
        self._security_headers()
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if not self._valid_host():
            return self.respond({'error': '无效的本机地址'}, 403)
        allowed = (
            '/api/import', '/api/adapters/import', '/api/demo', '/api/wechat/start', '/api/wechat/save',
            '/api/wechat/chats', '/api/wechat/sync-batch', '/api/wechat/quick-watch',
            '/api/settings', '/api/settings/pick-folder',
            '/api/backup', '/api/reports/start', '/api/reports/export-file', '/api/open-path',
            '/api/history/start', '/api/auto/config', '/api/topics',
            '/api/ai/config', '/api/ai/test', '/api/ai/summarize', '/api/ai/period-summary',
            '/api/ai/member-portrait', '/api/ai/prompt-bundle',
            '/api/ask', '/api/briefings/generate', '/api/briefings/push',
            '/api/action-items/create', '/api/action-items/update', '/api/action-items/push-github',
            '/api/conflicts/resolve',
            '/api/media-jobs/enqueue', '/api/media-jobs/submit',
            '/api/semantic/index', '/api/jobs/submit', '/api/jobs/cancel',
            '/api/ops/backup-rotate', '/api/ops/diagnostics', '/api/ops/db-verify',
            '/api/boards/export', '/api/monitor/config', '/api/monitor/test-webhook',
            '/api/sources/add', '/api/sources/toggle', '/api/sources/remove',
            '/api/sources/poll', '/api/alert-rules', '/api/alerts/read',
            '/api/shutdown',
        )
        if self.path not in allowed:
            return self.respond({'error': '接口不存在'}, 404)
        if not self._allow_post():
            return
        db = None
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length <= 0 or length > MAX_BODY:
                return self.respond({'error': '请求大小超出限制，最大 15 MB'}, 413)
            obj = json.loads(self.rfile.read(length))
            if not isinstance(obj, dict):
                raise ValueError('请求必须是 JSON 对象')
            if self.path == '/api/settings':
                return self.respond(save_gui_settings(obj))
            if self.path == '/api/settings/pick-folder':
                chosen = pick_folder_dialog()
                return self.respond({'path': chosen})
            if self.path == '/api/wechat/quick-watch':
                chat = str(obj.get('chat') or '').strip()
                if not chat:
                    raise ValueError('请选择或输入要持续监听的微信群聊或会话名称')
                if not os.environ.get('WBOT_WECHAT_DIR', '').strip():
                    raise ValueError('请先点击“自动检测微信目录”或选择本机微信文件夹')
                # Persist GUI authorization for this chat
                cur_chats = get_authorized_chats()
                if chat not in cur_chats:
                    cur_chats.append(chat)
                save_gui_settings({'authorized_chats': cur_chats})
                # Add or enable in persisted monitor sources directly (avoids ephemeral random-id lookup miss)
                interval = int(obj.get('interval_sec', 180) or 180)
                added = add_source(kind='wechat', name=chat, target=chat, interval_sec=interval, enabled=True)
                src_id = added['id']
                MONITOR.configure(enabled=True, desktop_notify=bool(obj.get('desktop_notify', True)))
                # Run immediate sync through MONITOR itself in a background thread to avoid competing with MONITOR's lock
                threading.Thread(
                    target=lambda sid=src_id: MONITOR.poll_once(force=True, source_id=sid),
                    name='wbot-quick-watch-poll', daemon=True,
                ).start()
                return self.respond({
                    'ok': True,
                    'chat': chat,
                    'source_id': src_id,
                    'monitor': MONITOR.status(),
                    'sync_job': None,
                    'message': f'已开启对「{chat}」的持续监听（每 {interval} 秒自动巡检并桌面提醒，正在同步最新消息）',
                })
            if self.path == '/api/wechat/chats':
                if not allow_any_chat():
                    return self.respond({'error': '未开启 --allow-all-chats，禁止枚举全部本机微信会话'}, 403)
                return self.respond(list_wechat_chats())
            if self.path == '/api/wechat/sync-batch':
                chats = obj.get('chats') or []
                return self.respond(sync_batch_chats(chats, incremental=bool(obj.get('incremental', True))))
            if self.path == '/api/adapters/import':
                db = connect()
                return self.respond(import_via_adapter(db, obj.get('format', ''), obj.get('data', ''), group_name=obj.get('group', '')))
            if self.path == '/api/ask':
                db = connect()
                return self.respond(ask_hub(
                    db, obj.get('question', ''),
                    group=obj.get('group', ''), chat_type=obj.get('chat_type', ''),
                    start=obj.get('start', ''), end=obj.get('end', ''),
                    top_k=int(obj.get('top_k', 25)), allow_remote=bool(obj.get('allow_remote', False)),
                ))
            if self.path == '/api/briefings/generate':
                db = connect()
                return self.respond(generate_briefing(
                    db, period=obj.get('period', 'day'), anchor=obj.get('anchor', ''),
                    group=obj.get('group', ''), use_llm=bool(obj.get('use_llm', False)),
                    allow_remote=bool(obj.get('allow_remote', False)),
                    agent_id=obj.get('agent_id', 'analyst'),
                    custom_prompt=obj.get('custom_prompt', ''),
                ))
            if self.path == '/api/briefings/push':
                url = str(obj.get('webhook_url') or '').strip()
                if not url:
                    with MONITOR.lock:
                        url = str(MONITOR.state.get('webhook_url') or '').strip()
                if not url:
                    raise ValueError('请先配置 Webhook 地址')
                db = connect()
                br = generate_briefing(
                    db, period=obj.get('period', 'day'), anchor=obj.get('anchor', ''),
                    group=obj.get('group', ''), use_llm=bool(obj.get('use_llm', False)),
                    allow_remote=bool(obj.get('allow_remote', False)),
                )
                ok = push_briefing_to_webhook(url, br)
                return self.respond({'ok': ok, 'briefing_id': br['id'], 'message': '简报已推送至 Webhook' if ok else 'Webhook 推送失败'})
            if self.path == '/api/action-items/push-github':
                db = connect()
                return self.respond(push_action_item_to_github(db, int(obj.get('id', 0)), obj.get('repo', '')))
            if self.path == '/api/semantic/index':
                if obj.get('async', False):
                    return self.respond(TASK_QUEUE.submit('semantic_index', {
                        'group': obj.get('group', ''),
                        'limit': int(obj.get('limit', 50000)),
                        'allow_remote': bool(obj.get('allow_remote', False)),
                    }))
                db = connect()
                return self.respond(build_semantic_index(
                    db, group=obj.get('group', ''), limit=int(obj.get('limit', 50000)),
                    allow_remote=bool(obj.get('allow_remote', False)),
                ))
            if self.path == '/api/jobs/submit':
                return self.respond(TASK_QUEUE.submit(obj.get('job_type', ''), obj.get('params') or {}, title=obj.get('title', '')))
            if self.path == '/api/jobs/cancel':
                return self.respond(TASK_QUEUE.cancel_job(obj.get('id', '')))
            if self.path == '/api/ops/backup-rotate':
                db = connect()
                return self.respond(rotate_backups(db, keep=int(obj.get('keep', 7))))
            if self.path == '/api/ops/diagnostics':
                return self.respond(export_diagnostic_bundle())
            if self.path == '/api/ops/db-verify':
                db = connect()
                return self.respond(verify_and_recover_db(db, rebuild_fts=bool(obj.get('rebuild_fts', False))))
            if self.path == '/api/action-items/create':
                db = connect()
                return self.respond(create_manual_action_item(
                    db, title=obj.get('title', ''), category=obj.get('category', 'todo'),
                    priority=obj.get('priority', 'medium'), group=obj.get('group', '个人待办'),
                    note=obj.get('note', ''),
                ))
            if self.path == '/api/action-items/update':
                db = connect()
                return self.respond(update_action_item(
                    db, obj.get('id'), status=obj.get('status'),
                    priority=obj.get('priority'), note=obj.get('note'), title=obj.get('title'),
                ))
            if self.path == '/api/conflicts/resolve':
                db = connect()
                return self.respond(resolve_conflict(db, obj.get('id'), obj.get('action', '')))
            if self.path == '/api/media-jobs/enqueue':
                db = connect()
                return self.respond(enqueue_media_jobs(
                    db, group=obj.get('group', ''), media_types=obj.get('media_types'),
                    limit=int(obj.get('limit', 200)),
                ))
            if self.path == '/api/media-jobs/submit':
                db = connect()
                return self.respond(submit_media_text(
                    db, obj.get('message_id'), obj.get('text', ''),
                    media_type=obj.get('media_type', ''), error=obj.get('error', ''),
                ))
            if self.path == '/api/monitor/test-webhook':
                url = str(obj.get('webhook_url') or '').strip()
                if not url:
                    with MONITOR.lock:
                        url = str(MONITOR.state.get('webhook_url') or '').strip()
                if not url:
                    raise ValueError('请先填写 Webhook 地址')
                from web_ingest import check_safe_remote_url
                check_safe_remote_url(url, allow_local=False)
                ok = test_webhook(url)
                return self.respond({'ok': ok, 'message': '测试通知已发送' if ok else 'Webhook 请求失败，请检查地址与连通性'})
            if self.path == '/api/wechat/start':
                return self.respond(JOBS.start(obj.get('group', ''), obj.get('delay', 10)))
            if self.path == '/api/wechat/save':
                return self.respond(JOBS.save(obj.get('id', ''), obj.get('lines')))
            if self.path == '/api/reports/start':
                return self.respond(REPORT_JOBS.start(obj.get('group', '')))
            if self.path == '/api/history/start':
                return self.respond(HISTORY_JOBS.start(obj.get('chat') or obj.get('group', '')))
            if self.path == '/api/auto/config':
                return self.respond(AUTO_REPORTS.set_enabled(obj.get('enabled')))
            if self.path == '/api/topics':
                return self.respond(save_custom_topics(obj.get('topics', {})))
            if self.path == '/api/ai/config':
                return self.respond(save_ai_config(obj))
            if self.path == '/api/ai/test':
                return self.respond(test_ai_connection(allow_remote=bool(obj.get('allow_remote', True))))
            if self.path == '/api/ai/summarize':
                db = connect()
                return self.respond(summarize_range(
                    db, obj.get('group', ''), obj.get('start', ''), obj.get('end', ''),
                    focus=obj.get('focus', ''), max_messages=obj.get('max_messages', 120),
                    allow_remote=bool(obj.get('allow_remote', False)),
                    agent_id=obj.get('agent_id', ''), custom_prompt=obj.get('custom_prompt', ''),
                ))
            if self.path == '/api/ai/period-summary':
                db = connect()
                return self.respond(summarize_period_ai(
                    db, obj.get('group', ''), obj.get('period', 'day'), obj.get('anchor', ''),
                    focus=obj.get('focus', ''), agent_id=obj.get('agent_id', 'analyst'),
                    custom_prompt=obj.get('custom_prompt', ''),
                    max_messages=int(obj.get('max_messages', 150)),
                    allow_remote=bool(obj.get('allow_remote', False)),
                ))
            if self.path == '/api/ai/member-portrait':
                db = connect()
                return self.respond(generate_member_portrait(
                    db, obj.get('group', ''), obj.get('member', ''),
                    focus=obj.get('focus', ''), agent_id=obj.get('agent_id', 'portrait_profiler'),
                    custom_prompt=obj.get('custom_prompt', ''),
                    max_messages=int(obj.get('max_messages', 120)),
                    allow_remote=bool(obj.get('allow_remote', False)),
                ))
            if self.path == '/api/ai/prompt-bundle':
                db = connect()
                return self.respond(build_agent_prompt_bundle(
                    db, group=obj.get('group', ''), period=obj.get('period', 'day'),
                    anchor=obj.get('anchor', ''), member=obj.get('member', ''),
                    agent_id=obj.get('agent_id', 'analyst'), custom_prompt=obj.get('custom_prompt', ''),
                    focus=obj.get('focus', ''), max_messages=int(obj.get('max_messages', 120)),
                ))
            if self.path == '/api/reports/export-file':
                fmt = str(obj.get('format') or 'md').strip().lower()
                title = str(obj.get('title') or '').strip()
                md = str(obj.get('markdown') or '').strip()
                meta = str(obj.get('meta') or '').strip()
                if not md:
                    db = connect()
                    grp = str(obj.get('group') or '').strip()
                    per = str(obj.get('period') or 'day').strip()
                    anc = str(obj.get('anchor') or '').strip()
                    rep = period_report(db, grp, per, anc)
                    md = report_to_markdown(rep)
                    title = title or f'{rep["group"]} · {rep["period"]} 周期报告 ({rep["start"]})'
                    meta = meta or f'周期：{rep["start"]} ~ {rep["end_exclusive"]} · 时区：{rep["timezone"]}'
                return self.respond(export_single_report_file(title or 'W-BOT Hub 报告', md, fmt=fmt, meta=meta))
            if self.path == '/api/open-path':
                raw_path = str(obj.get('path') or '').strip()
                if not raw_path:
                    raise ValueError('请提供路径')
                target = Path(raw_path).resolve()
                if not target.is_relative_to(DATA_ROOT):
                    raise ValueError('只能打开本工具数据目录内的文件或文件夹')
                folder = target if target.is_dir() else target.parent
                if sys.platform == 'win32':
                    if target.is_file():
                        subprocess.Popen(['explorer', '/select,', str(target)], env=_clean_browser_env())
                    else:
                        subprocess.Popen(['explorer', str(folder)], env=_clean_browser_env())
                return self.respond({'ok': True, 'path': str(target)})
            if self.path == '/api/boards/export':
                db = connect()
                return self.respond(export_boards_html(
                    db, obj.get('group', ''),
                    chat_type=obj.get('chat_type', ''),
                    anonymize=bool(obj.get('anonymize', False)),
                ))
            if self.path == '/api/monitor/config':
                return self.respond(MONITOR.configure(
                    enabled=obj.get('enabled'),
                    desktop_notify=obj.get('desktop_notify'),
                    webhook_url=obj.get('webhook_url'),
                    briefing_push_enabled=obj.get('briefing_push_enabled'),
                    briefing_push_time=obj.get('briefing_push_time'),
                ))
            if self.path == '/api/sources/add':
                return self.respond(add_source(
                    kind=obj.get('kind', ''),
                    name=obj.get('name', ''),
                    target=obj.get('target', ''),
                    interval_sec=obj.get('interval_sec', 180),
                    parser=obj.get('parser', 'auto'),
                    enabled=obj.get('enabled', True),
                ))
            if self.path == '/api/sources/toggle':
                return self.respond(update_source_status(obj.get('id', ''), enabled=bool(obj.get('enabled', True))))
            if self.path == '/api/sources/remove':
                return self.respond(remove_source(obj.get('id', '')))
            if self.path == '/api/sources/poll':
                return self.respond(MONITOR.poll_once(force=True, source_id=obj.get('id', '')))
            if self.path == '/api/alert-rules':
                return self.respond({'rules': save_alert_rules(obj.get('rules', []))})
            if self.path == '/api/alerts/read':
                db = connect()
                return self.respond(mark_alerts_read(db, obj.get('ids')))
            if self.path == '/api/shutdown':
                with HISTORY_JOBS.lock, REPORT_JOBS.lock, JOBS.lock:
                    if ((HISTORY_JOBS.job and HISTORY_JOBS.job['status'] == 'running') or
                            (REPORT_JOBS.job and REPORT_JOBS.job['status'] == 'running') or
                            (JOBS.job and JOBS.job['status'] in ('waiting', 'capturing', 'recognizing', 'saving'))):
                        raise ValueError('请等待正在进行的手动任务结束，再退出工具')
                self.respond({'message': '服务正在退出；进行中的自动任务会先完成。'})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            if self.path == '/api/backup':
                db = connect()
                return self.respond(backup_database(db))
            if self.path == '/api/demo':
                filename = 'sample.csv'
                data = (ROOT / filename).read_text(encoding='utf-8')
            else:
                filename = str(obj.get('filename', ''))
                data = obj.get('data', '')
                if not isinstance(data, str) or len(data.encode('utf-8')) > MAX_BODY:
                    raise ValueError('数据必须是文本，最大 15 MB')
            db = connect()
            return self.respond(import_data(db, filename, data))
        except PermissionError as exc:
            return self.respond({'error': str(exc)}, 403)
        except Exception as exc:
            return self.respond({'error': str(exc)}, 400)
        finally:
            if db is not None:
                db.close()


def main():
    from core import DATA_ROOT
    (DATA_ROOT / 'runtime' / 'tmp').mkdir(parents=True, exist_ok=True)
    apply_gui_settings_on_boot()
    host = '127.0.0.1'
    try:
        port = int(os.environ.get('WBOT_PORT', '8765'))
    except ValueError:
        raise SystemExit('WBOT_PORT 必须是 1 至 65535 的整数')
    if not 1 <= port <= 65535:
        raise SystemExit('WBOT_PORT 必须是 1 至 65535 的整数')
    db = connect()
    db.close()
    try:
        server = LocalThreadingHTTPServer((host, port), Handler)
    except OSError as exc:
        print('所选端口可能被占用：', exc, flush=True)
        sys.exit(1)
    print(f'\nW-BOT Hub v{APP_VERSION} 已启动：http://127.0.0.1:{port}', flush=True)
    print(f'数据目录：{DATA_ROOT}', flush=True)
    print(f'当前报告时区：{get_report_timezone()}', flush=True)
    if '--browser' in sys.argv:
        print('正在自动打开桌面应用窗口；按 Ctrl+C 退出。\n', flush=True)
    else:
        print('按 Ctrl+C 退出。\n', flush=True)
    log_event('server_started', component='http', port=port, timezone=get_report_timezone())
    AUTO_REPORTS.start()
    MONITOR.start()
    TASK_QUEUE.start()
    if '--browser' in sys.argv:
        open_isolated_browser(f'http://{host}:{port}')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        TASK_QUEUE.stop(timeout=5)
        MONITOR.stop(timeout=10)
        AUTO_REPORTS.stop(timeout=310)
        server.server_close()


if __name__ == '__main__':
    main()
