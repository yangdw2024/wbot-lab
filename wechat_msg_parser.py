"""Parse WeChat 4.x XML <appmsg>, location, quote-reply & system messages (stdlib only)."""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET


def _first_text(root: ET.Element, paths: list[str]) -> str:
    for path in paths:
        el = root.find(path)
        if el is not None and el.text and el.text.strip():
            return ' '.join(el.text.split())
    return ''


def _parse_xml_fragment(raw: str) -> ET.Element | None:
    if not raw or '<' not in raw:
        return None
    idx = raw.find('<')
    candidate = raw[idx:].strip()
    try:
        return ET.fromstring(candidate)
    except ET.ParseError:
        return None


def parse_wechat_rich_content(kind: str, content: str) -> tuple[str, dict | None]:
    """Extract readable summary & structured metadata from WeChat XML/system payloads.

    Returns (readable_text, meta_dict_or_None). Never alters raw text when no XML matches.
    """
    if not isinstance(content, str) or not content.strip():
        return content, None

    stripped = content.strip()
    # System message cleanup (e.g. revoke / join / pat)
    if kind in ('系统消息', 'system'):
        if '<sysmsg' in stripped or '<revokemsg' in stripped:
            root = _parse_xml_fragment(stripped)
            if root is not None:
                repl = _first_text(root, ['.//replacemsg', './/sysmsgtemplate/content_template/template'])
                if repl:
                    return repl, {'sys_type': root.attrib.get('type', 'sysmsg')}
        cleaned = re.sub(r'</?[^>]+>', '', stripped).strip()
        return (cleaned or stripped), ({'sys_type': 'plain'} if cleaned != stripped else None)

    # Location message (type 48)
    if kind in ('位置', 'location') and '<location' in stripped:
        root = _parse_xml_fragment(stripped)
        if root is not None:
            loc = root if root.tag == 'location' else root.find('.//location')
            if loc is not None:
                label = loc.attrib.get('label') or loc.attrib.get('poiname') or ''
                poiname = loc.attrib.get('poiname') or ''
                x = loc.attrib.get('x', '')
                y = loc.attrib.get('y', '')
                parts = [p for p in (poiname, label) if p]
                txt = ' · '.join(dict.fromkeys(parts)) or f'({x}, {y})'
                return f'[位置] {txt}', {'type': 'location', 'poiname': poiname, 'label': label, 'lat': x, 'lng': y}

    # Image metadata (type 3)
    if kind in ('图片', 'image') and '<img' in stripped:
        md5_m = re.search(r'md5="([0-9a-fA-F]{32})"', stripped)
        len_m = re.search(r'(?:hd)?length="(\d+)"', stripped)
        if md5_m:
            meta = {'type': 'image', 'md5': md5_m.group(1).lower()}
            if len_m:
                meta['bytes'] = int(len_m.group(1))
            return f"[图片 md5={meta['md5']}]", meta

    # Rich appmsg XML (type 49: link, file, quoted reply, forwarded chat record, miniapp)
    if '<appmsg' in stripped or '<msg>' in stripped:
        root = _parse_xml_fragment(stripped)
        if root is not None:
            appmsg = root.find('.//appmsg')
            if appmsg is None and root.tag == 'appmsg':
                appmsg = root
            if appmsg is not None:
                msg_type = _first_text(appmsg, ['type'])
                title = _first_text(appmsg, ['title'])
                des = _first_text(appmsg, ['des'])[:300]
                url = _first_text(appmsg, ['url'])
                appname = _first_text(appmsg, ['appinfo/appname', 'sourcedisplayname'])
                file_ext = _first_text(appmsg, ['appattach/fileext'])
                file_sz = _first_text(appmsg, ['appattach/totallen'])
                refer_sender = _first_text(appmsg, ['refermsg/displayname', 'refermsg/chatusr'])
                refer_content = _first_text(appmsg, ['refermsg/content'])[:200]

                meta = {
                    'appmsg_type': msg_type,
                    'title': title,
                    'des': des,
                    'url': url,
                    'appname': appname,
                    'file_ext': file_ext,
                    'file_size': int(file_sz) if file_sz.isdigit() else None,
                    'refer_sender': refer_sender,
                    'refer_content': refer_content,
                }
                meta = {k: v for k, v in meta.items() if v not in ('', None)}

                # Type 57 = Quoted Reply
                if msg_type == '57' and title:
                    ref_part = f"（引用 {refer_sender}: {refer_content}）" if refer_content else ''
                    return f"{title}{ref_part}".strip(), meta
                # Type 6 = File Attachment
                if msg_type == '6' and title:
                    sz_str = f" ({meta['file_size']} B)" if meta.get('file_size') else ''
                    return f"[文件] {title}{sz_str}", meta
                # Type 5 / 4 / 33 / 36 = Article / Link / MiniApp
                parts = []
                if title:
                    parts.append(title)
                if des and des != title:
                    parts.append(des)
                if url:
                    parts.append(url)
                if appname and appname not in (title, des):
                    parts.append(f'来源: {appname}')
                if parts:
                    return '\n'.join(parts), meta

    return content, None


def dumps_media_meta(meta: dict | None) -> str | None:
    if not meta:
        return None
    return json.dumps(meta, ensure_ascii=False, separators=(',', ':'))
