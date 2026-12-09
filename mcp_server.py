"""MCP tool server over standard JSON-RPC 2.0 stdio (newline-delimited). No dependencies."""
import json
import os
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from adapters import SUPPORTED_SOCIAL_PLATFORMS, import_via_adapter
from ai_summary import ask_hub, generate_member_portrait
from briefing import generate_briefing
from core import (
    APP_VERSION, connect, daily_report, extract_action_items, get_chat_context,
    groups, list_alerts, manage_action_items, mark_alerts_read,
    member_profile, search, stats, update_action_item,
)
from media_pipeline import enqueue_media_jobs, list_media_jobs, submit_media_text
from ops import export_diagnostic_bundle
from plugins import list_connectors
from reports import data_coverage, messages_by_range, period_report
from semantic_search import build_semantic_index, hybrid_search
from sources import load_alert_rules, load_sources
from task_queue import format_action_item_github
from visual_boards import build_boards

BASE_TOOLS = [
    {
        'name': 'list_groups',
        'description': '列出本地已导入会话（含群聊与私聊/自我备忘）及消息量',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'chat_type': {'type': 'string', 'enum': ['group', 'private', 'self', 'service', 'imported']},
            },
        },
    },
    {
        'name': 'list_chats',
        'description': '列出本地已导入的全部会话（群聊、私聊、自我备忘）及其类型、时间范围和消息数',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'chat_type': {'type': 'string', 'enum': ['group', 'private', 'self', 'service', 'imported']},
            },
        },
    },
    {
        'name': 'get_group_stats',
        'description': '查询会话消息统计、成员排名、日期趋势和关键词话题',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'group': {'type': 'string', 'description': '会话名称（不填为全部）'},
                'chat_type': {'type': 'string', 'enum': ['group', 'private', 'self', 'service', 'imported']},
            },
        },
    },
    {
        'name': 'get_daily_report',
        'description': '获取指定日期的可追溯日报',
        'inputSchema': {
            'type': 'object',
            'properties': {'group': {'type': 'string'}, 'day': {'type': 'string', 'description': 'YYYY-MM-DD'}},
            'required': ['group', 'day'],
        },
    },
    {
        'name': 'get_member_profile',
        'description': '查询指定成员发言统计与原文证据（不做心理推断）',
        'inputSchema': {
            'type': 'object',
            'properties': {'group': {'type': 'string'}, 'member': {'type': 'string'}},
            'required': ['group', 'member'],
        },
    },
    {
        'name': 'search_messages',
        'description': '在本地数据库中按关键词/正则、成员、会话类型和日期范围检索聊天原文',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'group': {'type': 'string'},
                'keyword': {'type': 'string'},
                'member': {'type': 'string'},
                'day': {'type': 'string'},
                'start': {'type': 'string', 'description': '起始日期 YYYY-MM-DD（含）'},
                'end': {'type': 'string', 'description': '结束日期 YYYY-MM-DD（不含）'},
                'chat_type': {'type': 'string', 'enum': ['group', 'private', 'self', 'service', 'imported']},
                'kind': {'type': 'string'},
                'regex': {'type': 'boolean'},
                'newest_first': {'type': 'boolean'},
                'limit': {'type': 'integer', 'minimum': 1, 'maximum': 200},
                'offset': {'type': 'integer', 'minimum': 0},
            },
        },
    },
    {
        'name': 'get_data_coverage',
        'description': '查看指定会话已收录的时间范围与类型；不代表完整历史',
        'inputSchema': {'type': 'object', 'properties': {'group': {'type': 'string'}}, 'required': ['group']},
    },
    {
        'name': 'get_period_report',
        'description': '按日、周、月或年统计已收录消息并返回消息 ID 引用；这是规则统计而非语义推断',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'group': {'type': 'string'},
                'period': {'type': 'string', 'enum': ['day', 'week', 'month', 'year']},
                'anchor': {'type': 'string', 'description': '周期内任一天，YYYY-MM-DD'},
            },
            'required': ['group', 'period', 'anchor'],
        },
    },
    {
        'name': 'get_messages_by_range',
        'description': '按日期范围分页读取消息原文；结束日期不包含在范围内，使用返回的 cursor 与 snapshot_max_id 继续读取',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'group': {'type': 'string'},
                'start': {'type': 'string'},
                'end': {'type': 'string'},
                'limit': {'type': 'integer', 'minimum': 1, 'maximum': 200},
                'cursor': {'type': 'object', 'properties': {'ts': {'type': 'string'}, 'id': {'type': 'integer'}}, 'required': ['ts', 'id']},
                'snapshot_max_id': {'type': 'integer', 'minimum': 0},
            },
            'required': ['group', 'start', 'end'],
        },
    },
    {
        'name': 'extract_action_items',
        'description': '提取群聊或个人备忘会话（如 Bug 记录窗口）中的 Bug/报错、待办、代码路径和链接线索',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'group': {'type': 'string', 'description': '会话名称（不填则跨所有已导入会话提取）'},
                'chat_type': {'type': 'string', 'enum': ['group', 'private', 'self', 'service', 'imported']},
                'start': {'type': 'string'},
                'end': {'type': 'string'},
                'category': {'type': 'string', 'enum': ['bug', 'todo', 'code', 'link']},
                'keyword': {'type': 'string'},
                'limit': {'type': 'integer', 'minimum': 1, 'maximum': 200},
            },
        },
    },
    {
        'name': 'get_chat_context',
        'description': '按消息 ID 获取同会话的前后上下文消息，用于核查完整对话脉络',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'message_id': {'type': 'integer', 'minimum': 1},
                'before': {'type': 'integer', 'minimum': 0, 'maximum': 50},
                'after': {'type': 'integer', 'minimum': 0, 'maximum': 50},
            },
            'required': ['message_id'],
        },
    },
    {
        'name': 'get_visual_boards',
        'description': '生成指定会话的多维榜单数据：成员发言榜、24小时热力分布、AI模型/工具热度榜、分享域名资源榜与峰值日排行',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'group': {'type': 'string', 'description': '会话名称（不填为全部）'},
                'chat_type': {'type': 'string', 'enum': ['group', 'private', 'self', 'service', 'imported', 'web_feed']},
                'start': {'type': 'string'},
                'end': {'type': 'string'},
                'top_n': {'type': 'integer', 'minimum': 5, 'maximum': 100},
                'anonymize': {'type': 'boolean'},
            },
        },
    },
    {
        'name': 'list_alerts',
        'description': '查看实时监控规则触发的重要信息告警流（支持筛选未读、来源或严重级别）',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'unread_only': {'type': 'boolean'},
                'group': {'type': 'string'},
                'severity': {'type': 'string', 'enum': ['high', 'medium', 'info']},
                'limit': {'type': 'integer', 'minimum': 1, 'maximum': 200},
            },
        },
    },
    {
        'name': 'list_sources',
        'description': '列出当前配置的多源监控订阅（微信群聊/私聊与网页/RSS信息源）与告警规则',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'ask_hub',
        'description': '跨所有已收录群聊、个人备忘与网页源进行 FTS5/上下文证据检索，并在已配置本机模型时生成严格带 [#ID] 引用的问答回答',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'question': {'type': 'string', 'description': '自然语言问题'},
                'group': {'type': 'string'},
                'chat_type': {'type': 'string', 'enum': ['group', 'private', 'self', 'service', 'imported', 'web_feed']},
                'start': {'type': 'string'},
                'end': {'type': 'string'},
                'top_k': {'type': 'integer', 'minimum': 5, 'maximum': 60},
            },
            'required': ['question'],
        },
    },
    {
        'name': 'generate_briefing',
        'description': '生成每日、每周、每月或年度跨信息源汇总简报（聚合群聊、个人备忘、网页订阅、告警与 Bug/待办）',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'period': {'type': 'string', 'enum': ['day', 'week', 'month', 'year']},
                'anchor': {'type': 'string', 'description': 'YYYY-MM-DD（省略则取当天）'},
                'group': {'type': 'string'},
                'use_llm': {'type': 'boolean'},
                'agent_id': {'type': 'string'},
            },
        },
    },
    {
        'name': 'list_action_items',
        'description': '列出已持久化的 Bug/TODO/代码/链接行动看板条目及状态统计',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'group': {'type': 'string'},
                'category': {'type': 'string', 'enum': ['bug', 'todo', 'idea', 'code', 'link']},
                'status': {'type': 'string', 'enum': ['open', 'in_progress', 'done', 'ignored']},
                'keyword': {'type': 'string'},
                'limit': {'type': 'integer', 'minimum': 1, 'maximum': 200},
            },
        },
    },
    {
        'name': 'update_action_item',
        'description': '更新持久化的 Bug/待办条目状态（open/in_progress/done/ignored）、优先级或备注',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'id': {'type': 'integer', 'minimum': 1},
                'status': {'type': 'string', 'enum': ['open', 'in_progress', 'done', 'ignored']},
                'priority': {'type': 'string', 'enum': ['high', 'medium', 'info']},
                'note': {'type': 'string'},
            },
            'required': ['id'],
        },
    },
    {
        'name': 'list_media_jobs',
        'description': '列出待转写/OCR 或已完成的本地媒体任务队列（语音/图片/视频），可选先自动扫描入队',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'group': {'type': 'string'},
                'status': {'type': 'string', 'enum': ['pending', 'done', 'failed']},
                'auto_enqueue': {'type': 'boolean', 'description': '为 true 时先扫描未转写媒体消息入队'},
                'limit': {'type': 'integer', 'minimum': 1, 'maximum': 200},
            },
        },
    },
    {
        'name': 'submit_media_text',
        'description': '将语音转写或图片 OCR 文本回写到指定消息的 media_text 并刷新 FTS5 中文全文索引',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'message_id': {'type': 'integer', 'minimum': 1},
                'text': {'type': 'string', 'description': '转写或 OCR 提取的文本正文'},
                'error': {'type': 'string', 'description': '若处理失败则记录错误原因'},
            },
            'required': ['message_id'],
        },
    },
    {
        'name': 'hybrid_search',
        'description': '结合 FTS5 全文检索与本地零联网/Embedding 语义向量的 RRF 混合检索，支持语义近义词与模糊意图匹配',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'query': {'type': 'string', 'description': '自然语言检索词或问题'},
                'group': {'type': 'string'},
                'chat_type': {'type': 'string', 'enum': ['group', 'private', 'self', 'service', 'imported', 'web_feed']},
                'start': {'type': 'string'},
                'end': {'type': 'string'},
                'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100},
            },
            'required': ['query'],
        },
    },
    {
        'name': 'build_semantic_index',
        'description': '增量构建或刷新本地 SQLite 语义向量索引（默认零联网 256 维本地语义哈希，也可使用配置的 Embedding API）',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'group': {'type': 'string'},
                'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100000},
            },
        },
    },
    {
        'name': 'list_connectors',
        'description': '列出 W-BOT Hub 的 Open-Core 官方合规连接器、社区可选插件与用户插件状态',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'export_action_item_github',
        'description': '将指定 Bug/待办行动条目格式化为带原文上下文证据的 GitHub Issue Markdown 模板',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'id': {'type': 'integer', 'minimum': 1},
            },
            'required': ['id'],
        },
    },
    {
        'name': 'export_diagnostics',
        'description': '导出自动脱敏（去除微信号、密钥、内网 IP 与本机用户名）的系统健康诊断包 .zip',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'generate_member_portrait',
        'description': '基于成员历史发言与 [#ID] 证据，调用已配置或自定义 AI Agent 生成结构化成员深度肖像',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'group': {'type': 'string'},
                'member': {'type': 'string'},
                'focus': {'type': 'string'},
                'agent_id': {'type': 'string'},
            },
            'required': ['member'],
        },
    },
]

LIVE_SYNC_TOOLS = [
    {
        'name': 'list_live_wechat_chats',
        'description': '只读列出本机已登录微信中有消息记录的群聊与私聊会话元数据（仅在显式开启 --enable-live-sync 时可用）',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'sync_wechat_chat',
        'description': '从本机已登录微信同步指定授权会话（群聊、私聊或自我备忘对话）到本地分析库（仅在显式开启 --enable-live-sync 时可用）',
        'inputSchema': {
            'type': 'object',
            'properties': {'chat': {'type': 'string', 'description': '会话名称、备注、昵称或微信号/群ID'}},
            'required': ['chat'],
        },
    },
]


def _live_sync_enabled() -> bool:
    return (
        os.environ.get('WBOT_MCP_LIVE_SYNC', '').strip() == '1'
        and bool(os.environ.get('WBOT_WECHAT_DIR', '').strip())
    )


BASE_TOOLS.extend([
    {'name': 'list_social_platforms', 'description': '列出 W-BOT Hub 支持的全部社交与 IM 平台适配器（微信、QQ、抖音、Telegram、Discord、Slack 等）', 'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'import_social_chat', 'description': '通过统一社交适配器导入 QQ / 抖音 / Telegram / Discord / Slack / Markdown 导出文本', 'inputSchema': {'type': 'object', 'properties': {'format': {'type': 'string', 'enum': ['auto', 'qq', 'douyin', 'telegram', 'discord', 'slack', 'github', 'markdown']}, 'text': {'type': 'string', 'description': '导出文件原始文本（TXT/JSON/CSV/MD）'}, 'group_name': {'type': 'string', 'description': '可选：会话名称'}}, 'required': ['text']}},
    {'name': 'get_social_platform_breakdown', 'description': '按社交平台（微信、QQ、抖音、Telegram、Discord、Slack 等）汇总本地会话数与消息量', 'inputSchema': {'type': 'object', 'properties': {}}},
])

def active_tools():
    return BASE_TOOLS + (LIVE_SYNC_TOOLS if _live_sync_enabled() else [])


def run_tool(name, args):
    if name in ('list_live_wechat_chats', 'sync_wechat_chat'):
        if not _live_sync_enabled():
            raise ValueError('当前 MCP 服务未开启实时微信同步（需显式传入 --enable-live-sync 和 --wechat-dir）')
        from wechat_source import list_wechat_chats, sync_target_chat
        if name == 'list_live_wechat_chats':
            return list_wechat_chats()
        return sync_target_chat(args.get('chat', ''))

    db = connect()
    try:
        if name in ('list_groups', 'list_chats'):
            return groups(db, chat_type=args.get('chat_type', ''))
        if name == 'get_group_stats':
            return stats(db, args.get('group', ''), chat_type=args.get('chat_type', ''))
        if name == 'get_daily_report':
            return daily_report(db, args.get('group', ''), args.get('day', ''))
        if name == 'get_member_profile':
            return member_profile(db, args.get('group', ''), args.get('member', ''))
        if name == 'search_messages':
            return search(
                db,
                args.get('group', ''),
                args.get('keyword', ''),
                args.get('member', ''),
                args.get('day', ''),
                min(int(args.get('limit', 50)), 200),
                args.get('offset', 0),
                start=args.get('start', ''),
                end=args.get('end', ''),
                chat_type=args.get('chat_type', ''),
                kind=args.get('kind', ''),
                regex=bool(args.get('regex', False)),
                newest_first=bool(args.get('newest_first', False)),
            )
        if name == 'get_data_coverage':
            return data_coverage(db, args.get('group', ''))
        if name == 'get_period_report':
            return period_report(db, args.get('group', ''), args.get('period', ''), args.get('anchor', ''))
        if name == 'get_messages_by_range':
            return messages_by_range(
                db, args.get('group', ''), args.get('start', ''), args.get('end', ''),
                limit=args.get('limit', 100), cursor=args.get('cursor'),
                snapshot_max_id=args.get('snapshot_max_id'),
            )
        if name == 'extract_action_items':
            return extract_action_items(
                db, args.get('group', ''),
                chat_type=args.get('chat_type', ''),
                start=args.get('start', ''),
                end=args.get('end', ''),
                category=args.get('category', ''),
                keyword=args.get('keyword', ''),
                limit=min(int(args.get('limit', 100)), 200),
            )
        if name == 'get_chat_context':
            return get_chat_context(
                db, args.get('message_id'),
                before=args.get('before', 5), after=args.get('after', 5),
            )
        if name == 'get_visual_boards':
            return build_boards(
                db, args.get('group', ''),
                chat_type=args.get('chat_type', ''),
                start=args.get('start', ''), end=args.get('end', ''),
                top_n=args.get('top_n', 20),
                anonymize=bool(args.get('anonymize', False)),
            )
        if name == 'list_alerts':
            return list_alerts(
                db,
                unread_only=bool(args.get('unread_only', False)),
                group=args.get('group', ''),
                severity=args.get('severity', ''),
                limit=min(int(args.get('limit', 100)), 200),
            )
        if name == 'list_sources':
            return {'sources': load_sources(), 'rules': load_alert_rules()}
        if name == 'ask_hub':
            return ask_hub(
                db, args.get('question', ''),
                group=args.get('group', ''), chat_type=args.get('chat_type', ''),
                start=args.get('start', ''), end=args.get('end', ''),
                top_k=args.get('top_k', 25),
            )
        if name == 'generate_briefing':
            return generate_briefing(
                db, period=args.get('period', 'day'), anchor=args.get('anchor', ''),
                group=args.get('group', ''), use_llm=bool(args.get('use_llm', False)),
                agent_id=args.get('agent_id', 'analyst'),
            )
        if name == 'list_action_items':
            return manage_action_items(
                db, group=args.get('group', ''), category=args.get('category', ''),
                status=args.get('status', ''), keyword=args.get('keyword', ''),
                limit=min(int(args.get('limit', 100)), 200),
            )
        if name == 'update_action_item':
            return update_action_item(
                db, args.get('id'), status=args.get('status'),
                priority=args.get('priority'), note=args.get('note'),
            )
        if name == 'list_media_jobs':
            queued_info = None
            if args.get('auto_enqueue'):
                queued_info = enqueue_media_jobs(db, group=args.get('group', ''))
            res = list_media_jobs(
                db, status=args.get('status', ''), group=args.get('group', ''),
                limit=min(int(args.get('limit', 50)), 200),
            )
            if queued_info is not None:
                res['enqueued'] = queued_info
            return res
        if name == 'submit_media_text':
            return submit_media_text(
                db, args.get('message_id'), args.get('text', ''),
                error=args.get('error', ''),
            )
        if name == 'hybrid_search':
            return hybrid_search(
                db, args.get('query', ''),
                group=args.get('group', ''), chat_type=args.get('chat_type', ''),
                start=args.get('start', ''), end=args.get('end', ''),
                limit=min(int(args.get('limit', 25)), 100),
            )
        if name == 'build_semantic_index':
            return build_semantic_index(
                db, group=args.get('group', ''), limit=min(int(args.get('limit', 50000)), 100000),
            )
        if name == 'list_social_platforms':
            return {'platforms': SUPPORTED_SOCIAL_PLATFORMS}
        if name == 'import_social_chat':
            return import_via_adapter(db, args.get('format', 'auto'), args.get('text', ''), group_name=args.get('group_name', ''))
        if name == 'get_social_platform_breakdown':
            rows = db.execute('SELECT chat_id, COUNT(*) AS cnt FROM messages GROUP BY chat_id').fetchall()
            buckets = {}
            for cid, cnt in rows:
                c = str(cid or '').lower()
                pl = 'qq' if c.startswith('qq:') else ('douyin' if c.startswith('dy:') else ('telegram' if c.startswith('tg_') else ('discord' if c.startswith('dc_') else ('slack' if c.startswith('slack_') else ('github' if c.startswith('gh_') else ('markdown' if c.startswith('md:') else 'wechat'))))))
                b = buckets.setdefault(pl, {'platform': pl, 'chats': 0, 'messages': 0})
                b['chats'] += 1
                b['messages'] += int(cnt)
            return {'platforms': sorted(buckets.values(), key=lambda x: -x['messages'])}
        if name == 'list_connectors':
            return list_connectors()
        if name == 'export_action_item_github':
            return format_action_item_github(db, int(args.get('id', 0)))
        if name == 'export_diagnostics':
            return export_diagnostic_bundle()
        if name == 'generate_member_portrait':
            return generate_member_portrait(
                db, args.get('group', ''), args.get('member', ''),
                focus=args.get('focus', ''), agent_id=args.get('agent_id', 'portrait_profiler'),
            )
        raise ValueError('未知工具 ' + str(name))
    finally:
        db.close()


def handle(req):
    method = req.get('method')
    params = req.get('params') or {}
    if method == 'initialize':
        return {
            'protocolVersion': '2024-11-05',
            'capabilities': {'tools': {'listChanged': False}},
            'serverInfo': {'name': 'wbot-hub-mcp', 'version': APP_VERSION},
        }
    if method == 'ping':
        return {}
    if method == 'tools/list':
        return {'tools': active_tools()}
    if method == 'tools/call':
        try:
            result = run_tool(params.get('name'), params.get('arguments') or {})
            return {'content': [{'type': 'text', 'text': json.dumps(result, ensure_ascii=False)}]}
        except Exception as exc:
            return {'content': [{'type': 'text', 'text': str(exc)}], 'isError': True}
    if method and method.startswith('notifications/'):
        return None
    raise ValueError('不支持的方法 ' + str(method))


def main():
    # stdout is reserved for MCP JSON-RPC frames.
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    for line in sys.stdin:
        req = None
        try:
            req = json.loads(line)
            if not isinstance(req, dict):
                raise ValueError('请求必须是 JSON 对象')
            result = handle(req)
            if 'id' not in req or result is None:
                continue
            ans = {'jsonrpc': '2.0', 'id': req['id'], 'result': result}
        except json.JSONDecodeError:
            ans = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'JSON 解析失败'}}
        except Exception as exc:
            ans = {'jsonrpc': '2.0', 'id': req.get('id') if isinstance(req, dict) else None, 'error': {'code': -32603, 'message': str(exc)}}
        sys.stdout.write(json.dumps(ans, ensure_ascii=False) + '\n')
        sys.stdout.flush()


if __name__ == '__main__':
    main()
