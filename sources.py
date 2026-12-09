"""Persistent multi-source registry (WeChat chats + Web URLs) and alert rules."""
from __future__ import annotations

import json
import os
import re
import secrets
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from core import DATA_ROOT
from wechat_source import get_authorized_chats, is_chat_authorized

DEFAULT_ALERT_RULES = [
    {
        'id': 'rule_bug',
        'name': 'Bug 与报错告警',
        'enabled': True,
        'severity': 'high',
        'keywords': ['bug', '报错', '崩溃', '闪退', 'traceback', 'exception', 'exit code', '故障', '挂了'],
        'regex': '',
        'sources': [],
        'senders': [],
    },
    {
        'id': 'rule_quota',
        'name': '额度重置与账号动态',
        'enabled': True,
        'severity': 'medium',
        'keywords': ['重置', '额度', '降智', '封号', '限流', '429', '免费额度'],
        'regex': '',
        'sources': [],
        'senders': [],
    },
    {
        'id': 'rule_release',
        'name': '重要版本与发布',
        'enabled': True,
        'severity': 'info',
        'keywords': ['release', '发布', '更新了', 'changelog', '新版本'],
        'regex': '',
        'sources': [],
        'senders': [],
    },
]


def sources_path() -> Path:
    return DATA_ROOT / 'data' / 'sources.json'


def alert_rules_path() -> Path:
    return DATA_ROOT / 'data' / 'alert_rules.json'


def _atomic_write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + secrets.token_hex(4) + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, path)


def _validate_web_url(url: str) -> str:
    url = str(url or '').strip()
    parsed = urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        raise ValueError('网址必须以 http:// 或 https:// 开头')
    if parsed.username or parsed.password:
        raise ValueError('网址中不能包含内嵌账号密码')
    from web_ingest import check_safe_remote_url
    check_safe_remote_url(url, allow_local=False)
    return url


def load_sources() -> list[dict]:
    path = sources_path()
    items: list[dict] = []
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(loaded, list):
                items = [dict(x) for x in loaded if isinstance(x, dict)]
        except (OSError, json.JSONDecodeError):
            items = []
    existing_targets = {(x.get('kind'), x.get('target')) for x in items}
    for chat in get_authorized_chats():
        if ('wechat', chat) not in existing_targets:
            items.append({
                'id': 'wx_' + secrets.token_hex(4),
                'kind': 'wechat',
                'name': chat,
                'target': chat,
                'enabled': True,
                'interval_sec': 120,
                'created_at': datetime.now().astimezone().isoformat(timespec='seconds'),
                'last_sync': None,
                'last_error': None,
            })
            existing_targets.add(('wechat', chat))
    return items


def save_sources(items: list[dict]) -> list[dict]:
    _atomic_write_json(sources_path(), items)
    return items


def add_source(
    *,
    kind: str,
    name: str,
    target: str,
    interval_sec: int = 180,
    parser: str = 'auto',
    auth_env: str = '',
    enabled: bool = True,
) -> dict:
    kind = str(kind or '').strip().lower()
    if kind not in ('wechat', 'web'):
        raise ValueError('信息源类型必须是 wechat 或 web')
    target = str(target or '').strip()
    if not target or len(target) > 500:
        raise ValueError('信息源目标不能为空且不能超过 500 字符')
    if kind == 'web':
        target = _validate_web_url(target)
    elif kind == 'wechat' and not is_chat_authorized(target):
        raise PermissionError('只能添加启动时明确授权的微信会话（--chat / --group 或 --allow-all-chats）')
    name = str(name or '').strip() or (urlparse(target).netloc if kind == 'web' else target)
    if len(name) > 120:
        raise ValueError('信息源名称不能超过 120 字符')
    if parser not in ('auto', 'rss', 'html', 'json'):
        raise ValueError('网页解析模式必须是 auto、rss、html 或 json')
    auth_env = str(auth_env or '').strip()
    if auth_env and not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', auth_env):
        raise ValueError('auth_env 必须是合法环境变量名（仅保存变量名，不保存密钥值）')
    interval_sec = min(max(int(interval_sec), 30), 86400)
    items = load_sources()
    for item in items:
        if item.get('kind') == kind and item.get('target') == target:
            item['name'] = name
            item['interval_sec'] = interval_sec
            item['parser'] = parser
            if auth_env:
                item['auth_env'] = auth_env
            item['enabled'] = bool(enabled)
            save_sources(items)
            return item
    entry = {
        'id': ('wx_' if kind == 'wechat' else 'web_') + secrets.token_hex(4),
        'kind': kind,
        'name': name,
        'target': target,
        'parser': parser if kind == 'web' else 'wechat',
        'auth_env': auth_env,
        'etag': '',
        'last_modified': '',
        'enabled': bool(enabled),
        'interval_sec': interval_sec,
        'created_at': datetime.now().astimezone().isoformat(timespec='seconds'),
        'last_sync': None,
        'last_error': None,
    }
    items.append(entry)
    save_sources(items)
    return entry


def update_source_status(
    source_id: str,
    *,
    enabled: bool | None = None,
    last_sync: str | None = None,
    last_error: str | None = None,
    etag: str | None = None,
    last_modified: str | None = None,
) -> dict:
    items = load_sources()
    for item in items:
        if item.get('id') == source_id:
            if enabled is not None:
                item['enabled'] = bool(enabled)
            if last_sync is not None:
                item['last_sync'] = last_sync
            if etag is not None:
                item['etag'] = etag
            if last_modified is not None:
                item['last_modified'] = last_modified
            item['last_error'] = last_error
            save_sources(items)
            return item
    raise ValueError('未找到指定的信息源')


def remove_source(source_id: str) -> dict:
    items = load_sources()
    kept = [x for x in items if x.get('id') != source_id]
    if len(kept) == len(items):
        raise ValueError('未找到指定的信息源')
    save_sources(kept)
    return {'removed': source_id, 'remaining': len(kept)}


def load_alert_rules() -> list[dict]:
    path = alert_rules_path()
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(loaded, list):
                return [dict(x) for x in loaded if isinstance(x, dict)]
        except (OSError, json.JSONDecodeError):
            pass
    return [dict(r) for r in DEFAULT_ALERT_RULES]


def save_alert_rules(rules: list[dict]) -> list[dict]:
    if not isinstance(rules, list) or len(rules) > 100:
        raise ValueError('告警规则必须是长度不超过 100 的列表')
    cleaned = []
    for idx, rule in enumerate(rules, 1):
        if not isinstance(rule, dict):
            raise ValueError('告警规则项必须是对象')
        name = str(rule.get('name', '')).strip()
        if not name or len(name) > 80:
            raise ValueError('规则名称不能为空且不超过 80 字符')
        severity = str(rule.get('severity', 'info')).strip().lower()
        if severity not in ('high', 'medium', 'info'):
            severity = 'info'
        regex = str(rule.get('regex', '') or '').strip()
        if regex:
            if len(regex) > 300:
                raise ValueError('规则正则过长')
            try:
                re.compile(regex, re.IGNORECASE)
            except re.error as exc:
                raise ValueError(f'规则正则无效：{exc}') from exc
        keywords = [str(k).strip() for k in (rule.get('keywords') or []) if str(k).strip()][:50]
        sources = [str(s).strip() for s in (rule.get('sources') or []) if str(s).strip()][:50]
        senders = [str(s).strip() for s in (rule.get('senders') or []) if str(s).strip()][:50]
        if not keywords and not regex and not senders:
            raise ValueError(f'规则 "{name}" 至少需要一个关键词、正则或指定发送者')
        cleaned.append({
            'id': str(rule.get('id') or f'rule_{idx}_{secrets.token_hex(2)}'),
            'name': name,
            'enabled': bool(rule.get('enabled', True)),
            'severity': severity,
            'keywords': keywords,
            'regex': regex,
            'sources': sources,
            'senders': senders,
        })
    _atomic_write_json(alert_rules_path(), cleaned)
    return cleaned
