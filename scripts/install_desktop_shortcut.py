"""Create a zero-console, zero-CLI Windows Desktop Shortcut (.lnk) and crisp app icon for W-BOT Hub."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def generate_app_icon(out_ico: Path) -> Path:
    """Generate a crisp Indigo gradient rounded-square 'W' Windows .ico file."""
    out_ico.parent.mkdir(parents=True, exist_ok=True)
    from PIL import Image, ImageDraw, ImageFont

    size = 256
    img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Indigo gradient vertical fill inside rounded rectangle mask
    mask = Image.new('L', (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([12, 12, size - 12, size - 12], radius=56, fill=255)
    grad = Image.new('RGBA', (size, size))
    gdraw = ImageDraw.Draw(grad)
    for y in range(size):
        t = y / (size - 1)
        r = int(79 + (99 - 79) * t)
        g = int(70 + (102 - 70) * t)
        b = int(229 + (241 - 229) * t)
        gdraw.line([(0, y), (size, y)], fill=(r, g, b, 255))
    img.paste(grad, (0, 0), mask)

    # Draw crisp white 'W' polygon (font-independent, razor sharp at every icon size)
    w_pts = [
        (56, 76), (82, 76), (102, 152), (120, 96), (136, 96),
        (154, 152), (174, 76), (200, 76), (168, 186), (144, 186),
        (128, 132), (112, 186), (88, 186),
    ]
    draw.polygon(w_pts, fill=(255, 255, 255, 255))
    img.save(out_ico, format='ICO', sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    return out_ico


def _find_pythonw() -> Path:
    exe = Path(sys.executable).resolve()
    pw = exe.with_name('pythonw.exe')
    return pw if pw.is_file() else exe


def install_shortcut(*, data_dir: str = '', shortcut_dir: str = '') -> dict:
    """Create a zero-console Windows .lnk shortcut using signed pythonw.exe + desktop_launcher.py."""
    if sys.platform != 'win32':
        raise RuntimeError('桌面快捷方式安装仅支持 Windows')
    ico_path = generate_app_icon(ROOT / 'docs' / 'assets' / 'wbot-hub.ico')
    pythonw = _find_pythonw()
    launcher = ROOT / 'desktop_launcher.py'
    args = f'-B "{launcher}" --mode web'
    if data_dir:
        args += f' --data-dir "{Path(data_dir).resolve()}"'

    dest_dir = Path(shortcut_dir).resolve() if shortcut_dir else (Path.home() / 'Desktop')
    dest_dir.mkdir(parents=True, exist_ok=True)
    lnk_path = dest_dir / 'W-BOT Hub.lnk'

    ps = (
        "$ws = New-Object -ComObject WScript.Shell; "
        "$sc = $ws.CreateShortcut($env:WBOT_LNK_PATH); "
        "$sc.TargetPath = $env:WBOT_LNK_TARGET; "
        "$sc.Arguments = $env:WBOT_LNK_ARGS; "
        "$sc.WorkingDirectory = $env:WBOT_LNK_WORKDIR; "
        "$sc.IconLocation = $env:WBOT_LNK_ICON; "
        "$sc.Description = 'W-BOT Hub — 本地微信与多源情报工作台'; "
        "$sc.Save()"
    )
    env = os.environ.copy()
    env.update({
        'WBOT_LNK_PATH': str(lnk_path),
        'WBOT_LNK_TARGET': str(pythonw),
        'WBOT_LNK_ARGS': args,
        'WBOT_LNK_WORKDIR': str(ROOT),
        'WBOT_LNK_ICON': str(ico_path),
    })
    proc = subprocess.run(
        ['powershell', '-NoProfile', '-Command', ps],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode('utf-8', errors='replace'))
    return {
        'ok': True,
        'shortcut': str(lnk_path),
        'target': str(pythonw),
        'arguments': args,
        'icon': str(ico_path),
    }


def main():
    parser = argparse.ArgumentParser(description='Install a zero-console Windows Desktop Shortcut for W-BOT Hub.')
    parser.add_argument('--data-dir', default='', help='Optional fixed data directory for the shortcut.')
    parser.add_argument('--shortcut-dir', default='', help='Target folder for W-BOT Hub.lnk (default: Desktop).')
    args = parser.parse_args()
    import json
    print(json.dumps(install_shortcut(data_dir=args.data_dir, shortcut_dir=args.shortcut_dir), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
