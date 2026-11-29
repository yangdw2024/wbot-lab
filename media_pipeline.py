"""Local-first media transcription/OCR job queue and FTS5 write-back pipeline."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from core import tokenize_cjk_bigrams

MEDIA_KINDS = ('语音', '图片', '视频', 'voice', 'audio', 'image', 'video')
AUDIO_EXTS = {'.wav', '.mp3', '.m4a', '.ogg', '.flac', '.aac', '.webm', '.opus'}
IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff'}


def _normalize_media_type(kind: str) -> str:
    low = str(kind or '').strip().lower()
    if any(k in low for k in ('语音', 'voice', 'audio')):
        return 'audio'
    if any(k in low for k in ('图片', 'image', 'photo', 'img')):
        return 'image'
    if any(k in low for k in ('视频', 'video')):
        return 'video'
    return low or 'media'


def enqueue_media_jobs(conn, *, group: str = '', media_types: list[str] | None = None, limit: int = 200) -> dict:
    """Scan messages for untranscribed audio/image/video rows and queue them in media_jobs."""
    limit = min(max(int(limit), 1), 1000)
    cond = [
        "m.media_text IS NULL",
        "m.id NOT IN (SELECT message_id FROM media_jobs)",
    ]
    values: list = []
    if group:
        cond.append('(m.chat_key=? OR m.group_name=?)')
        values.extend([group, group])

    allowed_kinds = tuple(MEDIA_KINDS)
    ph = ','.join('?' for _ in allowed_kinds)
    cond.append(f'm.kind IN ({ph})')
    values.extend(allowed_kinds)

    sql = (
        'SELECT m.id, m.chat_key, m.group_name, m.kind FROM messages m '
        'WHERE ' + ' AND '.join(cond) + ' ORDER BY m.id DESC LIMIT ?'
    )
    rows = conn.execute(sql, values + [limit]).fetchall()
    filter_types = {str(t).strip().lower() for t in (media_types or []) if str(t).strip()}
    now = datetime.now().astimezone().isoformat(timespec='seconds')
    queued = 0
    with conn:
        for r in rows:
            mtype = _normalize_media_type(r['kind'])
            if filter_types and mtype not in filter_types:
                continue
            conn.execute(
                'INSERT OR IGNORE INTO media_jobs(message_id, chat_key, media_type, status, created_at, updated_at) '
                "VALUES (?, ?, ?, 'pending', ?, ?)",
                (int(r['id']), r['chat_key'] or r['group_name'], mtype, now, now),
            )
            queued += 1
    return {'queued': queued, 'scanned': len(rows)}


def list_media_jobs(conn, *, status: str = '', group: str = '', limit: int = 50) -> dict:
    """List queued media transcription/OCR jobs with status summary."""
    limit = min(max(int(limit), 1), 500)
    cond = []
    values: list = []
    if status:
        cond.append('j.status=?')
        values.append(status)
    if group:
        cond.append('(j.chat_key=? OR m.group_name=?)')
        values.extend([group, group])
    where = 'WHERE ' + ' AND '.join(cond) if cond else ''
    sql = (
        'SELECT j.id, j.message_id, j.chat_key, j.media_type, j.status, j.result_text, j.error, '
        'j.created_at, j.updated_at, m.group_name, m.sender, m.ts, m.kind, m.content, m.media_meta '
        'FROM media_jobs j LEFT JOIN messages m ON m.id = j.message_id '
        f'{where} ORDER BY j.id DESC LIMIT ?'
    )
    items = [dict(r) for r in conn.execute(sql, values + [limit])]
    counts = {
        r['status']: r['c']
        for r in conn.execute('SELECT status, COUNT(*) AS c FROM media_jobs GROUP BY status')
    }
    return {'jobs': items, 'counts': counts, 'total': sum(counts.values())}


def submit_media_text(
    conn,
    message_id: int,
    result_text: str = '',
    *,
    media_type: str = '',
    error: str = '',
) -> dict:
    """Write transcribed/OCR text back to messages.media_text and refresh FTS5 tokens."""
    mid = int(message_id)
    row = conn.execute(
        'SELECT id, chat_key, group_name, kind, content, content_status FROM messages WHERE id=?',
        (mid,),
    ).fetchone()
    if not row:
        raise ValueError(f'未找到消息 ID #{mid}')

    now = datetime.now().astimezone().isoformat(timespec='seconds')
    mtype = media_type or _normalize_media_type(row['kind'])
    clean_text = str(result_text or '').strip()
    clean_err = str(error or '').strip()
    status = 'failed' if clean_err and not clean_text else 'done'

    with conn:
        if status == 'done':
            parts = []
            if row['content_status'] == 'provided_text' and row['content']:
                parts.append(str(row['content']))
            if clean_text:
                parts.append(clean_text)
            fts_tok = tokenize_cjk_bigrams('\n'.join(parts))
            conn.execute(
                'UPDATE messages SET media_text=?, fts_tokens=? WHERE id=?',
                (clean_text, fts_tok, mid),
            )
        existing = conn.execute('SELECT id FROM media_jobs WHERE message_id=?', (mid,)).fetchone()
        if existing:
            conn.execute(
                'UPDATE media_jobs SET status=?, result_text=?, error=?, updated_at=? WHERE message_id=?',
                (status, clean_text or None, clean_err or None, now, mid),
            )
            job_id = int(existing['id'])
        else:
            cur = conn.execute(
                'INSERT INTO media_jobs(message_id, chat_key, media_type, status, result_text, error, created_at, updated_at) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (mid, row['chat_key'] or row['group_name'], mtype, status, clean_text or None, clean_err or None, now, now),
            )
            job_id = int(cur.lastrowid)

    return {
        'job_id': job_id,
        'message_id': mid,
        'status': status,
        'media_type': mtype,
        'result_length': len(clean_text),
        'error': clean_err or None,
    }


def transcribe_local_file(file_path: str | Path, *, engine: str = 'auto') -> dict:
    """Optionally transcribe a local audio/image file using locally installed offline engines."""
    path = Path(file_path).resolve(strict=True)
    if not path.is_file():
        raise ValueError('媒体文件不存在：' + str(path))
    ext = path.suffix.lower()

    if ext in AUDIO_EXTS:
        if engine in ('auto', 'faster-whisper'):
            try:
                from faster_whisper import WhisperModel  # type: ignore
                model = WhisperModel('base', device='cpu', compute_type='int8')
                segments, _ = model.transcribe(str(path), vad_filter=True)
                text = ' '.join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
                return {'engine': 'faster-whisper', 'media_type': 'audio', 'text': text}
            except ImportError:
                if engine == 'faster-whisper':
                    raise RuntimeError('未安装 faster-whisper，请先 pip install faster-whisper')
        if engine in ('auto', 'whisper'):
            try:
                import whisper  # type: ignore
                model = whisper.load_model('base')
                res = model.transcribe(str(path))
                return {'engine': 'whisper', 'media_type': 'audio', 'text': str(res.get('text') or '').strip()}
            except ImportError:
                if engine == 'whisper':
                    raise RuntimeError('未安装 openai-whisper，请先 pip install openai-whisper')
        raise RuntimeError('本机未检测到离线语音转写引擎（可安装 faster-whisper 或通过 submit_media_text 手动/由 Agent 回填转写结果）')

    if ext in IMAGE_EXTS:
        if engine in ('auto', 'rapidocr'):
            try:
                from rapidocr_onnxruntime import RapidOCR  # type: ignore
                ocr = RapidOCR()
                result, _ = ocr(str(path))
                lines = [item[1] for item in (result or []) if len(item) >= 2 and item[1]]
                return {'engine': 'rapidocr', 'media_type': 'image', 'text': '\n'.join(lines).strip()}
            except ImportError:
                if engine == 'rapidocr':
                    raise RuntimeError('未安装 rapidocr-onnxruntime，请先 pip install rapidocr-onnxruntime')
        raise RuntimeError('本机未检测到离线图片 OCR 引擎（可安装 rapidocr-onnxruntime 或通过 submit_media_text 回填文字）')

    raise ValueError(f'暂不支持的媒体文件后缀：{ext}')


def process_local_media(conn, message_id: int, file_path: str | Path, *, engine: str = 'auto') -> dict:
    """Transcribe/OCR a local media file and save the extracted text back into the DB."""
    try:
        out = transcribe_local_file(file_path, engine=engine)
        res = submit_media_text(conn, message_id, out['text'], media_type=out['media_type'])
        res['engine'] = out['engine']
        return res
    except Exception as exc:
        submit_media_text(conn, message_id, '', error=str(exc))
        raise
