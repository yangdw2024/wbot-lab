"""Generate a dated hierarchy of evidence-linked local Markdown reports."""
from __future__ import annotations

import hashlib
import html
import re
import secrets
from datetime import datetime
from pathlib import Path

from reports import data_coverage, period_bounds, period_report
from core import DATA_ROOT

ROOT = Path(__file__).resolve().parent


def _escape(value):
    text = html.escape(str(value).replace('\r', ' ').replace('\n', ' '), quote=False)
    return re.sub(r'([\\`*_{}\[\]()#+.!|>\-])', r'\\\1', text)


def _markdown(report):
    c, total = report['coverage'], report['totals']
    lines = [
        '# ' + _escape(report['group']) + ' · ' + _escape(report['period']) + ' 报告',
        '',
        f"- 周期：{report['start']} 至 {report['end_exclusive']}（不含结束日期）",
        '- 时区：' + report['timezone'],
        f"- 已收录范围：{c['available_from']} 至 {c['available_to']}；完整性未知。",
        '- ' + _escape(report['summary']),
        '', '## 统计', '',
        f"- 消息：{total['messages']} 条；发送者显示名：{total['sender_names']}；有记录日期：{total['active_days']} 天。",
        f"- 可用文字消息：{total['text_messages']} 条；非文字元数据：{total['nontext_metadata_messages']} 条；占位记录：{total['placeholder_messages']} 条。",
        '', '## 消息类型', '',
        *[f"- {_escape(kind)}：{count} 条" for kind, count in sorted(report['kinds'].items())],
        '', '## 关键词话题与证据', '',
    ]
    if not report['topics']:
        lines.append('没有命中预设关键词。')
    for topic in report['topics']:
        lines.append(f"### {_escape(topic['topic'])}（{topic['count']} 条）")
        lines.append('')
        for example in topic['examples']:
            lines.append(f"- 消息 #{example['id']} · {_escape(example['ts'])} · {_escape(example['sender'])}：{_escape(example['content'])}")
        lines.append('')
    lines += ['## 每日数量', '']
    lines.extend(f"- {item['day']}：{item['count']} 条" for item in report['daily'])
    lines += ['', '## 活跃显示名', '']
    lines.extend(f"- {_escape(item['name'])}：{item['count']} 条，{item['active_days']} 天" for item in report['ranking'])
    if report['ranking_limited']:
        lines.append('- 仅显示前 20 个显示名。')
    lines += ['', '## 口径与限制', '']
    lines.extend('- ' + _escape(item) for item in report['caveats'])
    lines.append('')
    return '\n'.join(lines)


def export_all_reports(conn, group, destination=None, *, since_date=None):
    """Write reports for active periods under a new directory, using one DB snapshot."""
    if conn.in_transaction:
        raise ValueError('数据库已有未提交事务，无法建立报告快照')
    conn.execute('BEGIN')
    folder = None
    try:
        coverage = data_coverage(conn, group)
        if not coverage['available_messages']:
            raise ValueError('该会话没有已收录消息，暂时无法生成周期报告')
        if since_date:
            days = [row[0] for row in conn.execute(
                'SELECT DISTINCT substr(ts,1,10) FROM messages WHERE group_name=? AND substr(ts,1,10)>=? ORDER BY 1',
                (group.strip(), str(since_date)),
            )]
            if not days:
                days = [row[0] for row in conn.execute(
                    'SELECT DISTINCT substr(ts,1,10) FROM messages WHERE group_name=? ORDER BY 1', (group.strip(),)
                )]
        else:
            days = [row[0] for row in conn.execute(
                'SELECT DISTINCT substr(ts,1,10) FROM messages WHERE group_name=? ORDER BY 1', (group.strip(),)
            )]
        periods = {name: {} for name in ('day', 'week', 'month', 'year')}
        for day in days:
            for name in periods:
                start, end = period_bounds(name, day)
                periods[name][start] = (day, end)
        slug = re.sub(r'[^A-Za-z0-9._-]+', '_', group).strip('._-')[:36] or 'chat'
        slug += '_' + hashlib.sha256(group.encode('utf-8')).hexdigest()[:8]
        parent = Path(destination) if destination is not None else DATA_ROOT / 'reports'
        folder = parent / slug / (datetime.now().strftime('%Y%m%d_%H%M%S') + '_' + secrets.token_hex(3))
        folder.mkdir(parents=True, exist_ok=False)
        labels = {'day': '01_日报', 'week': '02_周报', 'month': '03_月报', 'year': '04_年报'}
        index = [
            '# 周期报告索引', '', '- 会话：' + _escape(group),
            f"- 类型：{_escape(coverage.get('chat_type', 'group'))}",
            f"- 已收录范围：{coverage['available_from']} 至 {coverage['available_to']}；完整性未知。",
            '- 仅为有已收录消息的周期生成报告；没有文件不代表该周期没有讨论。',
            '- 内容是可回查的规则统计，并非大模型语义总结。', '',
        ]
        counts = {}
        for kind, entries in periods.items():
            sub = folder / labels[kind]
            sub.mkdir()
            index += ['## ' + labels[kind], '']
            counts[kind] = 0
            for start, (anchor, _) in sorted(entries.items()):
                report = period_report(conn, group, kind, anchor)
                filename = start + '.md'
                with (sub / filename).open('x', encoding='utf-8', newline='\n') as output:
                    output.write(_markdown(report))
                index.append(f"- [{start}]({labels[kind]}/{filename}) · {report['totals']['messages']} 条")
                counts[kind] += 1
            index.append('')
        with (folder / 'README_报告索引.md').open('x', encoding='utf-8', newline='\n') as output:
            output.write('\n'.join(index))
        with (folder / '完成标记.txt').open('x', encoding='utf-8', newline='\n') as output:
            output.write('周期报告已生成；请检查数据覆盖范围与口径。\n')
        return {'path': str(folder), 'counts': counts, 'coverage': coverage}
    except Exception as exc:
        if folder is not None:
            raise RuntimeError('报告生成未完成，已保留目录供检查：' + str(folder) + '；' + str(exc)) from exc
        raise
    finally:
        conn.rollback()


def _md_to_safe_html(markdown_text: str) -> str:
    """Zero-dependency safe Markdown-to-HTML renderer for standalone exported reports."""
    lines = str(markdown_text or '').splitlines()
    out: list[str] = []
    in_list = False
    in_code = False

    def inline_fmt(txt: str) -> str:
        s = html.escape(txt, quote=True)
        s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
        s = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', s)
        s = re.sub(r'\[#(\d+)\]', r'<span class="cite">#\1</span>', s)
        return s

    for raw in lines:
        line = raw.rstrip()
        if line.strip().startswith('```'):
            if in_list:
                out.append('</ul>')
                in_list = False
            out.append('</pre>' if in_code else '<pre><code>')
            in_code = not in_code
            continue
        if in_code:
            out.append(html.escape(line))
            continue
        if not line.strip():
            if in_list:
                out.append('</ul>')
                in_list = False
            continue
        m_h = re.match(r'^(#{1,4})\s+(.+)$', line)
        if m_h:
            if in_list:
                out.append('</ul>')
                in_list = False
            lvl = len(m_h.group(1))
            out.append(f'<h{lvl}>{inline_fmt(m_h.group(2))}</h{lvl}>')
            continue
        if line.lstrip().startswith(('- ', '* ')):
            if not in_list:
                out.append('<ul>')
                in_list = True
            item = line.lstrip()[2:].strip()
            out.append(f'<li>{inline_fmt(item)}</li>')
            continue
        if in_list:
            out.append('</ul>')
            in_list = False
        out.append(f'<p>{inline_fmt(line)}</p>')
    if in_list:
        out.append('</ul>')
    if in_code:
        out.append('</code></pre>')
    return '\n'.join(out)


def render_report_html(title: str, markdown_body: str, *, meta: str = '') -> str:
    safe_title = html.escape(str(title or 'W-BOT Hub 报告'))
    safe_meta = html.escape(str(meta or datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S')))
    body_html = _md_to_safe_html(markdown_body)
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{safe_title}</title>
<style>
  :root {{ color-scheme: light; }}
  body {{ margin: 0; background: #fafafa; color: #171717; font-family: "Noto Sans SC", "PingFang SC", "Segoe UI", sans-serif; font-size: 14.5px; line-height: 1.75; }}
  .wrap {{ max-width: 860px; margin: 36px auto; background: #fff; border: 1px solid #e5e5e5; border-radius: 14px; padding: 36px 42px; box-shadow: 0 2px 10px rgba(0,0,0,.04); }}
  .meta {{ font-size: 12.5px; color: #737373; border-bottom: 1px solid #efefef; padding-bottom: 14px; margin-bottom: 22px; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; }}
  h1 {{ font-size: 22px; font-weight: 600; margin: 0 0 8px; letter-spacing: -0.02em; }}
  h2 {{ font-size: 17px; font-weight: 600; margin: 24px 0 10px; padding-bottom: 6px; border-bottom: 1px solid #f0f0f0; }}
  h3, h4 {{ font-size: 14.5px; font-weight: 600; margin: 16px 0 8px; color: #262626; }}
  ul {{ padding-left: 20px; margin: 8px 0 14px; }}
  li {{ margin: 5px 0; }}
  p {{ margin: 8px 0; color: #262626; }}
  code {{ font-family: ui-monospace, Consolas, monospace; font-size: 12.5px; background: #f4f4f5; padding: 2px 6px; border-radius: 5px; }}
  pre {{ background: #f4f4f5; padding: 14px; border-radius: 9px; overflow-x: auto; font-size: 12.5px; }}
  .cite {{ display: inline-block; background: #eff6ff; color: #2563eb; border: 1px solid #bfdbfe; border-radius: 5px; padding: 0 5px; font-size: 11.5px; font-weight: 500; }}
  @media print {{ body {{ background: #fff; }} .wrap {{ border: 0; box-shadow: none; margin: 0; padding: 12px; }} }}
</style></head><body><main class="wrap"><div class="meta"><span>W-BOT Hub · 本地报告导出</span><span>{safe_meta}</span></div><h1>{safe_title}</h1>{body_html}</main></body></html>"""


def export_single_report_file(title: str, markdown_body: str, *, fmt: str = 'md', meta: str = '', out_dir: Path | None = None) -> dict:
    """Export any period summary, briefing, or member portrait to a standalone .md or .html file."""
    fmt = str(fmt or 'md').strip().lower()
    if fmt not in ('md', 'html'):
        raise ValueError('导出格式必须是 md 或 html')
    dest = Path(out_dir) if out_dir else (DATA_ROOT / 'exports')
    dest.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r'[\\/:*?"<>|\s]+', '_', str(title or 'report')).strip('_')[:48] or 'report'
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    filename = f'{slug}_{stamp}.{fmt}'
    target = dest / filename
    if fmt == 'md':
        content = f'# {title}\n\n> 导出时间：{meta or datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")}\n\n{markdown_body}\n'
    else:
        content = render_report_html(title, markdown_body, meta=meta)
    target.write_text(content, encoding='utf-8', newline='\n')
    return {'path': str(target), 'filename': filename, 'format': fmt, 'content': content, 'dir': str(dest)}
