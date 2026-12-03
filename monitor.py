"""Real-time multi-source intelligence monitor and alert rule evaluator."""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from core import DATA_ROOT, connect, get_report_timezone
from sources import load_alert_rules, load_sources, update_source_status
from web_ingest import check_safe_remote_url, fetch_and_ingest_web_source, safe_urlopen
from wechat_snapshot import wechat_db_fingerprint
from wechat_source import allow_any_chat, sync_batch_chats, sync_target_chat
from zoneinfo import ZoneInfo


def monitor_config_path() -> Path:
    return DATA_ROOT / 'runtime' / 'monitor_config.json'


def _save_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + secrets.token_hex(4) + '.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, path)


def evaluate_alerts(conn, messages: list[dict], rules: list[dict] | None = None, *, cooldown_sec: int = 1800) -> list[dict]:
    """Match new messages against enabled alert rules with cooldown deduplication."""
    if not messages:
        return []
    rules = rules if rules is not None else load_alert_rules()
    active_rules = [r for r in rules if r.get('enabled', True)]
    if not active_rules:
        return []

    now_dt = datetime.now().astimezone()
    created_at = now_dt.isoformat(timespec='seconds')
    triggered: list[dict] = []

    with conn:
        for msg in messages:
            if msg.get('content_status', 'provided_text') != 'provided_text':
                continue
            content = str(msg.get('content') or '')
            lower = content.lower()
            group_name = str(msg.get('group_name') or '')
            sender = str(msg.get('sender') or '')
            msg_id = msg.get('id')
            source_id = str(msg.get('source_identity') or '')

            for rule in active_rules:
                sources_filter = rule.get('sources') or []
                if sources_filter and group_name not in sources_filter:
                    continue
                matched_terms: list[str] = []
                senders_filter = rule.get('senders') or []
                if senders_filter and any(s.lower() in sender.lower() for s in senders_filter):
                    matched_terms.append(f'发送者:{sender}')
                for kw in rule.get('keywords') or []:
                    if kw.lower() in lower:
                        matched_terms.append(kw)
                regex = rule.get('regex') or ''
                if regex:
                    try:
                        m = re.search(regex, content, re.IGNORECASE)
                        if m:
                            matched_terms.append(f'正则:{m.group(0)[:40]}')
                    except re.error:
                        pass
                if not matched_terms:
                    continue

                dup = None
                if msg_id is not None:
                    dup = conn.execute(
                        'SELECT id FROM alerts WHERE rule_name=? AND message_id=?',
                        (rule['name'], int(msg_id)),
                    ).fetchone()
                if dup:
                    continue

                snippet = content.replace('\r', ' ').replace('\n', ' ')[:240]
                norm_body = re.sub(r'\s+', '', snippet.lower())[:120]
                import hashlib
                dedup_key = hashlib.sha256(f"{rule['name']}|{norm_body}".encode('utf-8')).hexdigest()[:24]

                if cooldown_sec > 0:
                    recent = conn.execute(
                        'SELECT id, created_at, hit_count, group_name FROM alerts WHERE dedup_key=? ORDER BY id DESC LIMIT 1',
                        (dedup_key,),
                    ).fetchone()
                    if recent:
                        try:
                            age = (now_dt - datetime.fromisoformat(recent['created_at'])).total_seconds()
                        except ValueError:
                            age = cooldown_sec + 1
                        if age < cooldown_sec:
                            conn.execute(
                                'UPDATE alerts SET hit_count=?, created_at=? WHERE id=?',
                                (int(recent['hit_count'] or 1) + 1, created_at, recent['id']),
                            )
                            continue

                cur = conn.execute(
                    'INSERT INTO alerts(created_at,rule_name,severity,group_name,chat_type,message_id,source_identity,ts,sender,snippet,matched_terms,dedup_key,hit_count,is_read) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,0)',
                    (
                        created_at, rule['name'], rule.get('severity', 'info'),
                        group_name, str(msg.get('chat_type') or 'group'),
                        msg_id, source_id or None, str(msg.get('ts') or ''),
                        sender, snippet, json.dumps(matched_terms[:8], ensure_ascii=False), dedup_key,
                    ),
                )
                triggered.append({
                    'id': cur.lastrowid,
                    'created_at': created_at,
                    'rule_name': rule['name'],
                    'severity': rule.get('severity', 'info'),
                    'group_name': group_name,
                    'chat_type': str(msg.get('chat_type') or 'group'),
                    'message_id': msg_id,
                    'ts': str(msg.get('ts') or ''),
                    'sender': sender,
                    'snippet': snippet,
                    'matched_terms': matched_terms[:8],
                })
    return triggered


def send_windows_toast(title: str, body: str) -> bool:
    """Fire-and-forget local Windows balloon/toast notification without blocking."""
    if sys.platform != 'win32':
        return False
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$n = New-Object System.Windows.Forms.NotifyIcon; "
        "$n.Icon = [System.Drawing.SystemIcons]::Information; "
        "$n.Visible = $true; "
        "$n.ShowBalloonTip(5000, $env:WBOT_TOAST_TITLE, $env:WBOT_TOAST_BODY, [System.Windows.Forms.ToolTipIcon]::Info); "
        "Start-Sleep -Milliseconds 1200; $n.Dispose()"
    )
    env = os.environ.copy()
    env['WBOT_TOAST_TITLE'] = str(title)[:64]
    env['WBOT_TOAST_BODY'] = str(body)[:200]
    try:
        subprocess.Popen(
            ['powershell', '-NoProfile', '-WindowStyle', 'Hidden', '-Command', ps],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        return True
    except OSError:
        return False


def _build_webhook_payload(url: str, alerts: list[dict]) -> dict:
    """Build multi-platform compatible webhook JSON (Feishu, DingTalk, WeCom, Discord & generic)."""
    summary_text = '\n'.join(
        f"[{a['severity'].upper()}] {a['group_name']} · {a['sender']}: {a['snippet'][:100]}"
        for a in alerts[:5]
    )
    payload: dict = {
        'source': 'wbot-lab',
        'count': len(alerts),
        'alerts': [
            {
                'rule': a['rule_name'], 'severity': a['severity'],
                'group': a['group_name'], 'sender': a['sender'],
                'ts': a['ts'], 'snippet': a['snippet'],
            }
            for a in alerts[:10]
        ],
        'text': summary_text,
    }
    low_url = url.lower()
    if 'feishu.cn' in low_url or 'larksuite.com' in low_url:
        payload['msg_type'] = 'text'
        payload['content'] = {'text': f'W-BOT Hub 告警 ({len(alerts)} 条)\n' + summary_text}
    elif 'dingtalk.com' in low_url or 'qyapi.weixin.qq.com' in low_url:
        payload['msgtype'] = 'text'
        payload['text'] = {'content': f'W-BOT Hub 告警 ({len(alerts)} 条)\n' + summary_text}
    elif 'discord.com/api/webhooks' in low_url or 'discordapp.com/api/webhooks' in low_url:
        payload['content'] = f'**W-BOT Hub 告警 ({len(alerts)} 条)**\n' + summary_text
    return payload


def dispatch_webhook(webhook_url: str, alerts: list[dict], *, opener=None, allow_local: bool = False) -> bool:
    """Opt-in outbound JSON notification for triggered alerts."""
    url = str(webhook_url or '').strip()
    if not url or not alerts:
        return False
    try:
        check_safe_remote_url(url, allow_local=allow_local)
    except ValueError:
        return False
    payload = _build_webhook_payload(url, alerts)
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'User-Agent': 'W-BOT-Hub/0.5'}, method='POST',
    )
    open_fn = opener or (lambda r, timeout=10: safe_urlopen(r, timeout=timeout, allow_local=allow_local))
    try:
        with open_fn(req, timeout=10) as resp:
            resp.read(1024)
        return True
    except urllib.error.URLError:
        return False


def test_webhook(webhook_url: str, *, opener=None, allow_local: bool = False) -> bool:
    """Send a synthetic test alert to verify a configured webhook endpoint."""
    sample = [{
        'rule_name': 'Webhook 连通性测试',
        'severity': 'info',
        'group_name': 'W-BOT Hub',
        'sender': 'System',
        'ts': datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S'),
        'snippet': '这是一条由 W-BOT Hub 发出的测试通知，说明 Webhook 推送通路正常。',
    }]
    return dispatch_webhook(webhook_url, sample, opener=opener, allow_local=allow_local)


class IntelligenceMonitor:
    """Background near-real-time watcher across WeChat chats and Web URLs."""

    def __init__(self, config_path=None, connect_fn=None, sync_wechat_fn=None, fetch_web_fn=None):
        self.config_path = Path(config_path) if config_path else monitor_config_path()
        self.connect_fn = connect_fn or connect
        self._use_default_wechat_sync = sync_wechat_fn is None
        self.sync_wechat_fn = sync_wechat_fn or (lambda chat: sync_target_chat(chat, allow_any=allow_any_chat()))
        self.fetch_web_fn = fetch_web_fn or fetch_and_ingest_web_source
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self.thread = None
        self.running = False
        self._last_checked: dict[str, float] = {}
        self._last_wx_fingerprint = None
        self.state = {
            'enabled': os.environ.get('WBOT_MONITOR') == '1',
            'desktop_notify': False,
            'webhook_url': '',
            'briefing_push_enabled': False,
            'briefing_push_time': '08:30',
            'last_briefing_push_day': None,
            'last_poll': None,
            'last_alerts_count': 0,
            'last_error': None,
        }
        if self.config_path.is_file():
            try:
                loaded = json.loads(self.config_path.read_text(encoding='utf-8'))
                if isinstance(loaded, dict):
                    for key in ('enabled', 'desktop_notify', 'webhook_url', 'briefing_push_enabled', 'briefing_push_time', 'last_briefing_push_day'):
                        if key in loaded:
                            self.state[key] = loaded[key]
            except (OSError, json.JSONDecodeError):
                pass

    def status(self) -> dict:
        with self.lock:
            return {
                **self.state,
                'running': self.running,
                'has_webhook': bool(str(self.state.get('webhook_url') or '').strip()),
                'webhook_url': '',
                'wechat_configured': bool(os.environ.get('WBOT_WECHAT_DIR', '').strip()),
            }

    def configure(self, *, enabled=None, desktop_notify=None, webhook_url=None,
                  briefing_push_enabled=None, briefing_push_time=None) -> dict:
        with self.lock:
            if enabled is not None:
                self.state['enabled'] = bool(enabled)
            if desktop_notify is not None:
                self.state['desktop_notify'] = bool(desktop_notify)
            if webhook_url is not None:
                url = str(webhook_url).strip()
                if url:
                    parsed = urlparse(url)
                    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
                        raise ValueError('Webhook 地址必须以 http:// 或 https:// 开头')
                self.state['webhook_url'] = url
            if briefing_push_enabled is not None:
                self.state['briefing_push_enabled'] = bool(briefing_push_enabled)
            if briefing_push_time is not None:
                t_str = str(briefing_push_time).strip()
                if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', t_str):
                    raise ValueError('简报推送时间必须为 HH:MM（24小时制，如 08:30）')
                self.state['briefing_push_time'] = t_str
            _save_json(self.config_path, {
                'enabled': self.state['enabled'],
                'desktop_notify': self.state['desktop_notify'],
                'webhook_url': self.state['webhook_url'],
                'briefing_push_enabled': self.state['briefing_push_enabled'],
                'briefing_push_time': self.state['briefing_push_time'],
                'last_briefing_push_day': self.state['last_briefing_push_day'],
            })
        self.wake_event.set()
        return self.status()

    def _maybe_push_scheduled_briefing(self) -> None:
        with self.lock:
            if not self.state.get('briefing_push_enabled'):
                return
            webhook = str(self.state.get('webhook_url') or '').strip()
            push_time = str(self.state.get('briefing_push_time') or '08:30')
            last_day = self.state.get('last_briefing_push_day')
        if not webhook:
            return
        now = datetime.now(ZoneInfo(get_report_timezone()))
        today = now.date().isoformat()
        if last_day == today or now.strftime('%H:%M') < push_time:
            return
        try:
            from briefing import generate_briefing
            from task_queue import push_briefing_to_webhook
            db = self.connect_fn()
            try:
                br = generate_briefing(db, period='day', anchor=today)
            finally:
                db.close()
            if push_briefing_to_webhook(webhook, br):
                with self.lock:
                    self.state['last_briefing_push_day'] = today
                    _save_json(self.config_path, {
                        'enabled': self.state['enabled'],
                        'desktop_notify': self.state['desktop_notify'],
                        'webhook_url': self.state['webhook_url'],
                        'briefing_push_enabled': self.state['briefing_push_enabled'],
                        'briefing_push_time': self.state['briefing_push_time'],
                        'last_briefing_push_day': today,
                    })
        except Exception:
            pass

    def _notify(self, alerts: list[dict]) -> None:
        if not alerts:
            return
        try:
            from task_queue import EVENT_BUS
            EVENT_BUS.publish('alert_new', {'count': len(alerts), 'top': alerts[0]})
        except Exception:
            pass
        with self.lock:
            desktop = bool(self.state.get('desktop_notify'))
            webhook = str(self.state.get('webhook_url') or '').strip()
        if desktop:
            top = alerts[0]
            send_windows_toast(
                f"W-BOT 重要信息 ({len(alerts)} 条)",
                f"[{top['rule_name']}] {top['group_name']} · {top['sender']}: {top['snippet'][:120]}",
            )
        if webhook:
            dispatch_webhook(webhook, alerts)

    def poll_source(self, source: dict, *, force: bool = False) -> dict:
        kind = source.get('kind')
        sid = source.get('id')
        target = source.get('target', '')
        now_iso = datetime.now().astimezone().isoformat(timespec='seconds')

        if kind == 'wechat':
            wechat_dir = os.environ.get('WBOT_WECHAT_DIR', '').strip()
            if not wechat_dir:
                raise RuntimeError('未配置微信数据目录（--wechat-dir）')
            if not force:
                try:
                    fp = wechat_db_fingerprint(wechat_dir)
                    if self._last_wx_fingerprint == fp and source.get('last_sync'):
                        return {'source_id': sid, 'kind': 'wechat', 'skipped': True, 'added': 0, 'alerts': []}
                except Exception:
                    pass
            db = self.connect_fn()
            try:
                prev_max_id = db.execute('SELECT COALESCE(MAX(id),0) FROM messages').fetchone()[0]
            finally:
                db.close()

            sync_res = self.sync_wechat_fn(target)
            try:
                self._last_wx_fingerprint = wechat_db_fingerprint(wechat_dir)
            except Exception:
                pass
            group_stored = sync_res.get('group') or target
            new_rows = []
            if sync_res.get('added', 0) > 0:
                db = self.connect_fn()
                try:
                    new_rows = [dict(r) for r in db.execute(
                        'SELECT id, group_name, chat_type, source_identity, ts, sender, content, content_status '
                        'FROM messages WHERE id>? AND group_name=? ORDER BY id ASC',
                        (prev_max_id, group_stored),
                    )]
                    # Avoid flooding unread alerts with hundreds of historical messages on initial catch-up
                    alerts = evaluate_alerts(db, new_rows[-40:] if len(new_rows) > 40 else new_rows)
                finally:
                    db.close()
            else:
                alerts = []
            update_source_status(sid, last_sync=now_iso, last_error=None)
            self._notify(alerts)
            return {'source_id': sid, 'kind': 'wechat', 'skipped': False, 'added': sync_res.get('added', 0), 'alerts': alerts}

        if kind == 'web':
            db = self.connect_fn()
            try:
                res = self.fetch_web_fn(db, source)
                alerts = evaluate_alerts(db, res.get('new_rows') or [])
            finally:
                db.close()
            update_source_status(
                sid, last_sync=now_iso, last_error=None,
                etag=res.get('etag'), last_modified=res.get('last_modified'),
            )
            self._notify(alerts)
            return {'source_id': sid, 'kind': 'web', 'skipped': bool(res.get('not_modified')), 'added': res.get('added', 0), 'alerts': alerts}

        raise ValueError('未知信息源类型：' + str(kind))

    def poll_once(self, *, force: bool = False, source_id: str = '') -> dict:
        with self.lock:
            if self.running:
                return {'skipped': True, 'reason': 'already_running'}
            self.running = True
        try:
            sources = load_sources()
            if source_id:
                sources = [s for s in sources if s.get('id') == source_id]
                if not sources:
                    raise ValueError('未找到指定的信息源')
            now_mono = time.monotonic()
            total_added = 0
            total_alerts: list[dict] = []
            errors: list[str] = []
            due_wechat = []
            due_web = []

            for src in sources:
                if not force and not src.get('enabled', True):
                    continue
                interval = int(src.get('interval_sec', 180) or 180)
                last_t = self._last_checked.get(src['id'], 0.0)
                if not force and last_t and (now_mono - last_t) < interval:
                    continue
                if src.get('kind') == 'wechat':
                    due_wechat.append(src)
                else:
                    due_web.append(src)

            # Batch multiple due WeChat chats into a single snapshot pass when using default sync
            if len(due_wechat) > 1 and self._use_default_wechat_sync:
                wechat_dir = os.environ.get('WBOT_WECHAT_DIR', '').strip()
                skip_wx = False
                if not force and wechat_dir:
                    try:
                        fp = wechat_db_fingerprint(wechat_dir)
                        if self._last_wx_fingerprint == fp and all(s.get('last_sync') for s in due_wechat):
                            skip_wx = True
                    except Exception:
                        pass
                if skip_wx:
                    for src in due_wechat:
                        self._last_checked[src['id']] = now_mono
                else:
                    try:
                        db_pre = self.connect_fn()
                        try:
                            prev_max_id = db_pre.execute('SELECT COALESCE(MAX(id),0) FROM messages').fetchone()[0]
                        finally:
                            db_pre.close()
                        batch_res = sync_batch_chats([s['target'] for s in due_wechat], allow_any=allow_any_chat())
                        if wechat_dir:
                            try:
                                self._last_wx_fingerprint = wechat_db_fingerprint(wechat_dir)
                            except Exception:
                                pass
                        now_iso = datetime.now().astimezone().isoformat(timespec='seconds')
                        by_target = {s['target']: s for s in due_wechat}
                        for item in batch_res.get('items', []):
                            src = by_target.get(item.get('chat')) or by_target.get(item.get('group'))
                            if not src:
                                continue
                            self._last_checked[src['id']] = now_mono
                            if not item.get('ok'):
                                err = item.get('error', '同步失败')
                                errors.append(f"{src.get('name')}: {err}")
                                update_source_status(src['id'], last_error=err)
                                continue
                            total_added += item.get('added', 0)
                            if item.get('added', 0) > 0:
                                db = self.connect_fn()
                                try:
                                    new_rows = [dict(r) for r in db.execute(
                                        'SELECT id, group_name, chat_type, source_identity, ts, sender, content, content_status '
                                        'FROM messages WHERE id>? AND (chat_key=? OR group_name=?) ORDER BY id ASC',
                                        (prev_max_id, item.get('chat_key') or item.get('group'), item.get('group')),
                                    )]
                                    al = evaluate_alerts(db, new_rows[-40:] if len(new_rows) > 40 else new_rows)
                                finally:
                                    db.close()
                                total_alerts.extend(al)
                                self._notify(al)
                            update_source_status(src['id'], last_sync=now_iso, last_error=None)
                        due_wechat = []
                    except Exception:
                        pass

            for src in due_wechat + due_web:
                self._last_checked[src['id']] = now_mono
                try:
                    res = self.poll_source(src, force=force)
                    total_added += res.get('added', 0)
                    total_alerts.extend(res.get('alerts') or [])
                except Exception as exc:
                    err_msg = f"{src.get('name')}: {exc}"
                    errors.append(err_msg)
                    try:
                        update_source_status(src['id'], last_error=str(exc))
                    except Exception:
                        pass
            with self.lock:
                self.state['last_poll'] = datetime.now().astimezone().isoformat(timespec='seconds')
                self.state['last_alerts_count'] = len(total_alerts)
                self.state['last_error'] = '；'.join(errors[:3]) if errors else None
            return {'added': total_added, 'alerts': len(total_alerts), 'errors': errors}
        finally:
            with self.lock:
                self.running = False

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                with self.lock:
                    enabled = bool(self.state.get('enabled'))
                if enabled:
                    self.poll_once(force=False)
                self._maybe_push_scheduled_briefing()
            except Exception as exc:
                with self.lock:
                    self.state['last_error'] = str(exc)
            self.wake_event.wait(15)
            self.wake_event.clear()

    def start(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            self.stop_event.clear()
            self.thread = threading.Thread(target=self._loop, name='intelligence-monitor', daemon=True)
            self.thread.start()

    def stop(self, timeout=2):
        self.stop_event.set()
        self.wake_event.set()
        if self.thread:
            self.thread.join(timeout=timeout)
