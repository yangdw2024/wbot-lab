import json, tempfile, unittest
from pathlib import Path
from core import connect, import_data, groups, stats, daily_report, member_profile, search, parse_records, extract_action_items, get_chat_context
from mcp_server import handle
from visual_boards import build_boards, render_boards_html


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
        self.assertEqual(len(tools['tools']), 12)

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
