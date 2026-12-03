"""Unified persistent background task queue, live SSE event bus & workflow automation (Briefing Push / GitHub Issues)."""
from __future__ import annotations

import json
import os
import queue
import re
import secrets
import threading
import urllib.error
import urllib.request
from datetime import datetime
from urllib.parse import urlparse

from briefing import generate_briefing
from core import connect, get_chat_context
from media_pipeline import enqueue_media_jobs
from ops import export_diagnostic_bundle, log_event, rotate_backups, verify_and_recover_db
from semantic_search import build_semantic_index
from web_ingest import check_safe_remote_url, safe_urlopen


class EventBus:
    """Thread-safe in-process pub/sub bus backing Server-Sent Events (/api/events)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._subscribers: set[queue.Queue] = set()

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=64)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            self._subscribers.discard(q)

    def publish(self, event_type: str, data: dict) -> None:
        payload = {
            'type': event_type,
            'ts': datetime.now().astimezone().isoformat(timespec='seconds'),
            'data': data,
        }
        with self._lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait(payload)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(payload)
                except (queue.Empty, queue.Full):
                    pass


EVENT_BUS = EventBus()


def push_briefing_to_webhook(webhook_url: str, briefing: dict, *, opener=None, allow_local: bool = False) -> bool:
    """Push a generated cross-source briefing to Feishu / DingTalk / WeCom / Discord / generic Webhook."""
    url = str(webhook_url or '').strip()
    if not url or not briefing:
        return False
    try:
        check_safe_remote_url(url, allow_local=allow_local)
    except ValueError as exc:
        log_event('briefing_push_blocked', level='warn', component='automation', error=str(exc))
        return False
    summary = str(briefing.get('summary') or '').strip()
    short_text = summary[:1800]
    payload: dict = {
        'source': 'wbot-hub',
        'event': 'briefing',
        'briefing_id': briefing.get('id'),
        'period': briefing.get('period'),
        'start': briefing.get('start'),
        'text': short_text,
    }
    low = url.lower()
    if 'feishu.cn' in low or 'larksuite.com' in low:
        payload['msg_type'] = 'text'
        payload['content'] = {'text': short_text}
    elif 'dingtalk.com' in low or 'qyapi.weixin.qq.com' in low:
        payload['msgtype'] = 'markdown'
        payload['markdown'] = {'title': f"W-BOT Hub 情报简报 ({briefing.get('start', '')})", 'text': short_text}
    elif 'discord.com/api/webhooks' in low or 'discordapp.com/api/webhooks' in low:
        payload['content'] = short_text[:1950]

    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'User-Agent': 'W-BOT-Hub/1.0'},
        method='POST',
    )
    open_fn = opener or (lambda r, timeout=12: safe_urlopen(r, timeout=timeout, allow_local=allow_local))
    try:
        with open_fn(req, timeout=12) as resp:
            resp.read(1024)
        log_event('briefing_pushed', component='automation', briefing_id=briefing.get('id'))
        return True
    except urllib.error.URLError as exc:
        log_event('briefing_push_failed', level='warn', component='automation', error=str(exc))
        return False


def format_action_item_github(conn, item_id: int) -> dict:
    """Build a structured GitHub Issue title, Markdown body & labels from a persistent action item."""
    row = conn.execute('SELECT * FROM action_items WHERE id=?', (int(item_id),)).fetchone()
    if not row:
        raise ValueError(f'未找到行动条目 #{item_id}')
    item = dict(row)
    cats = []
    try:
        cats = json.loads(item.get('categories') or '[]')
    except json.JSONDecodeError:
        cats = [item.get('category', 'todo')]
    prefix = '[Bug]' if 'bug' in cats or item.get('category') == 'bug' else '[Task]'
    title = f"{prefix} {str(item.get('title') or '').strip()[:100]}"
    labels = ['wbot-hub']
    if 'bug' in cats or item.get('category') == 'bug':
        labels.append('bug')
    elif 'todo' in cats or item.get('category') == 'todo':
        labels.append('enhancement')

    lines = [
        '## 来源摘要',
        f"- **来源会话**：{item['group_name']} (`{item['chat_type']}`)",
        f"- **发送者 / 时间**：{item['sender']} · {item['ts']}",
        f"- **优先级 / 当前状态**：`{item['priority']}` / `{item['status']}`",
        f"- **原始消息编号**：`#{item['message_id']}`" if item.get('message_id') else '- **类型**：手工新增条目',
        '',
        '## 原始线索内容',
        '```text',
        str(item.get('content') or '')[:1500],
        '```',
    ]
    if item.get('note'):
        lines.extend(['', '## 补充备注', str(item['note'])])

    if item.get('message_id'):
        try:
            ctx = get_chat_context(conn, int(item['message_id']), before=2, after=2)
            neighbors = ctx.get('before', []) + ctx.get('after', [])
            if neighbors:
                lines.extend(['', '## 上下文参考'])
                for n in neighbors:
                    lines.append(f"- `[#{n['id']}]` **{n['sender']}** ({n['ts']}): {str(n['content']).replace(chr(10), ' ')[:200]}")
        except Exception:
            pass

    return {
        'item_id': int(item['id']),
        'title': title,
        'body': '\n'.join(lines),
        'labels': labels,
        'github_token_configured': bool(os.environ.get('WBOT_GITHUB_TOKEN', '').strip()),
    }


def push_action_item_to_github(conn, item_id: int, repo: str, *, opener=None) -> dict:
    """Opt-in: create a GitHub Issue from an action item using WBOT_GITHUB_TOKEN env var."""
    repo = str(repo or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
        raise ValueError('GitHub 仓库格式必须为 owner/repo')
    token = os.environ.get('WBOT_GITHUB_TOKEN', '').strip()
    if not token:
        raise RuntimeError('未配置环境变量 WBOT_GITHUB_TOKEN，无法直接推送到 GitHub（可使用“复制 Issue 模板”功能）')
    tpl = format_action_item_github(conn, item_id)
    req = urllib.request.Request(
        f'https://api.github.com/repos/{repo}/issues',
        data=json.dumps({'title': tpl['title'], 'body': tpl['body'], 'labels': tpl['labels']}, ensure_ascii=False).encode('utf-8'),
        headers={
            'Authorization': f'Bearer {token}',
            'Accept': 'application/vnd.github+json',
            'Content-Type': 'application/json',
            'User-Agent': 'W-BOT-Hub/1.0',
        },
        method='POST',
    )
    open_fn = opener or (lambda r, timeout=15: safe_urlopen(r, timeout=timeout, allow_local=False))
    try:
        with open_fn(req, timeout=15) as resp:
            created = json.loads(resp.read().decode('utf-8'))
    except urllib.error.URLError as exc:
        raise RuntimeError('创建 GitHub Issue 失败：' + str(exc)) from exc
    issue_url = created.get('html_url', '')
    with conn:
        old_note = conn.execute('SELECT note FROM action_items WHERE id=?', (int(item_id),)).fetchone()
        merged_note = ((old_note['note'] + '\n') if old_note and old_note['note'] else '') + f'GitHub Issue: {issue_url}'
        conn.execute('UPDATE action_items SET note=?, updated_at=? WHERE id=?',
                     (merged_note.strip(), datetime.now().astimezone().isoformat(timespec='seconds'), int(item_id)))
    log_event('github_issue_created', component='automation', item_id=item_id, repo=repo, number=created.get('number'))
    return {'ok': True, 'number': created.get('number'), 'html_url': issue_url, 'title': tpl['title']}


class TaskQueue:
    """SQLite-backed unified background worker pool with progress tracking & SSE broadcasting."""

    def __init__(self, connect_fn=None, event_bus: EventBus | None = None):
        self.connect_fn = connect_fn or connect
        self.event_bus = event_bus or EVENT_BUS
        self._lock = threading.Lock()
        self._cancel_flags: set[str] = set()
        self._queue: queue.Queue[str] = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._worker_loop, name='wbot-task-queue', daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        self._queue.put('')
        if self._thread:
            self._thread.join(timeout=timeout)

    def _update_job(self, job_id: str, **fields) -> dict | None:
        now = datetime.now().astimezone().isoformat(timespec='seconds')
        fields['updated_at'] = now
        cols = ', '.join(f'{k}=?' for k in fields)
        vals = list(fields.values()) + [job_id]
        db = self.connect_fn()
        try:
            with db:
                db.execute(f'UPDATE background_jobs SET {cols} WHERE id=?', vals)
            row = db.execute('SELECT * FROM background_jobs WHERE id=?', (job_id,)).fetchone()
            out = self._format_row(row) if row else None
        finally:
            db.close()
        if out:
            self.event_bus.publish('job_update', out)
        return out

    @staticmethod
    def _format_row(row) -> dict:
        d = dict(row)
        for k, out_k in (('params_json', 'params'), ('result_json', 'result')):
            raw = d.pop(k, None)
            if raw:
                try:
                    d[out_k] = json.loads(raw)
                except json.JSONDecodeError:
                    d[out_k] = raw
            else:
                d[out_k] = {} if out_k == 'params' else None
        return d

    def submit(self, job_type: str, params: dict | None = None, *, title: str = '') -> dict:
        valid_types = {
            'semantic_index': '构建混合语义向量索引',
            'briefing_generate': '生成跨源情报简报',
            'backup_rotate': '执行自动数据库备份与轮换',
            'diagnostic_bundle': '导出脱敏诊断报告包',
            'db_verify': '校验数据库完整性与索引',
            'media_enqueue': '扫描未转写媒体入队',
        }
        if job_type not in valid_types:
            raise ValueError('不支持的后台任务类型：' + str(job_type))
        job_id = 'job_' + secrets.token_hex(6)
        now = datetime.now().astimezone().isoformat(timespec='seconds')
        display = title or valid_types[job_type]
        params_obj = params or {}
        db = self.connect_fn()
        try:
            with db:
                db.execute(
                    'INSERT INTO background_jobs(id, job_type, title, status, progress, message, params_json, created_at, updated_at) '
                    "VALUES (?, ?, ?, 'queued', 0, '排队等待执行', ?, ?, ?)",
                    (job_id, job_type, display, json.dumps(params_obj, ensure_ascii=False), now, now),
                )
            row = db.execute('SELECT * FROM background_jobs WHERE id=?', (job_id,)).fetchone()
            job = self._format_row(row)
        finally:
            db.close()
        self.start()
        self._queue.put(job_id)
        self.event_bus.publish('job_update', job)
        log_event('job_submitted', component='task_queue', job_id=job_id, job_type=job_type)
        return job

    def list_jobs(self, *, status: str = '', limit: int = 30) -> list[dict]:
        limit = min(max(int(limit), 1), 200)
        db = self.connect_fn()
        try:
            if status:
                rows = db.execute(
                    'SELECT * FROM background_jobs WHERE status=? ORDER BY updated_at DESC LIMIT ?',
                    (status, limit),
                ).fetchall()
            else:
                rows = db.execute(
                    'SELECT * FROM background_jobs ORDER BY updated_at DESC LIMIT ?',
                    (limit,),
                ).fetchall()
            return [self._format_row(r) for r in rows]
        finally:
            db.close()

    def get_job(self, job_id: str) -> dict:
        db = self.connect_fn()
        try:
            row = db.execute('SELECT * FROM background_jobs WHERE id=?', (str(job_id),)).fetchone()
            if not row:
                raise ValueError('任务不存在：' + str(job_id))
            return self._format_row(row)
        finally:
            db.close()

    def cancel_job(self, job_id: str) -> dict:
        with self._lock:
            self._cancel_flags.add(job_id)
        updated = self._update_job(job_id, status='cancelled', message='已取消')
        if not updated:
            raise ValueError('任务不存在：' + str(job_id))
        return updated

    def _run_one(self, job_id: str) -> None:
        with self._lock:
            if job_id in self._cancel_flags:
                self._cancel_flags.discard(job_id)
                return
        try:
            job = self.get_job(job_id)
        except ValueError:
            return
        if job['status'] == 'cancelled':
            return
        self._update_job(job_id, status='running', progress=5, message='正在执行…')
        jtype = job['job_type']
        params = job.get('params') or {}
        db = self.connect_fn()
        try:
            if jtype == 'semantic_index':
                res = build_semantic_index(
                    db,
                    group=str(params.get('group') or ''),
                    limit=int(params.get('limit', 50000)),
                    allow_remote=bool(params.get('allow_remote', False)),
                    progress_cb=lambda pct, msg: self._update_job(job_id, progress=pct, message=msg),
                )
            elif jtype == 'briefing_generate':
                res = generate_briefing(
                    db,
                    period=str(params.get('period') or 'day'),
                    anchor=str(params.get('anchor') or ''),
                    group=str(params.get('group') or ''),
                    use_llm=bool(params.get('use_llm', False)),
                    allow_remote=bool(params.get('allow_remote', False)),
                )
                webhook_url = str(params.get('webhook_url') or '').strip()
                if webhook_url:
                    res['webhook_pushed'] = push_briefing_to_webhook(webhook_url, res)
            elif jtype == 'backup_rotate':
                res = rotate_backups(db, keep=int(params.get('keep', 7)))
            elif jtype == 'diagnostic_bundle':
                res = export_diagnostic_bundle()
            elif jtype == 'db_verify':
                res = verify_and_recover_db(db, rebuild_fts=bool(params.get('rebuild_fts', False)))
            elif jtype == 'media_enqueue':
                res = enqueue_media_jobs(db, group=str(params.get('group') or ''), limit=int(params.get('limit', 200)))
            else:
                raise ValueError('未知任务类型：' + jtype)
            self._update_job(
                job_id, status='done', progress=100, message='已完成',
                result_json=json.dumps(res, ensure_ascii=False), error=None,
            )
            log_event('job_completed', component='task_queue', job_id=job_id, job_type=jtype)
        except Exception as exc:
            self._update_job(job_id, status='failed', message='执行失败', error=str(exc))
            log_event('job_failed', level='error', component='task_queue', job_id=job_id, job_type=jtype, error=str(exc))
        finally:
            db.close()

    def _worker_loop(self) -> None:
        while not self._stop.is_set():
            try:
                job_id = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if not job_id or self._stop.is_set():
                continue
            self._run_one(job_id)
