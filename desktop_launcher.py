"""Single-executable Windows desktop launcher for W-BOT Hub (zero Node/Python setup required)."""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import socket
import sys
import traceback
import urllib.request
from pathlib import Path


def _is_writable_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / '.wbot_write_probe'
        probe.write_text('ok', encoding='utf-8')
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _resolve_data_dir(explicit: str = '') -> Path:
    """Choose a guaranteed-writable data directory without crashing on locked %LOCALAPPDATA%."""
    if explicit:
        target = Path(explicit).resolve()
        target.mkdir(parents=True, exist_ok=True)
        return target

    candidates: list[Path] = []
    exe_dir = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
    if (exe_dir / 'portable.flag').is_file():
        candidates.append(exe_dir / 'wbot-data')
    local_app = os.environ.get('LOCALAPPDATA', '').strip()
    if local_app:
        candidates.append(Path(local_app) / 'W-BOT-Hub')
    # Fallback beside the executable (works great on non-system drives when C:\Users\...\AppData is restricted)
    if (exe_dir / 'wbot-data') not in candidates:
        candidates.append(exe_dir / 'wbot-data')
    candidates.append(Path.home() / 'W-BOT-Hub-Data')
    tmp_base = os.environ.get('TEMP', '').strip() or os.environ.get('TMP', '').strip()
    if tmp_base:
        candidates.append(Path(tmp_base) / 'W-BOT-Hub-Data')

    errors: list[str] = []
    for cand in candidates:
        resolved = cand.resolve()
        if _is_writable_dir(resolved):
            return resolved
        errors.append(str(resolved))
    raise PermissionError('无法创建可写的数据目录，已尝试：' + ' ; '.join(errors))


def _is_wbot_running_on(port: int) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f'http://127.0.0.1:{port}/api/session', timeout=0.6) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            return isinstance(data, dict) and 'token' in data
    except Exception:
        return False


def _pick_free_port(preferred: int) -> int:
    for port in (preferred, *range(preferred + 1, min(preferred + 30, 65535))):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(('127.0.0.1', port))
                return port
            except OSError:
                continue
    return preferred


def _show_fatal_error(exc: BaseException) -> None:
    tb = traceback.format_exc()
    sys.stderr.write(tb + '\n')
    log_targets = []
    if getattr(sys, 'frozen', False):
        log_targets.append(Path(sys.executable).resolve().parent / 'wbot_launch_error.log')
    tmp_base = os.environ.get('TEMP', '').strip()
    if tmp_base:
        log_targets.append(Path(tmp_base) / 'wbot_launch_error.log')
    saved_log = ''
    for p in log_targets:
        try:
            p.write_text(tb, encoding='utf-8')
            saved_log = str(p)
            break
        except OSError:
            continue
    if sys.platform == 'win32' and getattr(sys, 'frozen', False):
        try:
            msg = f'W-BOT Hub 启动失败：\n\n{exc}'
            if saved_log:
                msg += f'\n\n详细日志已保存至：\n{saved_log}'
            ctypes.windll.user32.MessageBoxW(0, msg, 'W-BOT Hub 启动错误', 0x10)
        except Exception:
            pass


APP_VERSION = '1.2.0'


def _run(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog='W-BOT-Hub',
        description=f'W-BOT Hub v{APP_VERSION} — Local-first Windows intelligence workbench (standalone launcher).',
    )
    parser.add_argument('-v', '--version', action='version', version=f'W-BOT Hub v{APP_VERSION}')
    parser.add_argument('--mode', choices=['web', 'tray', 'mcp', 'doctor', 'diagnostics', 'worker'], default='web')
    parser.add_argument('--data-dir', default='')
    parser.add_argument('--wechat-dir', default='')
    parser.add_argument('--account', default='')
    parser.add_argument('--chat', action='append', default=[])
    parser.add_argument('--allow-all-chats', action='store_true')
    parser.add_argument('--enable-live-sync', action='store_true')
    parser.add_argument('--watch', action='store_true')
    parser.add_argument('--timezone', default='')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--no-browser', action='store_true')
    args, _ = parser.parse_known_args(argv)

    data_dir = _resolve_data_dir(args.data_dir or os.environ.get('WBOT_DATA_DIR', '').strip())
    os.environ['WBOT_DATA_DIR'] = str(data_dir)
    os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
    if args.mode in ('web', 'tray'):
        os.environ['WBOT_DESKTOP_GUI'] = '1'
    if args.wechat_dir:
        os.environ['WBOT_WECHAT_DIR'] = str(Path(args.wechat_dir).resolve())
    if args.account:
        os.environ['WBOT_WECHAT_ACCOUNT'] = args.account
    if args.chat:
        os.environ['WBOT_CHATS'] = json.dumps(args.chat, ensure_ascii=False)
        os.environ['WBOT_GROUP'] = args.chat[0]
    if args.allow_all_chats:
        os.environ['WBOT_ALLOW_ANY_CHAT'] = '1'
    if args.enable_live_sync:
        os.environ['WBOT_MCP_LIVE_SYNC'] = '1'
    if args.watch:
        os.environ['WBOT_MONITOR'] = '1'
    if args.timezone:
        os.environ['WBOT_TIMEZONE'] = args.timezone
    elif args.mode in ('web', 'tray') and not os.environ.get('WBOT_TIMEZONE'):
        os.environ['WBOT_TIMEZONE'] = 'Asia/Shanghai'

    if args.mode == 'worker':
        import wechat_reader_worker
        wechat_reader_worker.main()
        return

    if args.mode == 'mcp':
        import mcp_server
        mcp_server.main()
        return

    if args.mode == 'doctor':
        from tray_app import run_doctor
        res = run_doctor(wechat_dir=args.wechat_dir)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if not res['ok']:
            sys.exit(1)
        return

    if args.mode == 'diagnostics':
        from ops import export_diagnostic_bundle
        res = export_diagnostic_bundle()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return

    # Single-instance convenience: if W-BOT Hub is already running on the preferred port, open the window synchronously!
    if args.mode in ('web', 'tray') and not args.no_browser and _is_wbot_running_on(args.port):
        import local_app
        url = f'http://127.0.0.1:{args.port}/'
        print(f'W-BOT Hub 已在 {url} 运行，正在打开应用窗口…', flush=True)
        local_app._launch_browser_now(url)
        return

    port = _pick_free_port(args.port)
    os.environ['WBOT_PORT'] = str(port)

    if args.mode == 'tray':
        from tray_app import run_tray
        run_tray(port=port, open_browser=not args.no_browser)
        return

    import local_app
    if not args.no_browser and '--browser' not in sys.argv:
        sys.argv.append('--browser')
    local_app.main()


def main(argv: list[str] | None = None) -> None:
    # Under pythonw.exe or --noconsole frozen executables, sys.stdout/stderr can be None.
    # Redirect them to os.devnull so HTTP request logging & print() never crash with AttributeError.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, 'w', encoding='utf-8')
    if sys.stderr is None:
        sys.stderr = open(os.devnull, 'w', encoding='utf-8')
    try:
        _run(argv)
    except (KeyboardInterrupt, SystemExit):
        raise
    except Exception as exc:
        _show_fatal_error(exc)
        sys.exit(1)


if __name__ == '__main__':
    main()
