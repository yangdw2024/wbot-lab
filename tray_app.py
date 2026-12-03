"""Environment health diagnostics (`wbot-hub doctor`) and optional Windows tray daemon."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path

from core import DATA_ROOT, connect, get_report_timezone


def run_doctor(*, wechat_dir: str = '') -> dict:
    checks = []
    # 1. Python version
    checks.append({
        'name': 'python_version',
        'ok': sys.version_info >= (3, 10),
        'detail': f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}',
    })
    # 2. Required/optional modules
    for mod, required in (('cryptography', False), ('zstandard', False), ('zoneinfo', True), ('PIL', False), ('mcp', False)):
        found = importlib.util.find_spec(mod) is not None
        checks.append({'name': f'pkg:{mod}', 'ok': found or not required, 'required': required, 'installed': found})

    # 3. Data directory writable & DB health
    try:
        db = connect()
        integrity = db.execute('PRAGMA quick_check').fetchone()[0]
        msg_cnt = db.execute('SELECT COUNT(*) FROM messages').fetchone()[0]
        fts_ok = db.execute("SELECT 1 FROM sqlite_master WHERE name='messages_fts'").fetchone() is not None
        open_conflicts = db.execute("SELECT COUNT(*) FROM sync_conflicts WHERE resolution='open'").fetchone()[0]
        pending_media = db.execute("SELECT COUNT(*) FROM media_jobs WHERE status='pending'").fetchone()[0]
        db.close()
        checks.append({
            'name': 'database',
            'ok': integrity == 'ok',
            'detail': f'quick_check={integrity}, messages={msg_cnt}, fts5={fts_ok}, open_conflicts={open_conflicts}, pending_media={pending_media}',
        })
    except Exception as exc:
        checks.append({'name': 'database', 'ok': False, 'detail': str(exc)})

    # 4. Leftover wechat temp sessions
    tmp_dir = DATA_ROOT / 'runtime' / 'wechat_tmp'
    leftover = [p.name for p in tmp_dir.iterdir() if p.is_dir() and p.name.startswith('session_')] if tmp_dir.is_dir() else []
    checks.append({'name': 'wechat_tmp_clean', 'ok': len(leftover) == 0, 'detail': f'leftover={len(leftover)}'})

    # 5. WeChat dir & account uniqueness + running process check
    try:
        from wechat_snapshot import find_weixin_pids
        pids = find_weixin_pids()
        checks.append({'name': 'wechat_process', 'ok': True, 'detail': f'running={bool(pids)}, pids={len(pids)}'})
    except Exception as exc:
        checks.append({'name': 'wechat_process', 'ok': False, 'detail': repr(exc)})

    wdir = (wechat_dir or os.environ.get('WBOT_WECHAT_DIR', '')).strip()
    if wdir:
        try:
            from wechat_snapshot import discover_account, list_wechat_accounts
            accounts = list_wechat_accounts(wdir)
            acct, _, shards = discover_account(wdir)
            checks.append({
                'name': 'wechat_account',
                'ok': True,
                'detail': f'account={acct.name}, shards={len(shards)}, total_accounts={len(accounts)}',
            })
        except Exception as exc:
            checks.append({'name': 'wechat_account', 'ok': False, 'detail': str(exc)})
    else:
        checks.append({'name': 'wechat_account', 'ok': True, 'detail': 'skipped (no --wechat-dir)'})

    # 6. Timezone
    try:
        tz = get_report_timezone()
        checks.append({'name': 'timezone', 'ok': True, 'detail': tz})
    except Exception as exc:
        checks.append({'name': 'timezone', 'ok': False, 'detail': str(exc)})

    all_ok = all(c['ok'] for c in checks)
    return {'ok': all_ok, 'data_dir': str(DATA_ROOT), 'checks': checks}


def run_tray(*, port: int = 8765, open_browser: bool = False) -> None:
    """Run local HTTP server + intelligence monitor with Windows tray integration when available."""
    import threading
    import local_app
    from http.server import ThreadingHTTPServer

    local_app.MONITOR.configure(enabled=True)
    server = ThreadingHTTPServer(('127.0.0.1', port), local_app.Handler)
    local_app.AUTO_REPORTS.start()
    local_app.MONITOR.start()
    url = f'http://127.0.0.1:{port}'
    print(f'W-BOT Hub Tray Daemon running at {url}')
    if open_browser:
        local_app.open_isolated_browser(url)

    try:
        import pystray
        from PIL import Image, ImageDraw
    except ImportError:
        print('提示：未安装 pystray/Pillow，已自动以无头守护进程模式运行（按 Ctrl+C 退出）。')
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            local_app.MONITOR.stop(timeout=10)
            local_app.AUTO_REPORTS.stop(timeout=310)
            server.server_close()
        return

    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    img = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([4, 4, 60, 60], radius=14, fill=(23, 23, 23, 255))
    draw.rounded_rectangle([14, 15, 50, 42], radius=7, outline=(255, 255, 255, 255), width=3)
    draw.rectangle([23, 26, 26, 34], fill=(255, 255, 255, 255))
    draw.rectangle([30, 22, 33, 35], fill=(255, 255, 255, 255))
    draw.rectangle([37, 25, 40, 34], fill=(255, 255, 255, 255))

    def on_open(icon, item):
        local_app.open_isolated_browser(url)

    def on_poll(icon, item):
        threading.Thread(target=lambda: local_app.MONITOR.poll_once(force=True), daemon=True).start()

    def on_quit(icon, item):
        icon.stop()
        server.shutdown()

    menu = pystray.Menu(
        pystray.MenuItem('打开 W-BOT Hub 看板', on_open, default=True),
        pystray.MenuItem('立即巡检全部信息源', on_poll),
        pystray.MenuItem('退出后台守护', on_quit),
    )
    icon = pystray.Icon('wbot-hub', img, 'W-BOT Hub', menu)
    try:
        icon.run()
    finally:
        local_app.MONITOR.stop(timeout=10)
        local_app.AUTO_REPORTS.stop(timeout=310)
        server.server_close()


def main():
    parser = argparse.ArgumentParser(description='W-BOT Hub diagnostics & tray daemon.')
    parser.add_argument('cmd', choices=['doctor', 'diagnostics', 'tray'])
    parser.add_argument('--wechat-dir', default='')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--browser', action='store_true')
    args = parser.parse_args()
    if args.cmd == 'doctor':
        res = run_doctor(wechat_dir=args.wechat_dir)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if not res['ok']:
            sys.exit(1)
    elif args.cmd == 'diagnostics':
        from ops import export_diagnostic_bundle
        res = export_diagnostic_bundle()
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == 'tray':
        run_tray(port=args.port, open_browser=args.browser)


if __name__ == '__main__':
    main()
