"""Generate 100% synthetic, privacy-safe mock chat data (group + personal bug memo)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build_mock_messages(base_day='2026-11-15'):
    start = datetime.fromisoformat(base_day + ' 09:00:00')
    records = []
    group_samples = [
        ('林墨', '大家今天 Codex 的上下文窗口有没有变慢？', 'text'),
        ('苏晴', '我这边刚跑完 Python 批处理脚本，报错 Traceback: KeyError "sort_seq"', 'text'),
        ('陈工', 'TODO: 今天下午修复一下 mcp_server.py 的正则过滤分页问题', 'text'),
        ('林墨', '已提交 PR，详见 https://github.com/example/demo-repo/issues/42', 'text'),
        ('周远', 'GROMACS 分子模拟的 NPT 平衡已经收敛，结果导出在 E:\\demo\\npt.xvg', 'text'),
        ('苏晴', 'DeepSeek 和 Claude 在代码审查上的提示词对比整理好了', 'text'),
        ('陈工', '[图片]', '图片'),
        ('林墨', '别忘了晚上 8 点核对月度 API 额度与订阅续费情况', 'text'),
    ]
    for day_offset in range(6):
        for idx, (sender, text, kind) in enumerate(group_samples):
            ts = start + timedelta(days=day_offset, hours=idx, minutes=(day_offset * 7 + idx * 11) % 55)
            records.append({
                'time': ts.strftime('%Y-%m-%d %H:%M:%S'),
                'sender': sender,
                'content': f'[Day {day_offset + 1}] {text}',
                'group': '演示·AI研发交流群',
                'chat_id': 'mock_demo_room@chatroom',
                'chat_type': 'group',
                'kind': kind,
                'content_status': 'placeholder' if kind != 'text' else 'provided_text',
            })

    memo_samples = [
        'bug: 点击同步按钮时如果微信没登录，错误提示不够明显，需要加上重启指引',
        'TODO: 给 search_messages 加上正则搜索与前后 5 条上下文回查',
        '发现问题：E:\\demo\\app.py 第 128 行在遇到空表时抛出 ZeroDivisionError',
        '参考文档 https://modelcontextprotocol.io/specification/draft/server/tools',
        '已修复：SQLite FTS5 在旧库升级时自动 rebuild 索引',
        '记得测试私聊和本人备忘窗口的读取权限控制',
    ]
    for idx, text in enumerate(memo_samples):
        ts = start + timedelta(days=idx // 2, hours=20 + (idx % 3), minutes=15 * idx % 60)
        records.append({
            'time': ts.strftime('%Y-%m-%d %H:%M:%S'),
            'sender': '演示本人(备忘)',
            'content': text,
            'group': '演示·个人Bug备忘窗口',
            'chat_id': 'wxid_mock_self_0001',
            'chat_type': 'self',
            'kind': 'text',
            'content_status': 'provided_text',
        })
    return records


def main():
    parser = argparse.ArgumentParser(description='Generate synthetic mock chat data for W-BOT Lab.')
    parser.add_argument('--data-dir', required=True, help='Absolute path to writable W-BOT data directory')
    parser.add_argument('--json-out', help='Optional path to also write mock_messages.json')
    args = parser.parse_args()
    data_dir = Path(args.data_dir).resolve()
    if not data_dir.is_absolute():
        raise SystemExit('--data-dir must be an absolute path')
    os.environ['WBOT_DATA_DIR'] = str(data_dir)
    sys.path.insert(0, str(ROOT))
    import core
    records = build_mock_messages()
    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
    db = core.connect()
    try:
        res = core.import_data(db, 'mock_demo.json', json.dumps(records, ensure_ascii=False))
    finally:
        db.close()
    print(json.dumps({'data_dir': str(data_dir), **res}, ensure_ascii=False))


if __name__ == '__main__':
    main()
