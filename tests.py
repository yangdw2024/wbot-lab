import json, tempfile, unittest
from pathlib import Path
from core import (
    connect, import_data, groups, stats, daily_report, member_profile, search,
    parse_records, extract_action_items, get_chat_context, list_alerts, mark_alerts_read,
    manage_action_items, update_action_item, create_manual_action_item, list_conflicts, resolve_conflict,
)
from mcp_server import handle
from visual_boards import build_boards, render_boards_html
from web_ingest import fetch_and_ingest_web_source, parse_web_payload
from monitor import evaluate_alerts
from wechat_msg_parser import parse_wechat_rich_content
from adapters import import_via_adapter
from ai_summary import ask_hub
from briefing import generate_briefing, list_briefings
from tray_app import run_doctor


class WbotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = connect(Path(self.tmp.name) / 'test.sqlite3')

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_import_dedupe_stats(self):
        data = 'time,sender,content,group\n2026-11-05 11:00,小陈,使用 GPT 与 Codex,演示\n2026-11-05 12:00,小苏,检查额度与订阅,演示\n'
        one = import_data(self.db, 'x.csv', data)
        self.assertEqual(one['added'], 2)
        two = import_data(self.db, 'x.csv', data)
        self.assertEqual(two['added'], 0)
        s = stats(self.db, '演示')
        self.assertEqual(s['total'], 2)
        self.assertEqual(s['members'], 2)
        self.assertEqual(len(daily_report(self.db, '演示', '2026-11-05')['topics']) >= 1, True)
        self.assertEqual(member_profile(self.db, '演示', '小陈')['count'], 1)
        self.assertEqual(len(search(self.db, '演示', 'GPT')['messages']), 1)
        self.assertEqual(len(search(self.db, '演示', '%')['messages']), 0)

    def test_txt_multiline(self):
        data = '[2026-11-06 11:32] 小李: 你好\n这是续行\n[2026-11-06 12:00] 小王: 好的'
        parsed, errs = parse_records('x.txt', data)
        self.assertEqual(len(parsed), 2)
        self.assertIn('续行', parsed[0]['content'])
        self.assertFalse(errs)

    def test_json_and_errors(self):
        data = json.dumps([{'timestamp': '2026-11-06T11:15:20', 'author': '测试', 'message': 'hi', 'chat_id': 'wxid_demo', 'chat_type': 'self'}])
        out = import_data(self.db, 'x.json', data)
        self.assertEqual(out['added'], 1)
        self.assertEqual(groups(self.db, chat_type='self')[0]['chat_type'], 'self')

    def test_action_items_and_context(self):
        data = json.dumps([
            {'time': '2026-11-06 10:00:00', 'sender': '我', 'group': '合成个人备忘', 'content': '准备测试'},
            {'time': '2026-11-06 10:01:00', 'sender': '我', 'group': '合成个人备忘', 'content': 'bug: 导出脚本 E:\\demo\\run.py 报错 https://example.com/1'},
            {'time': '2026-11-06 10:02:00', 'sender': '我', 'group': '合成个人备忘', 'content': 'TODO: 明天验证修复'},
        ], ensure_ascii=False)
        import_data(self.db, 'memo.json', data)
        notes = extract_action_items(self.db, '合成个人备忘')
        self.assertEqual(len(notes['items']), 2)
        self.assertIn('bug', notes['category_counts'])
        ctx = get_chat_context(self.db, notes['items'][1]['id'], before=1, after=1)
        self.assertEqual(len(ctx['before']), 1)
        self.assertEqual(len(ctx['after']), 1)

    def test_mcp_protocol(self):
        info = handle({'method': 'initialize'})
        self.assertIn('serverInfo', info)
        tools = handle({'method': 'tools/list'})
        self.assertEqual(len(tools['tools']), 18)

    def test_xml_parser_adapters_fts5_kanban_briefing_and_ask_hub(self):
        xml = '<msg><appmsg><type>5</type><title>DeepSeek 推理新特性</title><des>支持长上下文与缓存</des><url>https://example.com/post</url></appmsg></msg>'
        txt, meta = parse_wechat_rich_content('文件/链接/卡片', xml)
        self.assertIn('DeepSeek 推理新特性', txt)
        self.assertEqual(meta['url'], 'https://example.com/post')

        tg_json = json.dumps({
            'id': 99, 'name': 'TG测试频道',
            'messages': [{'id': 1, 'type': 'message', 'date': '2026-11-28T10:00:00+08:00', 'from': 'Alice', 'text': 'bug: 缓存失效需要修复'}],
        }, ensure_ascii=False)
        imp = import_via_adapter(self.db, 'telegram', tg_json)
        self.assertEqual(imp['added'], 1)

        fts_res = search(self.db, 'TG测试频道', '缓存失效')
        self.assertEqual((fts_res['total'], fts_res['mode']), (1, 'fts5'))

        kanban = manage_action_items(self.db)
        self.assertGreaterEqual(len(kanban['items']), 1)
        upd = update_action_item(self.db, kanban['items'][0]['id'], status='done', note='已验证')
        self.assertEqual(upd['status'], 'done')
        manual = create_manual_action_item(self.db, title='手动待办验证')
        self.assertEqual(manual['status'], 'open')

        ask = ask_hub(self.db, '缓存失效有什么记录？')
        self.assertGreaterEqual(len(ask['cited_ids']), 1)

        br = generate_briefing(self.db, period='day', anchor='2026-11-28')
        self.assertIn('每日情报简报', br['summary'])
        self.assertEqual(len(list_briefings(self.db)), 1)

        doc = run_doctor()
        self.assertTrue(doc['ok'])

    def test_web_feed_ingest_and_alert_rules(self):
        atom_xml = '''<?xml version="1.0" encoding="utf-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <title>Demo Releases</title>
          <entry>
            <id>tag:demo,2026:v0.9.0</id>
            <title>Release v0.9.0 fixes bug</title>
            <updated>2026-11-28T10:00:00Z</updated>
            <link href="https://example.com/releases/v0.9.0"/>
            <summary>Critical bug fix and API quota reset notice.</summary>
          </entry>
        </feed>'''.encode('utf-8')

        class FakeResp:
            headers = {'Content-Type': 'application/atom+xml'}
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self, n=-1): return atom_xml

        src = {'id': 'web_1', 'name': 'Demo Feed', 'target': 'https://example.com/releases.atom', 'parser': 'auto'}
        res1 = fetch_and_ingest_web_source(self.db, src, opener=lambda req, timeout=20: FakeResp(), allow_local=True)
        self.assertEqual((res1['added'], res1['duplicates']), (1, 0))
        res2 = fetch_and_ingest_web_source(self.db, src, opener=lambda req, timeout=20: FakeResp(), allow_local=True)
        self.assertEqual((res2['added'], res2['duplicates']), (0, 1))
        alerts = evaluate_alerts(self.db, res1['new_rows'])
        self.assertGreaterEqual(len(alerts), 2)
        listed = list_alerts(self.db, unread_only=True)
        self.assertEqual(listed['unread_count'], len(alerts))
        mark_alerts_read(self.db)
        self.assertEqual(list_alerts(self.db, unread_only=True)['unread_count'], 0)
        with self.assertRaises(ValueError):
            fetch_and_ingest_web_source(self.db, {'target': 'http://127.0.0.1:8765/api/session'})

    def test_visual_boards_and_anonymize(self):
        data = json.dumps([
            {'time': '2026-11-06 10:00:00', 'sender': '张三', 'group': '合成研发群', 'content': 'GPT 与 Codex 对比 https://github.com/example/a'},
            {'time': '2026-11-06 11:00:00', 'sender': '李四', 'group': '合成研发群', 'content': 'bug: 端口报错 <script>alert(1)</script>'},
        ], ensure_ascii=False)
        import_data(self.db, 'boards.json', data)
        boards = build_boards(self.db, '合成研发群', anonymize=True)
        self.assertEqual(boards['summary']['total_messages'], 2)
        self.assertEqual(boards['domain_board'][0]['domain'], 'github.com')
        self.assertTrue(all(m['name'].startswith('成员_') for m in boards['member_board']))
        rendered = render_boards_html(boards)
        self.assertIn('多维榜单与可视化看板', rendered)
        self.assertNotIn('<script>alert(1)</script>', rendered)
        self.assertNotIn('张三', rendered)

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            parse_records('data.exe', 'foo')


if __name__ == '__main__':
    unittest.main(verbosity=2)
