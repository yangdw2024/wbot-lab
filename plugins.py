"""Open-Core pluggable connector registry separating official compliant sources from opt-in community plugins."""
from __future__ import annotations

import importlib.util
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from core import DATA_ROOT


@dataclass(frozen=True)
class ConnectorInfo:
    id: str
    name: str
    tier: str  # 'official_core' | 'community_opt_in' | 'user_plugin'
    compliance: str
    direction: str  # 'inbound' | 'outbound' | 'bidirectional'
    enabled: bool
    configured: bool
    description: str


def _builtin_connectors() -> list[ConnectorInfo]:
    wdir = bool(os.environ.get('WBOT_WECHAT_DIR', '').strip())
    llm_ok = bool(os.environ.get('WBOT_LLM_BASE_URL', '').strip() and os.environ.get('WBOT_LLM_MODEL', '').strip())
    embed_ok = bool(os.environ.get('WBOT_EMBED_BASE_URL', '').strip() and os.environ.get('WBOT_EMBED_MODEL', '').strip())
    gh_ok = bool(os.environ.get('WBOT_GITHUB_TOKEN', '').strip())
    return [
        ConnectorInfo(
            id='files_standard',
            name='标准文件导入 (CSV / JSON / TXT)',
            tier='official_core',
            compliance='fully_compliant_offline',
            direction='inbound',
            enabled=True,
            configured=True,
            description='零联网导入本地合规导出的 CSV / JSON / TXT 聊天记录与备忘。',
        ),
        ConnectorInfo(
            id='multi_platform_adapters',
            name='官方导出适配器 (QQ / 抖音 / Telegram / Discord / Slack / GitHub / Markdown)',
            tier='official_core',
            compliance='fully_compliant_offline',
            direction='inbound',
            enabled=True,
            configured=True,
            description='基于各平台官方导出包或开放 API JSON 的离线解析导入，无平台协议风险。',
        ),
        ConnectorInfo(
            id='web_rss_feeds',
            name='网页 / RSS / Atom / JSON 订阅引擎',
            tier='official_core',
            compliance='fully_compliant_public_http',
            direction='inbound',
            enabled=True,
            configured=True,
            description='支持 ETag/304 缓存与 SSRF 防护的只读网页与开源 Release 订阅。',
        ),
        ConnectorInfo(
            id='outbound_webhooks',
            name='多平台告警与简报推送 (飞书 / 钉钉 / 企业微信 / Discord / 通用 Webhook)',
            tier='official_core',
            compliance='fully_compliant_opt_in',
            direction='outbound',
            enabled=True,
            configured=True,
            description='仅在用户显式填写 Webhook URL 后自动推送高优告警与定时跨源晨报。',
        ),
        ConnectorInfo(
            id='github_issues_sync',
            name='GitHub Issues 行动闭环导出',
            tier='official_core',
            compliance='fully_compliant_opt_in',
            direction='outbound',
            enabled=True,
            configured=gh_ok,
            description='将 Bug/待办看板条目一键导出为 GitHub Issue Markdown 模板，或使用环境变量 WBOT_GITHUB_TOKEN 直推仓库。',
        ),
        ConnectorInfo(
            id='mcp_stdio_server',
            name='MCP AI 助手连接器 (25 基础工具)',
            tier='official_core',
            compliance='fully_compliant_local_stdio',
            direction='outbound',
            enabled=True,
            configured=True,
            description='标准 JSON-RPC 2.0 stdio MCP 服务，供 Claude Desktop / Codex / Cursor / DSH 调用。',
        ),
        ConnectorInfo(
            id='hybrid_semantic_engine',
            name='混合语义检索引擎 (FTS5 + 本地零联网向量 / Embedding API)',
            tier='official_core',
            compliance='fully_compliant_offline_first',
            direction='bidirectional',
            enabled=True,
            configured=True,
            description=f"内置零联网离线语义哈希向量（默认启用）；{'已配置外接 Embedding API' if embed_ok else '可选配置本地 Ollama / OpenAI Embedding API'}；{'已配置 LLM' if llm_ok else '无外部 LLM 时自动降级纯证据检索'}。",
        ),
        ConnectorInfo(
            id='wechat_local_community',
            name='本机微信 4.x 只读快照连接器 (社区可选插件)',
            tier='community_opt_in',
            compliance='opt_in_local_readonly_see_DISCLOSURE',
            direction='inbound',
            enabled=wdir,
            configured=wdir,
            description='仅在本机显式传入 --wechat-dir 并由用户主动授权时启用的社区只读模块；与核心产品完全解耦，详见 DISCLOSURE。',
        ),
    ]


def discover_user_plugins() -> list[ConnectorInfo]:
    """Optionally discover third-party connector plugins under DATA_ROOT/plugins/*.py when opted in."""
    pdir = DATA_ROOT / 'plugins'
    if os.environ.get('WBOT_ENABLE_USER_PLUGINS', '').strip() != '1' or not pdir.is_dir():
        return []
    discovered: list[ConnectorInfo] = []
    for path in sorted(pdir.glob('*.py')):
        if path.name.startswith('_'):
            continue
        try:
            spec = importlib.util.spec_from_file_location(f'wbot_user_plugin_{path.stem}', path)
            if not spec or not spec.loader:
                continue
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            meta = getattr(mod, 'PLUGIN_META', None)
            if isinstance(meta, dict) and meta.get('id') and meta.get('name'):
                discovered.append(ConnectorInfo(
                    id=str(meta['id']),
                    name=str(meta['name']),
                    tier='user_plugin',
                    compliance=str(meta.get('compliance') or 'user_managed'),
                    direction=str(meta.get('direction') or 'inbound'),
                    enabled=True,
                    configured=True,
                    description=str(meta.get('description') or path.name),
                ))
        except Exception:
            continue
    return discovered


def list_connectors() -> dict:
    """Return all official core, community opt-in, and user-installed connectors."""
    items = [asdict(c) for c in (_builtin_connectors() + discover_user_plugins())]
    return {
        'architecture': 'open-core-pluggable',
        'official_count': sum(1 for c in items if c['tier'] == 'official_core'),
        'community_count': sum(1 for c in items if c['tier'] == 'community_opt_in'),
        'user_plugin_count': sum(1 for c in items if c['tier'] == 'user_plugin'),
        'connectors': items,
    }
