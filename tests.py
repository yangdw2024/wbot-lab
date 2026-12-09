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
from ai_summary import (
    ask_hub, build_agent_prompt_bundle, generate_member_portrait,
    save_ai_config, summarize_period_ai,
)
from briefing import generate_briefing, list_briefings
from media_pipeline import enqueue_media_jobs, list_media_jobs, submit_media_text
from ops import export_diagnostic_bundle, log_event, read_recent_logs, redact_text, rotate_backups, verify_and_recover_db
from plugins import list_connectors
from report_export import export_single_report_file
from semantic_search import build_semantic_index, hybrid_search
from task_queue import TaskQueue, format_action_item_github
from tray_app import run_doctor
from wechat_snapshot import discover_account, list_wechat_accounts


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
        self.assertEqual(len(tools['tools']), 29)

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

    def test_v050_adapters_media_pipeline_and_multi_account(self):
        # 1. Telegram with forward, reply, link & media
        tg = json.dumps({
            'name': '合成TG群', 'id': 1001, 'type': 'public_supergroup',
            'messages': [
                {'id': 1, 'type': 'message', 'date': '2026-11-28T09:00:00', 'from': 'Alice', 'text': '主线发布计划'},
                {'id': 2, 'type': 'message', 'date_unixtime': '1764321000', 'from': 'Bob', 'forwarded_from': 'Ops',
                 'reply_to_message_id': 1, 'photo': 'img_01.jpg',
                 'text': ['请看 ', {'type': 'text_link', 'text': '文档', 'href': 'https://example.com/doc'}]},
            ],
        }, ensure_ascii=False)
        self.assertEqual(import_via_adapter(self.db, 'telegram', tg)['added'], 2)
        q_tg = search(self.db, '合成TG群', '转发自')
        self.assertEqual(q_tg['total'], 1)
        self.assertIn('https://example.com/doc', q_tg['messages'][0]['content'])

        # 2. Discord Data Package CSV + DiscordChatExporter JSON + Slack + GitHub PR + Markdown frontmatter
        dc_csv = 'ID,Timestamp,Contents,Attachments\n1,2026-11-28 10:00:00,修复端口监听,https://cdn.example.com/log.txt\n'
        self.assertEqual(import_via_adapter(self.db, 'discord', dc_csv, group_name='合成DC官方包')['added'], 1)

        slack = json.dumps([{'type': 'message', 'ts': '1764324000.0001', 'user_profile': {'real_name': '陈工'}, 'text': 'Slack 告警链路正常'}], ensure_ascii=False)
        self.assertEqual(import_via_adapter(self.db, 'slack', slack, group_name='合成Slack频道')['added'], 1)

        gh = json.dumps([{'number': 42, 'state': 'open', 'title': 'Add FTS5 media search', 'body': 'Support media_text',
                          'html_url': 'https://github.com/example/repo/pull/42', 'created_at': '2026-11-28T11:00:00Z',
                          'pull_request': {'url': 'https://api.github.com/pr/42'}, 'labels': [{'name': 'enhancement'}],
                          'user': {'login': 'dev1'},
                          'comments_list': [{'body': 'LGTM', 'created_at': '2026-11-28T11:05:00Z', 'user': {'login': 'rev1'}}]}])
        self.assertEqual(import_via_adapter(self.db, 'github', gh, group_name='合成GitHub')['added'], 2)

        md = '---\ndate: 2026-11-28\ntitle: 研发周记\n---\n## 架构重构\n- [ ] 完成离线语音转写队列\n'
        self.assertEqual(import_via_adapter(self.db, 'markdown', md)['added'], 1)
        self.assertEqual(search(self.db, '研发周记', '离线语音转写')['total'], 1)

        # 3. Media job queue & media_text write-back indexed by FTS5 + Ask Hub
        media_msg = json.dumps([
            {'time': '2026-11-28 12:00:00', 'sender': '语音发送者', 'group': '媒体测试群', 'content': '[语音 12s]', 'kind': '语音'},
        ], ensure_ascii=False)
        import_data(self.db, 'media.json', media_msg)
        enq = enqueue_media_jobs(self.db, group='媒体测试群')
        self.assertEqual(enq['queued'], 1)
        listed = list_media_jobs(self.db, status='pending', group='媒体测试群')
        self.assertEqual(len(listed['jobs']), 1)
        mid = listed['jobs'][0]['message_id']
        sub = submit_media_text(self.db, mid, '这段语音讨论了量子化学基组优化与集群排队策略')
        self.assertEqual(sub['status'], 'done')
        fts_hit = search(self.db, '媒体测试群', '量子化学基组')
        self.assertEqual((fts_hit['mode'], fts_hit['total']), ('fts5', 1))
        ans = ask_hub(self.db, '量子化学基组优化怎么说？', group='媒体测试群')
        self.assertIn(mid, ans['cited_ids'])
        self.assertIn('量子化学基组优化', ans['answer'])

        # 4. Multi-account WeChat discovery
        wx_root = Path(self.tmp.name) / 'xwechat_files'
        for acct_name in ('wx_acct_a', 'wx_acct_b'):
            (wx_root / acct_name / 'db_storage' / 'contact').mkdir(parents=True)
            (wx_root / acct_name / 'db_storage' / 'message').mkdir(parents=True)
            (wx_root / acct_name / 'db_storage' / 'contact' / 'contact.db').write_bytes(b'x' * 8192)
            (wx_root / acct_name / 'db_storage' / 'message' / 'message_0.db').write_bytes(b'y' * 8192)
        accts = list_wechat_accounts(wx_root)
        self.assertEqual([a['account'] for a in accts], ['wx_acct_a', 'wx_acct_b'])
        with self.assertRaises(Exception):
            discover_account(wx_root)
        chosen, _, shards = discover_account(wx_root, account_filter='wx_acct_b')
        self.assertEqual((chosen.name, len(shards)), ('wx_acct_b', 1))

    def test_v100_hybrid_semantic_ops_connectors_and_task_queue(self):
        # 1. Hybrid semantic search matches paraphrases even without exact keyword overlap
        rows = json.dumps([
            {'time': '2026-11-29 09:00:00', 'sender': '甲', 'group': '工业测试群', 'content': 'API 套餐配额用完了，明天几点刷新重置余额？'},
            {'time': '2026-11-29 09:05:00', 'sender': '乙', 'group': '工业测试群', 'content': '今天中午吃什么比较合适'},
            {'time': '2026-11-29 09:10:00', 'sender': '丙', 'group': '工业测试群', 'content': 'bug: Clash TUN 模式导致校园内网连接超时，需要配置直连规则'},
        ], ensure_ascii=False)
        import_data(self.db, 'sem.json', rows)
        idx = build_semantic_index(self.db, group='工业测试群')
        self.assertEqual(idx['indexed'], 3)
        # Query uses completely different words ("rate limit billing") that share semantic concept cluster with "配额/余额"
        hyb = hybrid_search(self.db, 'rate limit quota billing', group='工业测试群', limit=5)
        self.assertGreaterEqual(hyb['semantic_hits'], 1)
        self.assertIn('配额', hyb['messages'][0]['content'])

        # 2. Ask Hub now uses hybrid_rrf retrieval
        ans = ask_hub(self.db, 'proxy tun connection timeout workaround', group='工业测试群')
        self.assertEqual(ans['retrieval']['engine'], 'hybrid_rrf')
        self.assertTrue(any('Clash TUN' in e['content'] for e in ans['evidence']))

        # 3. GitHub Issue template export from persistent action item
        kanban = manage_action_items(self.db, group='工业测试群', category='bug')
        self.assertGreaterEqual(len(kanban['items']), 1)
        tpl = format_action_item_github(self.db, kanban['items'][0]['id'])
        self.assertTrue(tpl['title'].startswith('[Bug]'))
        self.assertIn('Clash TUN', tpl['body'])

        # 4. Open-Core connector separation
        conns = list_connectors()
        self.assertEqual(conns['architecture'], 'open-core-pluggable')
        self.assertGreaterEqual(conns['official_count'], 7)
        self.assertEqual(conns['community_count'], 1)

        # 5. Ops: PII redaction, structured JSONL logging, backup rotation, DB verify & diagnostic zip
        redacted = redact_text(r'User C:\Users\Alice logged in wxid_test12345 from 10.0.0.5 with sk-secret12345678')
        self.assertNotIn('wxid_test12345', redacted)
        self.assertNotIn('10.0.0.5', redacted)
        self.assertNotIn('sk-secret12345678', redacted)
        self.assertNotIn('Alice', redacted)
        log_event('unit_test_evt', component='test', token='super-secret-value', detail='wxid_demo9999')
        logs = read_recent_logs(limit=5)
        self.assertTrue(any(l['event'] == 'unit_test_evt' and l.get('token') == '[REDACTED]' for l in logs))
        rot = rotate_backups(self.db, keep=2)
        self.assertTrue(Path(rot['created']).is_file())
        ver = verify_and_recover_db(self.db, rebuild_fts=True)
        self.assertTrue(ver['ok'])
        diag = export_diagnostic_bundle(out_dir=Path(self.tmp.name) / 'diag')
        self.assertTrue(Path(diag['path']).is_file())

        # 6. Persistent background TaskQueue
        db_path = Path(self.tmp.name) / 'test.sqlite3'
        tq = TaskQueue(connect_fn=lambda: connect(db_path))
        try:
            job = tq.submit('db_verify', {'rebuild_fts': False})
            import time
            deadline = time.time() + 10
            while time.time() < deadline:
                cur = tq.get_job(job['id'])
                if cur['status'] in ('done', 'failed'):
                    break
                time.sleep(0.1)
            self.assertEqual(cur['status'], 'done')
            self.assertTrue(cur['result']['ok'])
        finally:
            tq.stop()

        # 7. Custom AI Agents, Period AI Summary (month/year), AI Member Portrait, Prompt Bundle & Single Report Export (.md/.html)
        from ai_summary import _ai_config_path
        ai_cfg_file = _ai_config_path()
        prev_ai_cfg = ai_cfg_file.read_text(encoding='utf-8') if ai_cfg_file.is_file() else None
        try:
            saved_ai = save_ai_config({
                'provider': 'openai_api',
                'base_url': 'http://127.0.0.1:11434/v1',
                'model': 'qwen2.5:7b',
                'custom_agents': [{'id': 'chem_agent', 'name': '科研助手', 'system_prompt': '提炼技术参数与结论，附 [#ID]'}],
            })
            self.assertTrue(saved_ai['configured'])
            self.assertTrue(any(a['id'] == 'chem_agent' for a in saved_ai['agents']))

            class _FakeLLMResp:
                def __init__(self, text):
                    self._body = json.dumps({'choices': [{'message': {'content': text}}]}).encode('utf-8')
                def __enter__(self): return self
                def __exit__(self, *a): pass
                def read(self): return self._body

            mid_first = self.db.execute("SELECT id FROM messages WHERE group_name='工业测试群' ORDER BY id ASC LIMIT 1").fetchone()[0]
            ps = summarize_period_ai(
                self.db, '工业测试群', 'month', '2026-11-29', agent_id='chem_agent',
                opener=lambda req, timeout=90: _FakeLLMResp(f'## 月度总结\n- 配额重置跟踪 [#{mid_first}]'),
            )
            self.assertEqual((ps['period'], ps['agent'], ps['cited_ids']), ('month', '科研助手', [mid_first]))

            portrait = generate_member_portrait(
                self.db, '工业测试群', '甲',
                opener=lambda req, timeout=90: _FakeLLMResp(f'## 成员肖像\n- 关注配额与计费 [#{mid_first}]'),
            )
            self.assertEqual((portrait['member'], portrait['cited_ids']), ('甲', [mid_first]))

            br_year = generate_briefing(self.db, period='year', anchor='2026-11-29', group='工业测试群')
            self.assertIn('年度情报简报', br_year['summary'])

            bundle = build_agent_prompt_bundle(self.db, group='工业测试群', member='甲')
            self.assertIn('成员「甲」', bundle['prompt_text'])

            exp_md = export_single_report_file('测试总结', ps['summary'], fmt='md', out_dir=Path(self.tmp.name) / 'exports')
            exp_html = export_single_report_file('测试总结', ps['summary'], fmt='html', out_dir=Path(self.tmp.name) / 'exports')
            self.assertTrue(Path(exp_md['path']).is_file())
            self.assertIn('<!doctype html>', Path(exp_html['path']).read_text(encoding='utf-8'))
        finally:
            if prev_ai_cfg is None:
                ai_cfg_file.unlink(missing_ok=True)
            else:
                ai_cfg_file.write_text(prev_ai_cfg, encoding='utf-8')

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            parse_records('data.exe', 'foo')

    def test_qq_douyin_adapters_and_social_mcp(self):
        from adapters import detect_adapter_format, import_via_adapter
        from mcp_server import run_tool
        qq_txt = '2026-12-08 10:00:00 小明(123456)\n大家好，测试QQ导出导入\n2026-12-08 10:01:00 小红(654321)\n收到，准备排查报错\n'
        self.assertEqual(detect_adapter_format(qq_txt), 'qq')
        r_qq = import_via_adapter(self.db, 'auto', qq_txt, group_name='QQ技术群')
        self.assertEqual((r_qq['adapter_format'], r_qq['added']), ('qq', 2))
        dy_json = json.dumps([{'author': 'dy_creator', 'time': '2026-12-08 11:00:00', 'comment': '抖音评论同步测试', 'aweme_id': '7001'}], ensure_ascii=False)
        self.assertEqual(detect_adapter_format(dy_json), 'douyin')
        r_dy = import_via_adapter(self.db, 'auto', dy_json, group_name='抖音评论区')
        self.assertEqual((r_dy['adapter_format'], r_dy['added']), ('douyin', 1))
        dy_csv = '昵称,时间,评论内容,视频\n粉丝A,2026-12-08 11:05:00,期待更新,视频1\n'
        r_dy_csv = import_via_adapter(self.db, 'douyin', dy_csv)
        self.assertEqual(r_dy_csv['added'], 1)
        plats = run_tool('list_social_platforms', {})
        ids = {x['id'] for x in plats['platforms']}
        self.assertTrue({'wechat', 'qq', 'douyin', 'telegram'}.issubset(ids))
        r_imp = run_tool('import_social_chat', {'format': 'qq', 'text': '2026-12-08 12:00:00 MCP测试(999)\n通过MCP导入QQ记录\n', 'group_name': 'MCP_QQ群'})
        self.assertGreaterEqual(r_imp['added'] + r_imp.get('duplicates', 0), 1)
        bd = run_tool('get_social_platform_breakdown', {})
        bd_map = {x['platform']: x['messages'] for x in bd['platforms']}
        self.assertGreaterEqual(bd_map.get('qq', 0), 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
