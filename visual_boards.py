"""Multi-dimensional leaderboards and zero-dependency SVG/HTML visualizations."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import secrets
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from core import (
    _build_query_clauses, connect, extract_action_items,
    get_report_timezone, load_topics,
)

TECH_TERMS = [
    'GPT', 'ChatGPT', 'OpenAI', 'Claude', 'Sonnet', 'Opus', 'Gemini', 'DeepSeek',
    'Qwen', 'Kimi', 'Grok', '豆包', '通义千问', 'Codex', 'Cursor', 'Antigravity',
    'Agent', 'MCP', 'API', 'Python', 'Node', 'GitHub', 'Docker', 'SQLite',
    'Tailscale', 'Clash', 'GROMACS', 'Gaussian', 'Multiwfn', 'VMD',
    '额度', '订阅', '套餐', '重置', '价格', '免费', '白嫖', '报错', 'bug', '修复',
]
_URL_RE = re.compile(r'https?://[^\s<>"\'）\]]+', re.IGNORECASE)
_WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']


def _mask_sender(name: str, salt: str) -> str:
    digest = hashlib.sha256((salt + ':' + name).encode('utf-8')).hexdigest()[:6]
    return f'成员_{digest}'


def build_boards(
    conn,
    group: str = '',
    *,
    chat_type: str = '',
    start: str = '',
    end: str = '',
    top_n: int = 20,
    anonymize: bool = False,
) -> dict:
    """Compute multi-dimensional leaderboards using SQL aggregates + streaming cursor."""
    top_n = min(max(int(top_n), 5), 100)
    cond, values = _build_query_clauses(group, '', '', '', start, end, chat_type, '')
    where = 'WHERE ' + ' AND '.join(cond) if cond else ''
    tz = get_report_timezone()
    salt = secrets.token_hex(4) if anonymize else ''
    mask_map: dict[str, str] = {}

    def display_sender(raw: str) -> str:
        if not anonymize:
            return raw
        if raw not in mask_map:
            mask_map[raw] = _mask_sender(raw, salt)
        return mask_map[raw]

    agg = conn.execute(
        'SELECT COUNT(*) AS total, '
        "SUM(CASE WHEN content_status='provided_text' THEN 1 ELSE 0 END) AS text_total, "
        'COUNT(DISTINCT sender) AS unique_members, MIN(ts) AS min_ts, MAX(ts) AS max_ts '
        f'FROM messages {where}',
        values,
    ).fetchone()
    total = int(agg['total'] or 0)
    text_total = int(agg['text_total'] or 0)
    unique_members = int(agg['unique_members'] or 0)

    daily_rows = conn.execute(
        f'SELECT substr(ts,1,10) AS day, COUNT(*) AS cnt FROM messages {where} '
        'GROUP BY substr(ts,1,10) ORDER BY day ASC',
        values,
    ).fetchall()
    daily_series = [{'day': r['day'], 'count': r['cnt']} for r in daily_rows if r['day']]
    peak_days = sorted(daily_series, key=lambda x: (-x['count'], x['day']))[:10]

    hour_rows = conn.execute(
        f'SELECT substr(ts,12,2) AS hr, COUNT(*) AS cnt FROM messages {where} GROUP BY substr(ts,12,2)',
        values,
    ).fetchall()
    hour_map = {r['hr']: r['cnt'] for r in hour_rows if r['hr']}
    hourly_heatmap = [{'hour': f'{h:02d}', 'count': int(hour_map.get(f'{h:02d}', 0))} for h in range(24)]

    weekday_counter: Counter[int] = Counter()
    for d in daily_series:
        try:
            wd = datetime.strptime(d['day'], '%Y-%m-%d').weekday()
            weekday_counter[wd] += d['count']
        except ValueError:
            pass
    weekday_board = [{'weekday': _WEEKDAYS[i], 'index': i, 'count': weekday_counter.get(i, 0)} for i in range(7)]

    kind_board = [
        {
            'kind': r['kind'] or '未知',
            'count': r['cnt'],
            'share_pct': round(r['cnt'] / total * 100, 2) if total else 0.0,
        }
        for r in conn.execute(
            f'SELECT kind, COUNT(*) AS cnt FROM messages {where} GROUP BY kind ORDER BY cnt DESC',
            values,
        )
    ]

    member_rows = conn.execute(
        'SELECT sender, COUNT(*) AS cnt, '
        "SUM(CASE WHEN content_status='provided_text' THEN 1 ELSE 0 END) AS text_cnt, "
        "SUM(CASE WHEN content_status='provided_text' THEN LENGTH(content) ELSE 0 END) AS chars, "
        'COUNT(DISTINCT substr(ts,1,10)) AS active_days, '
        'MIN(ts) AS first_ts, MAX(ts) AS last_ts '
        f'FROM messages {where} GROUP BY sender ORDER BY cnt DESC, sender ASC LIMIT ?',
        values + [top_n],
    ).fetchall()
    member_board = [
        {
            'name': display_sender(r['sender'] or '未知发送者'),
            'count': r['cnt'],
            'share_pct': round(r['cnt'] / total * 100, 2) if total else 0.0,
            'active_days': r['active_days'],
            'text_count': int(r['text_cnt'] or 0),
            'avg_len': round((r['chars'] or 0) / r['text_cnt'], 1) if r['text_cnt'] else 0.0,
            'first_ts': r['first_ts'],
            'last_ts': r['last_ts'],
        }
        for r in member_rows
    ]

    # Stream text messages in batches for keyword/topic/domain boards without loading entire DB into RAM
    topics_dict = load_topics()
    topics_lower = {k: [w.lower() for w in v] for k, v in topics_dict.items()}
    terms_lower = [(term, term.lower()) for term in TECH_TERMS]
    topic_counter: Counter[str] = Counter()
    topic_examples: dict[str, list[dict]] = defaultdict(list)
    term_counter: Counter[str] = Counter()
    domain_counter: Counter[str] = Counter()
    domain_examples: dict[str, list[dict]] = defaultdict(list)

    text_cond = list(cond) + ["content_status='provided_text'"]
    text_where = 'WHERE ' + ' AND '.join(text_cond)
    cursor = conn.execute(
        f'SELECT id, sender, ts, content FROM messages {text_where} ORDER BY ts ASC, id ASC',
        values,
    )
    while True:
        chunk = cursor.fetchmany(2000)
        if not chunk:
            break
        for r in chunk:
            content = r['content'] or ''
            lower = content.lower()
            sender = display_sender(r['sender'] or '未知发送者')
            for term, term_low in terms_lower:
                if term_low in lower:
                    term_counter[term] += 1
            for tname, words in topics_lower.items():
                if any(w in lower for w in words):
                    topic_counter[tname] += 1
                    if len(topic_examples[tname]) < 3:
                        topic_examples[tname].append({
                            'id': r['id'], 'sender': sender,
                            'ts': r['ts'], 'content': content[:180],
                        })
            if 'http://' in lower or 'https://' in lower:
                for url in _URL_RE.findall(content):
                    host = (urlparse(url).hostname or '').lower().lstrip('www.')
                    if host:
                        domain_counter[host] += 1
                        if len(domain_examples[host]) < 3:
                            domain_examples[host].append({
                                'id': r['id'], 'ts': r['ts'], 'sender': sender, 'url': url[:180],
                            })

    topic_board = [{'topic': k, 'count': v, 'examples': topic_examples[k]} for k, v in topic_counter.most_common()]
    term_board = [{'term': k, 'count': c} for k, c in term_counter.most_common(25)]
    domain_board = [
        {'domain': dom, 'count': cnt, 'examples': domain_examples[dom]}
        for dom, cnt in domain_counter.most_common(20)
    ]

    actions = extract_action_items(conn, group, chat_type=chat_type, start=start, end=end, limit=40)
    if anonymize:
        for item in actions['items']:
            item['sender'] = display_sender(item.get('sender', ''))

    active_days = len(daily_series)
    peak_day = peak_days[0] if peak_days else None
    peak_hour = max(hourly_heatmap, key=lambda x: x['count']) if hourly_heatmap else None
    chat_type_val = chat_type
    if not chat_type_val and group:
        row_ct = conn.execute(f'SELECT chat_type FROM messages {where} LIMIT 1', values).fetchone()
        chat_type_val = row_ct['chat_type'] if row_ct else 'mixed'

    return {
        'group': group or '全部会话',
        'chat_type': chat_type_val or 'mixed',
        'timezone': tz,
        'anonymized': anonymize,
        'generated_at': datetime.now().astimezone().isoformat(timespec='seconds'),
        'summary': {
            'total_messages': total,
            'text_messages': text_total,
            'nontext_messages': total - text_total,
            'text_ratio_pct': round(text_total / total * 100, 1) if total else 0.0,
            'unique_members': unique_members,
            'active_days': active_days,
            'avg_per_day': round(total / active_days, 1) if active_days else 0.0,
            'from_ts': agg['min_ts'],
            'to_ts': agg['max_ts'],
            'peak_day': peak_day,
            'peak_hour': peak_hour,
            'unique_domains': len(domain_counter),
            'action_counts': actions['category_counts'],
        },
        'member_board': member_board,
        'daily_series': daily_series,
        'peak_days': peak_days,
        'hourly_heatmap': hourly_heatmap,
        'weekday_board': weekday_board,
        'kind_board': kind_board,
        'topic_board': topic_board,
        'term_board': term_board,
        'domain_board': domain_board,
        'action_items': actions['items'][:25],
        'caveat': '基于本地已收录记录的规则统计与榜单排行；完整性未知，非语义评分或人物判断。',
    }


def _svg_bars(items: list[tuple[str, int]], *, width=680, height=190, color='#335cef') -> str:
    if not items:
        return '<p class="empty">暂无数据</p>'
    pad_l, pad_r, pad_t, pad_b = 28, 12, 18, 28
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    max_v = max(v for _, v in items) or 1
    n = len(items)
    step = plot_w / max(n, 1)
    bar_w = max(3.0, min(26.0, step * 0.68))
    label_every = max(1, (n + 11) // 12)
    rects = []
    for idx, (label, val) in enumerate(items):
        bh = (val / max_v) * plot_h
        x = pad_l + idx * step + (step - bar_w) / 2
        y = pad_t + plot_h - bh
        rects.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{max(1.5, bh):.1f}" '
            f'rx="3" fill="{color}"><title>{html.escape(label)}: {val}</title></rect>'
        )
        if idx % label_every == 0 or idx == n - 1:
            tx = pad_l + idx * step + step / 2
            rects.append(
                f'<text x="{tx:.1f}" y="{height - 8}" text-anchor="middle" '
                f'font-size="10" fill="#64748b">{html.escape(label)}</text>'
            )
    rects.append(f'<line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{width - pad_r}" y2="{pad_t + plot_h}" stroke="#e2e8f0"/>')
    rects.append(f'<text x="{pad_l}" y="12" font-size="10" fill="#64748b">峰值 {max_v:,}</text>')
    return f'<svg viewBox="0 0 {width} {height}" class="chart-svg" role="img">{"".join(rects)}</svg>'


def _ranked_bars(rows: list[tuple[str, int, str]], *, color='#335cef') -> str:
    if not rows:
        return '<p class="empty">暂无命中记录</p>'
    max_v = max(v for _, v, _ in rows) or 1
    out = []
    for idx, (name, val, meta) in enumerate(rows, 1):
        pct = max(2.0, val / max_v * 100)
        out.append(
            f'<div class="bar-row">'
            f'<span class="rk">{idx:02d}</span>'
            f'<span class="lbl" title="{html.escape(name)}">{html.escape(name)}</span>'
            f'<div class="trk"><i style="width:{pct:.1f}%;background:{color}"></i></div>'
            f'<span class="val">{val:,}{(" · " + html.escape(meta)) if meta else ""}</span>'
            f'</div>'
        )
    return '\n'.join(out)


def render_boards_html(boards: dict) -> str:
    """Render a self-contained, zero-CDN interactive HTML dashboard for boards."""
    s = boards['summary']
    title = f"{boards['group']} · 多维榜单与可视化看板"
    daily_items = [(d['day'][5:], d['count']) for d in boards['daily_series'][-45:]]
    hour_items = [(h['hour'], h['count']) for h in boards['hourly_heatmap']]
    week_items = [(w['weekday'], w['count']) for w in boards['weekday_board']]

    member_rows = _ranked_bars(
        [(m['name'], m['count'], f"{m['share_pct']}% · {m['active_days']}天") for m in boards['member_board'][:15]],
        color='#335cef',
    )
    term_rows = _ranked_bars(
        [(t['term'], t['count'], '') for t in boards['term_board'][:15]],
        color='#0ea5e9',
    )
    topic_rows = _ranked_bars(
        [(t['topic'], t['count'], '') for t in boards['topic_board'][:12]],
        color='#10b981',
    )
    domain_rows = _ranked_bars(
        [(d['domain'], d['count'], '') for d in boards['domain_board'][:15]],
        color='#8b5cf6',
    )
    kind_rows = _ranked_bars(
        [(k['kind'], k['count'], f"{k['share_pct']}%") for k in boards['kind_board'][:10]],
        color='#f59e0b',
    )
    peak_rows = _ranked_bars(
        [(p['day'], p['count'], '') for p in boards['peak_days'][:10]],
        color='#ec4899',
    )

    hour_cells = []
    max_h = max((h['count'] for h in boards['hourly_heatmap']), default=1) or 1
    for h in boards['hourly_heatmap']:
        alpha = 0.08 + 0.88 * (h['count'] / max_h)
        fg = '#ffffff' if alpha > 0.55 else '#0f172a'
        hour_cells.append(
            f'<div class="heat-cell" style="background:rgba(51,92,239,{alpha:.2f});color:{fg}" '
            f'title="{h["hour"]}:00 · {h["count"]} 条">'
            f'<b>{h["hour"]}</b><small>{h["count"]}</small></div>'
        )

    action_rows = []
    for item in boards['action_items']:
        badges = ' '.join(f'<span class="badge">{html.escape(c)}</span>' for c in item['categories'])
        action_rows.append(
            f'<tr><td>#{item["id"]}</td><td>{html.escape(item["ts"])}</td>'
            f'<td>{html.escape(item["sender"])}</td><td>{badges}</td>'
            f'<td>{html.escape(item["summary"])}</td></tr>'
        )

    domain_table = []
    for dom in boards['domain_board'][:15]:
        sample_link = dom['examples'][0]['url'] if dom['examples'] else ''
        sample_id = dom['examples'][0]['id'] if dom['examples'] else ''
        domain_table.append(
            f'<tr><td>{html.escape(dom["domain"])}</td><td><b>{dom["count"]}</b></td>'
            f'<td>#{sample_id} · <code>{html.escape(sample_link)}</code></td></tr>'
        )

    peak_day_txt = f"{s['peak_day']['day']} ({s['peak_day']['count']:,} 条)" if s['peak_day'] else '—'
    peak_hr_txt = f"{s['peak_hour']['hour']}:00 ({s['peak_hour']['count']:,} 条)" if s['peak_hour'] else '—'

    return f'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<style>
:root{{--bg:#f4f6fb;--card:#ffffff;--ink:#0f172a;--muted:#64748b;--line:#e2e8f0;--blue:#335cef}}
*{{box-sizing:border-box}}
body{{margin:0;padding:28px;background:var(--bg);color:var(--ink);font-family:Inter,"Microsoft YaHei","PingFang SC",system-ui,sans-serif;font-size:14px}}
.wrap{{max-width:1280px;margin:0 auto}}
.hero{{background:linear-gradient(135deg,#0f172a,#1e3a8a);color:#fff;border-radius:16px;padding:26px 30px;margin-bottom:20px;display:flex;justify-content:space-between;align-items:flex-end;gap:16px;flex-wrap:wrap}}
.hero h1{{margin:4px 0 8px;font-size:24px}}
.hero p{{margin:0;color:#cbd5e1;font-size:13px}}
.pill{{display:inline-block;background:rgba(255,255,255,.14);padding:4px 10px;border-radius:999px;font-size:11px;letter-spacing:.05em}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:14px;margin-bottom:20px}}
.kpi{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px}}
.kpi label{{display:block;color:var(--muted);font-size:12px;margin-bottom:6px}}
.kpi strong{{font-size:22px;display:block}}
.kpi small{{color:var(--muted);font-size:11px}}
.grid2{{display:grid;grid-template-columns:repeat(auto-fit,minmax(460px,1fr));gap:18px;margin-bottom:18px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px;margin-bottom:18px}}
.card h2{{margin:0 0 14px;font-size:16px;display:flex;justify-content:space-between;align-items:center}}
.card h2 span{{color:var(--muted);font-size:12px;font-weight:400}}
.chart-svg{{width:100%;height:auto;display:block}}
.bar-row{{display:grid;grid-template-columns:26px minmax(110px,160px) 1fr auto;gap:10px;align-items:center;margin:8px 0}}
.rk{{color:var(--muted);font-size:12px;font-weight:700}}
.lbl{{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:500}}
.trk{{height:10px;background:#eef2f7;border-radius:999px;overflow:hidden}}
.trk i{{display:block;height:100%;border-radius:999px}}
.val{{color:var(--muted);font-size:12px;white-space:nowrap}}
.heat-grid{{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:6px;margin-top:12px}}
.heat-cell{{border-radius:8px;padding:8px 4px;text-align:center}}
.heat-cell b{{display:block;font-size:12px}}
.heat-cell small{{font-size:10px;opacity:.9}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th,td{{text-align:left;padding:9px 10px;border-bottom:1px solid var(--line);vertical-align:top}}
th{{color:var(--muted);font-size:12px;font-weight:600}}
code{{font-size:12px;color:#334155;word-break:break-all}}
.badge{{display:inline-block;background:#eef2ff;color:#335cef;padding:2px 7px;border-radius:6px;font-size:11px;margin-right:4px}}
.empty{{color:var(--muted);padding:12px 0}}
.foot{{color:var(--muted);font-size:12px;margin-top:14px}}
@media print{{body{{padding:8px;background:#fff}}.card,.kpi{{break-inside:avoid}}}}
@media(max-width:640px){{.grid2{{grid-template-columns:1fr}}.heat-grid{{grid-template-columns:repeat(6,1fr)}}}}
</style>
</head>
<body>
<div class="wrap">
  <header class="hero">
    <div>
      <span class="pill">W-BOT HUB · LOCAL VISUAL BOARDS</span>
      <h1>{html.escape(title)}</h1>
      <p>覆盖范围：{html.escape(str(s['from_ts'] or '无'))} 至 {html.escape(str(s['to_ts'] or '无'))} · 时区：{html.escape(boards['timezone'])} · 生成于 {html.escape(boards['generated_at'])}</p>
    </div>
    <div><span class="pill">{"已脱敏成员名" if boards["anonymized"] else "本机本地视图"}</span></div>
  </header>

  <section class="kpis">
    <div class="kpi"><label>收录消息总量</label><strong>{s['total_messages']:,}</strong><small>纯文字 {s['text_messages']:,} ({s['text_ratio_pct']}%)</small></div>
    <div class="kpi"><label>参与发言成员</label><strong>{s['unique_members']:,}</strong><small>日均 {s['avg_per_day']} 条</small></div>
    <div class="kpi"><label>活跃天数</label><strong>{s['active_days']}</strong><small>峰值日 {html.escape(peak_day_txt)}</small></div>
    <div class="kpi"><label>最活跃时段</label><strong>{html.escape(peak_hr_txt)}</strong><small>分享域名 {s['unique_domains']} 个</small></div>
  </section>

  <div class="grid2">
    <article class="card"><h2>每日消息趋势 <span>最近 {len(daily_items)} 个活跃日</span></h2>{_svg_bars(daily_items, color='#335cef')}</article>
    <article class="card"><h2>24 小时热力分布 <span>按 {html.escape(boards['timezone'])}</span></h2>{_svg_bars(hour_items, color='#0ea5e9')}<div class="heat-grid">{"".join(hour_cells)}</div></article>
  </div>

  <div class="grid2">
    <article class="card"><h2>成员发言活跃榜 <span>TOP 15</span></h2>{member_rows}</article>
    <article class="card"><h2>AI 模型与工具热度榜 <span>规则关键词命中</span></h2>{term_rows}</article>
  </div>

  <div class="grid2">
    <article class="card"><h2>话题分类榜 <span>可多重命中</span></h2>{topic_rows}</article>
    <article class="card"><h2>分享域名资源榜 <span>TOP 15</span></h2>{domain_rows}</article>
  </div>

  <div class="grid2">
    <article class="card"><h2>星期活跃分布 <span>周一至周日</span></h2>{_svg_bars(week_items, height=160, color='#10b981')}</article>
    <article class="card"><h2>峰值活跃日 &amp; 消息类型 <span>TOP 10 / 构成</span></h2>{peak_rows}<hr style="border:0;border-top:1px solid var(--line);margin:14px 0">{kind_rows}</article>
  </div>

  <article class="card">
    <h2>高频分享链接线索 <span>带消息 ID 可回查</span></h2>
    <table><thead><tr><th>域名</th><th>提及次数</th><th>示例消息与链接</th></tr></thead><tbody>{"".join(domain_table) or '<tr><td colspan="3" class="empty">暂无分享链接</td></tr>'}</tbody></table>
  </article>

  <article class="card">
    <h2>Bug / 待办 / 代码线索榜 <span>最新 25 条</span></h2>
    <table><thead><tr><th>ID</th><th>时间</th><th>发送者</th><th>类别</th><th>内容摘要</th></tr></thead><tbody>{"".join(action_rows) or '<tr><td colspan="5" class="empty">暂无命中线索</td></tr>'}</tbody></table>
  </article>

  <p class="foot">口径说明：{html.escape(boards['caveat'])}</p>
</div>
</body>
</html>
'''


def export_boards_html(conn, group: str = '', *, destination=None, chat_type: str = '', anonymize: bool = False) -> dict:
    boards = build_boards(conn, group, chat_type=chat_type, anonymize=anonymize)
    if not boards['summary']['total_messages']:
        raise ValueError('当前会话暂无已收录消息，无法生成可视化榜单')
    html_text = render_boards_html(boards)
    from core import DATA_ROOT
    folder = Path(destination) if destination else DATA_ROOT / 'reports' / 'boards'
    folder.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r'[^A-Za-z0-9._-]+', '_', boards['group']).strip('._-')[:32] or 'chat'
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S') + '_' + secrets.token_hex(3)
    out_path = folder / f'{slug}_boards_{stamp}.html'
    out_path.write_text(html_text, encoding='utf-8')
    return {'path': str(out_path), 'group': boards['group'], 'total_messages': boards['summary']['total_messages']}


def main():
    parser = argparse.ArgumentParser(description='Generate W-BOT Hub visual boards HTML.')
    parser.add_argument('--data-dir', required=True, help='Absolute path to W-BOT data directory')
    parser.add_argument('--group', default='', help='Target chat/group name (empty for all)')
    parser.add_argument('--chat-type', default='', help='Optional filter: group/private/self/service/web_feed')
    parser.add_argument('--out', default='', help='Output HTML file path or directory')
    parser.add_argument('--anonymize', action='store_true', help='Mask sender names in exported HTML')
    args = parser.parse_args()
    os.environ['WBOT_DATA_DIR'] = str(Path(args.data_dir).resolve())
    db = connect()
    try:
        out_arg = Path(args.out) if args.out else None
        if out_arg and out_arg.suffix.lower() == '.html':
            boards = build_boards(db, args.group, chat_type=args.chat_type, anonymize=args.anonymize)
            if not boards['summary']['total_messages']:
                raise SystemExit('目标会话暂无消息')
            out_arg.parent.mkdir(parents=True, exist_ok=True)
            out_arg.write_text(render_boards_html(boards), encoding='utf-8')
            res = {'path': str(out_arg), 'group': boards['group'], 'total_messages': boards['summary']['total_messages']}
        else:
            res = export_boards_html(db, args.group, destination=out_arg, chat_type=args.chat_type, anonymize=args.anonymize)
    finally:
        db.close()
    print(json.dumps(res, ensure_ascii=False))


if __name__ == '__main__':
    main()
