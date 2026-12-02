"""Build standalone portable Windows desktop bundle for W-BOT Hub using PyInstaller."""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DATA_FILES = [
    ('index.html', '.'),
    ('style.css', '.'),
    ('app.js', '.'),
    ('manifest.json', '.'),
    ('sw.js', '.'),
    ('icon.svg', '.'),
    ('docs/assets/wbot-hub.ico', 'docs/assets'),
    ('docs/assets/wbot-hub.png', 'docs/assets'),
    ('sample.csv', '.'),
    ('DISCLOSURE', '.'),
    ('LICENSE', '.'),
    ('vendor/wechat_db_source/db.py', 'vendor/wechat_db_source'),
    ('vendor/wechat_db_source/LICENSE', 'vendor/wechat_db_source'),
    ('vendor/wechat_db_source/SOURCE.md', 'vendor/wechat_db_source'),
]

HIDDEN_IMPORTS = [
    'local_app',
    'mcp_server',
    'tray_app',
    'wechat_reader_worker',
    'wechat_capture',
    'wechat_source',
    'wechat_snapshot',
    'wechat_ingest',
    'wechat_msg_parser',
    'wechat_crypto_guard',
    'wal_guard',
    'semantic_search',
    'task_queue',
    'ops',
    'plugins',
    'media_pipeline',
    'adapters',
    'ai_summary',
    'briefing',
    'visual_boards',
    'monitor',
    'sources',
    'web_ingest',
    'auto_reports',
    'report_export',
    'reports',
    'zoneinfo',
    'tzdata',
    'cryptography',
    'zstandard',
]

EXCLUDED_MODULES = [
    'paddleocr', 'paddle', 'paddlex', 'langchain', 'langchain_core', 'langchain_community',
    'transformers', 'modelscope', 'datasets', 'huggingface_hub', 'tokenizers', 'accelerate',
    'torch', 'torchvision', 'torchaudio', 'torchao', 'triton', 'bitsandbytes',
    'tensorflow', 'keras', 'librosa', 'soundfile', 'av', 'pydub', 'pdfminer', 'pypdfium2',
    'matplotlib', 'scipy', 'pandas', 'pyarrow', 'numba', 'llvmlite', 'h5py', 'shapely', 'jieba',
    'sklearn', 'scikit-learn', 'cv2', 'onnxruntime', 'faster_whisper', 'whisper',
    'rapidocr_onnxruntime', 'PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'qtpy',
    'tkinter', 'IPython', 'jupyter', 'notebook', 'pytest', 'sphinx', 'sqlalchemy',
    'openpyxl', 'lxml', 'docx', 'bokeh', 'plotly', 'seaborn', 'statsmodels', 'sympy',
    'mcp', 'uvicorn', 'fastapi', 'starlette', 'pydantic', 'anyio', 'httpx', 'opentelemetry',
]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _safe_rmtree(path: Path) -> None:
    for attempt in range(5):
        if not path.exists():
            return
        try:
            shutil.rmtree(path)
            return
        except OSError:
            if attempt == 4:
                raise
            time.sleep(0.5)


def build_bundle(out_dir: Path, *, onefile: bool = False) -> dict:
    out_dir = out_dir.resolve()
    work_dir = out_dir / 'pyinstaller_work'
    dist_dir = out_dir / 'dist'
    spec_dir = out_dir / 'spec'
    for d in (work_dir, dist_dir, spec_dir):
        _safe_rmtree(d)
        d.mkdir(parents=True, exist_ok=True)

    sep = ';' if sys.platform == 'win32' else ':'
    ico = ROOT / 'docs' / 'assets' / 'wbot-hub.ico'
    cmd = [
        sys.executable, '-m', 'PyInstaller',
        '--noconfirm',
        '--clean',
        '--name', 'W-BOT-Hub',
        '--distpath', str(dist_dir),
        '--workpath', str(work_dir),
        '--specpath', str(spec_dir),
        '--paths', str(ROOT),
        '--collect-data', 'tzdata',
        '--onefile' if onefile else '--onedir',
    ]
    if ico.is_file():
        cmd.extend(['--icon', str(ico)])
    for src_rel, dst_rel in DATA_FILES:
        src = ROOT / src_rel
        if src.is_file():
            cmd.extend(['--add-data', f'{src}{sep}{dst_rel}'])
    for mod in HIDDEN_IMPORTS:
        cmd.extend(['--hidden-import', mod])
    for excl in EXCLUDED_MODULES:
        cmd.extend(['--exclude-module', excl])
    cmd.append(str(ROOT / 'desktop_launcher.py'))

    proc = subprocess.run(cmd, cwd=str(ROOT), check=False)
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)

    exe_path = (dist_dir / 'W-BOT-Hub.exe') if onefile else (dist_dir / 'W-BOT-Hub' / 'W-BOT-Hub.exe')
    if not exe_path.is_file():
        raise RuntimeError(f'Expected executable not found: {exe_path}')

    # Write portable.flag and one-click launcher directly alongside W-BOT-Hub.exe so direct double-click works out of the box
    bundle_dir = exe_path.parent
    (bundle_dir / 'portable.flag').write_text(
        'Store wbot-data alongside W-BOT-Hub.exe when this file exists.\n', encoding='utf-8'
    )
    (bundle_dir / 'Start-WBOT-Hub.bat').write_text(
        '@echo off\r\ncd /d "%~dp0"\r\nstart "" "%~dp0W-BOT-Hub.exe" --watch\r\n', encoding='utf-8'
    )

    # Package portable zip with SHA256SUMS.txt for GitHub Releases distribution
    zip_path = out_dir / 'W-BOT-Hub-win64-portable.zip'
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        if onefile:
            zf.write(exe_path, 'W-BOT-Hub/W-BOT-Hub.exe')
            zf.write(bundle_dir / 'portable.flag', 'W-BOT-Hub/portable.flag')
            zf.write(bundle_dir / 'Start-WBOT-Hub.bat', 'W-BOT-Hub/Start-WBOT-Hub.bat')
        else:
            bundle_root = dist_dir / 'W-BOT-Hub'
            for item in sorted(bundle_root.rglob('*')):
                if item.is_file():
                    zf.write(item, f'W-BOT-Hub/{item.relative_to(bundle_root).as_posix()}')

    sha = _sha256(zip_path)
    (out_dir / 'SHA256SUMS.txt').write_text(f'{sha}  {zip_path.name}\n', encoding='utf-8')
    return {
        'exe_path': str(exe_path),
        'zip_path': str(zip_path),
        'zip_size_mb': round(zip_path.stat().st_size / (1024 * 1024), 2),
        'sha256': sha,
    }


def main():
    parser = argparse.ArgumentParser(description='Build portable Windows desktop package for W-BOT Hub.')
    parser.add_argument('--out-dir', required=True, help='Output directory outside the git repo.')
    parser.add_argument('--onefile', action='store_true', help='Build single-file exe instead of faster onedir bundle.')
    args = parser.parse_args()
    import json
    result = build_bundle(Path(args.out_dir), onefile=args.onefile)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
