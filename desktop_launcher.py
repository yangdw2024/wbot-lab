"""Single-executable Windows desktop launcher for W-BOT Hub (zero Node/Python setup required)."""
from __future__ import annotations

import argparse
import os
import socket
import sys
from pathlib import Path


def _default_data_dir() -> Path:
    if getattr(sys, 'frozen', False):
        exe_dir = Path(sys.executable).resolve().parent
        # Portable mode if marker exists beside executable, otherwise use %LOCALAPPDATA%\W-BOT-Hub
        if (exe_dir / 'portable.flag').is_file():
            return exe_dir / 'wbot-data'
    base = os.environ.get('LOCALAPPDATA') or str(Path.home())
    return (Path(base) / 'W-BOT-Hub').resolve()


def _pick_free_port(preferred: int) -> int:
    for port in (preferred, *range(preferred + 1, min(preferred + 20, 65535))):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(('127.0.0.1', port))
                return port
            except OSError:
                continue
    return preferred


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog='W-BOT-Hub',
        description='W-BOT Hub v1.0.0 — Local-first Windows intelligence workbench (standalone launcher).',
    )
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

    data_dir = Path(args.data_dir or os.environ.get('WBOT_DATA_DIR') or _default_data_dir()).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    os.environ['WBOT_DATA_DIR'] = str(data_dir)
    os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
    if args.wechat_dir:
        os.environ['WBOT_WECHAT_DIR'] = str(Path(args.wechat_dir).resolve())
    if args.account:
        os.environ['WBOT_WECHAT_ACCOUNT'] = args.account
    if args.chat:
        import json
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

    if args.mode == 'worker':
        import wechat_reader_worker
        wechat_reader_worker.main()
        return

    if args.mode == 'mcp':
        import mcp_server
        mcp_server.main()
        return

    if args.mode == 'doctor':
        import json
        from tray_app import run_doctor
        res = run_doctor(wechat_dir=args.wechat_dir)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if not res['ok']:
            sys.exit(1)
        return

    if args.mode == 'diagnostics':
        import json
        from ops import export_diagnostic_bundle
        res = export_diagnostic_bundle()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return

    port = _pick_free_port(args.port)
    os.environ['WBOT_PORT'] = str(port)

    if args.mode == 'tray':
        from tray_app import run_tray
        run_tray(port=port, open_browser=not args.no_browser)
        return

    # Default desktop double-click experience: start local server & open isolated browser automatically
    import local_app
    if not args.no_browser and '--browser' not in sys.argv:
        sys.argv.append('--browser')
    local_app.main()


if __name__ == '__main__':
    main()
