"""Inbound-only Web/RSS/Atom/JSON feed fetcher & deduplicating ingestor."""
from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import os
import re
import socket
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

from core import (
    get_report_timezone, sync_action_items_for_rows,
    tokenize_cjk_bigrams, upsert_chat_meta,
)


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self._skip = 0
        self.title_parts: list[str] = []
        self._in_title = False
        self.text_parts: list[str] = []
        self.links: list[tuple[str, str]] = []
        self._link_href = ''
        self._link_text: list[str] = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in ('script', 'style', 'noscript', 'svg'):
            self._skip += 1
        elif t == 'title':
            self._in_title = True
        elif t == 'a':
            attr_map = dict(attrs)
            href = (attr_map.get('href') or '').strip()
            if href.startswith(('http://', 'https://')):
                self._link_href = href
                self._link_text = []

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in ('script', 'style', 'noscript', 'svg') and self._skip > 0:
            self._skip -= 1
        elif t == 'title':
            self._in_title = False
        elif t == 'a' and self._link_href:
            label = ' '.join(''.join(self._link_text).split())[:100]
            if label:
                self.links.append((label, self._link_href))
            self._link_href = ''
            self._link_text = []

    def handle_data(self, data):
        if self._skip > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
        if self._link_href:
            self._link_text.append(data)
        clean = ' '.join(data.split())
        if clean:
            self.text_parts.append(clean)


_CGNAT_V4 = ipaddress.ip_network('100.64.0.0/10')


def _is_blocked_ip(ip_obj) -> bool:
    if getattr(ip_obj, 'ipv4_mapped', None) is not None:
        ip_obj = ip_obj.ipv4_mapped
    if ip_obj.version == 4 and ip_obj in _CGNAT_V4:
        return True
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def _check_safe_remote_url(url: str, *, allow_local: bool = False) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise ValueError('仅支持 http/https 网址')
    if allow_local:
        return
    host = parsed.hostname.lower().rstrip('.')
    if host == 'localhost' or host.endswith('.localhost') or host in ('127.0.0.1', '::1', '0.0.0.0'):
        raise ValueError('默认禁止抓取本机回环地址，以免误访问本地服务')
    try:
        ip_lit = ipaddress.ip_address(host.split('%')[0])
    except ValueError:
        ip_lit = None
    if ip_lit is not None:
        if _is_blocked_ip(ip_lit):
            raise ValueError(f'安全护栏已拦截内网或保留地址 ({ip_lit})')
        return
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == 'https' else 80))
    except socket.gaierror as exc:
        raise ValueError('无法解析目标主机名，已按安全策略拒绝请求') from exc
    if not infos:
        raise ValueError('无法解析目标主机名，已按安全策略拒绝请求')
    for info in infos:
        ip_str = info[4][0].split('%')[0]
        try:
            ip = ipaddress.ip_address(ip_str)
            if _is_blocked_ip(ip):
                raise ValueError(f'安全护栏已拦截内网或保留地址 ({ip_str})')
        except ValueError as exc:
            if '安全护栏' in str(exc):
                raise


check_safe_remote_url = _check_safe_remote_url


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, *, allow_local: bool = False, max_redirects: int = 5):
        super().__init__()
        self.allow_local = allow_local
        self.max_redirects = max_redirects
        self._redirects = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self._redirects += 1
        if self._redirects > self.max_redirects:
            raise urllib.error.URLError('重定向次数过多')
        resolved = urljoin(req.full_url, newurl)
        try:
            check_safe_remote_url(resolved, allow_local=self.allow_local)
        except ValueError as exc:
            raise urllib.error.URLError(str(exc)) from exc
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def safe_urlopen(req, *, timeout: float = 15, allow_local: bool = False, max_redirects: int = 5):
    target_url = req.full_url if hasattr(req, 'full_url') else str(req)
    check_safe_remote_url(target_url, allow_local=allow_local)
    opener = urllib.request.build_opener(_SafeRedirectHandler(allow_local=allow_local, max_redirects=max_redirects))
    return opener.open(req, timeout=timeout)


def _local_ts(raw_dt: str = '') -> tuple[str, str]:
    tz = ZoneInfo(get_report_timezone())
    now = datetime.now(timezone.utc)
    if raw_dt:
        cleaned = raw_dt.strip().replace('Z', '+00:00')
        try:
            dt = datetime.fromisoformat(cleaned)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=tz)
            utc_iso = dt.astimezone(timezone.utc).isoformat(timespec='seconds')
            return dt.astimezone(tz).strftime('%Y-%m-%d %H:%M:%S'), utc_iso
        except ValueError:
            pass
        for fmt in ('%a, %d %b %Y %H:%M:%S %z', '%a, %d %b %Y %H:%M:%S GMT', '%Y-%m-%d %H:%M:%S'):
            try:
                dt = datetime.strptime(raw_dt.strip(), fmt)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc if 'GMT' in fmt else tz)
                utc_iso = dt.astimezone(timezone.utc).isoformat(timespec='seconds')
                return dt.astimezone(tz).strftime('%Y-%m-%d %H:%M:%S'), utc_iso
            except ValueError:
                pass
    return now.astimezone(tz).strftime('%Y-%m-%d %H:%M:%S'), now.isoformat(timespec='seconds')


def _strip_tags(text: str) -> str:
    no_tags = re.sub(r'<[^>]+>', ' ', html.unescape(text or ''))
    return ' '.join(no_tags.split())


def parse_web_payload(url: str, raw_bytes: bytes, content_type: str = '', parser: str = 'auto') -> list[dict]:
    """Parse RSS/Atom, JSON feeds, or HTML page snapshots into normalized items."""
    text = raw_bytes.decode('utf-8', errors='replace')
    ctype = (content_type or '').lower()
    mode = parser
    if mode == 'auto':
        stripped = text.lstrip()
        if 'json' in ctype or stripped.startswith(('[', '{')):
            mode = 'json'
        elif 'xml' in ctype or 'rss' in ctype or 'atom' in ctype or stripped.startswith('<?xml') or '<rss' in stripped[:400] or '<feed' in stripped[:400]:
            mode = 'rss'
        else:
            mode = 'html'

    items: list[dict] = []
    host = urlparse(url).netloc or 'web'

    if mode == 'rss':
        root = ET.fromstring(text)
        # RSS 2.0 <item>
        for el in root.findall('.//item')[:40]:
            title = _strip_tags(el.findtext('title') or '')
            link = (el.findtext('link') or '').strip()
            desc = _strip_tags(el.findtext('description') or '')[:400]
            pub = (el.findtext('pubDate') or '').strip()
            guid = (el.findtext('guid') or link or title).strip()
            author = _strip_tags(el.findtext('author') or '') or host
            body = f'{title}\n{desc}\n{link}'.strip()
            if body:
                items.append({'item_id': guid, 'title': title, 'content': body, 'sender': author, 'raw_ts': pub})
        # Atom <entry>
        ns = {'atom': 'http://www.w3.org/2005/Atom'}
        entries = root.findall('.//atom:entry', ns) or root.findall('.//entry')
        for el in entries[:40]:
            title = _strip_tags(el.findtext('atom:title', namespaces=ns) or el.findtext('title') or '')
            link_el = el.find('atom:link', ns)
            if link_el is None:
                link_el = el.find('link')
            link = (link_el.attrib.get('href', '') if link_el is not None else '').strip()
            summary = _strip_tags(el.findtext('atom:summary', namespaces=ns) or el.findtext('summary') or el.findtext('atom:content', namespaces=ns) or el.findtext('content') or '')[:400]
            pub = (el.findtext('atom:updated', namespaces=ns) or el.findtext('updated') or el.findtext('published') or '').strip()
            eid = (el.findtext('atom:id', namespaces=ns) or el.findtext('id') or link or title).strip()
            author = _strip_tags(el.findtext('atom:author/atom:name', namespaces=ns) or el.findtext('author/name') or '') or host
            body = f'{title}\n{summary}\n{link}'.strip()
            if body:
                items.append({'item_id': eid, 'title': title, 'content': body, 'sender': author, 'raw_ts': pub})
        return items

    if mode == 'json':
        loaded = json.loads(text)
        seq = loaded if isinstance(loaded, list) else (loaded.get('items') or loaded.get('data') or loaded.get('entries') or [loaded])
        for idx, entry in enumerate(seq[:40]):
            if not isinstance(entry, dict):
                continue
            title = str(entry.get('title') or entry.get('name') or entry.get('tag_name') or '').strip()
            body_txt = str(entry.get('body') or entry.get('summary') or entry.get('description') or entry.get('content') or '').strip()[:600]
            link = str(entry.get('html_url') or entry.get('url') or entry.get('link') or url).strip()
            pub = str(entry.get('published_at') or entry.get('updated_at') or entry.get('created_at') or entry.get('date') or '').strip()
            eid = str(entry.get('id') or link or title or idx)
            author = str((entry.get('author') or {}).get('login') if isinstance(entry.get('author'), dict) else (entry.get('author') or host))
            body = f'{title}\n{body_txt}\n{link}'.strip()
            if body:
                items.append({'item_id': eid, 'title': title, 'content': body, 'sender': author, 'raw_ts': pub})
        return items

    # HTML snapshot mode: hash extracted main text + top links so unchanged pages deduplicate cleanly
    extractor = _TextExtractor()
    extractor.feed(text)
    page_title = ' '.join(''.join(extractor.title_parts).split())[:120] or host
    snippet = ' '.join(extractor.text_parts)[:1200]
    top_links = '\n'.join(f'- {lbl}: {href}' for lbl, href in extractor.links[:8])
    combined = f'[{page_title}]\n{snippet}' + (f'\n{top_links}' if top_links else '')
    content_hash = hashlib.sha256(combined.encode('utf-8')).hexdigest()[:16]
    items.append({'item_id': f'{url}#{content_hash}', 'title': page_title, 'content': combined, 'sender': host, 'raw_ts': ''})
    return items


def fetch_and_ingest_web_source(conn, source: dict, *, opener=None, allow_local: bool = False) -> dict:
    """Fetch one user-configured web source with ETag/Last-Modified support and insert unseen items."""
    url = str(source.get('target') or '').strip()
    source_name = str(source.get('name') or url).strip()
    parser = str(source.get('parser') or 'auto')
    _check_safe_remote_url(url, allow_local=allow_local)

    headers = {'User-Agent': 'WBOT-Hub/1.0 (Local Intelligence Reader)'}
    if source.get('etag'):
        headers['If-None-Match'] = str(source['etag'])
    if source.get('last_modified'):
        headers['If-Modified-Since'] = str(source['last_modified'])
    auth_env = str(source.get('auth_env') or '').strip()
    if auth_env:
        token_val = os.environ.get(auth_env, '').strip()
        if token_val:
            headers['Authorization'] = token_val if ' ' in token_val else f'Bearer {token_val}'

    req = urllib.request.Request(url, headers=headers, method='GET')
    open_fn = opener or (lambda r, timeout=20: safe_urlopen(r, timeout=timeout, allow_local=allow_local))
    new_etag = source.get('etag')
    new_last_mod = source.get('last_modified')
    try:
        with open_fn(req, timeout=20) as resp:
            if getattr(resp, 'status', 200) == 304:
                return {
                    'source_id': source.get('id'), 'name': source_name, 'url': url,
                    'not_modified': True, 'fetched': 0, 'added': 0, 'duplicates': 0, 'new_rows': [],
                    'etag': new_etag, 'last_modified': new_last_mod,
                }
            hdrs = getattr(resp, 'headers', None)
            ctype = hdrs.get('Content-Type', '') if hdrs else ''
            if hdrs and hdrs.get('ETag'):
                new_etag = hdrs.get('ETag')
            if hdrs and hdrs.get('Last-Modified'):
                new_last_mod = hdrs.get('Last-Modified')
            raw_bytes = resp.read(2 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            return {
                'source_id': source.get('id'), 'name': source_name, 'url': url,
                'not_modified': True, 'fetched': 0, 'added': 0, 'duplicates': 0, 'new_rows': [],
                'etag': new_etag, 'last_modified': new_last_mod,
            }
        raise RuntimeError(f'抓取网址失败 ({url})：HTTP {exc.code}') from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f'抓取网址失败 ({url})：{exc}') from exc

    parsed_items = parse_web_payload(url, raw_bytes, ctype, parser=parser)
    imported_at = datetime.now().astimezone().isoformat(timespec='seconds')
    added = duplicates = 0
    new_rows = []
    with conn:
        for item in parsed_items:
            raw_id = json.dumps(['web_feed', url, item['item_id']], ensure_ascii=False, separators=(',', ':'))
            source_identity = hashlib.sha256(raw_id.encode('utf-8')).hexdigest()
            exists = conn.execute('SELECT id FROM messages WHERE source_identity=?', (source_identity,)).fetchone()
            if exists:
                duplicates += 1
                continue
            ts, utc_iso = _local_ts(item.get('raw_ts', ''))
            digest = hashlib.sha256(('web:' + source_identity).encode('ascii')).hexdigest()
            sender = str(item.get('sender') or source_name)[:120]
            content = str(item.get('content') or '').strip()
            if not content:
                continue
            fts_tok = tokenize_cjk_bigrams(content)
            cur = conn.execute(
                'INSERT OR IGNORE INTO messages(digest,group_name,chat_key,chat_id,chat_type,sender,ts,content,kind,imported_at,source,original_timestamp,timestamp_basis,source_identity,content_status,fts_tokens) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (
                    digest, source_name, url, url, 'web_feed', sender, ts, content,
                    'web_item', imported_at, url[:255], item.get('raw_ts') or utc_iso,
                    'web_feed_utc', source_identity, 'provided_text', fts_tok,
                ),
            )
            if cur.rowcount:
                added += 1
                row_obj = {
                    'id': cur.lastrowid,
                    'group_name': source_name,
                    'chat_key': url,
                    'chat_type': 'web_feed',
                    'source_identity': source_identity,
                    'ts': ts,
                    'sender': sender,
                    'content': content,
                    'content_status': 'provided_text',
                }
                new_rows.append(row_obj)
        if new_rows:
            sync_action_items_for_rows(conn, new_rows)
        upsert_chat_meta(conn, url, source_name, 'web_feed', synced=True)
    return {
        'source_id': source.get('id'),
        'name': source_name,
        'url': url,
        'not_modified': False,
        'fetched': len(parsed_items),
        'added': added,
        'duplicates': duplicates,
        'new_rows': new_rows,
        'etag': new_etag,
        'last_modified': new_last_mod,
    }
