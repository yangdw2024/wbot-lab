"""Hybrid semantic search engine: zero-network local vector index + optional Embedding API + FTS5 RRF fusion."""
from __future__ import annotations

import array
import hashlib
import json
import math
import os
import re
import urllib.error
import urllib.request
from datetime import datetime
from urllib.parse import urlparse

from core import _build_query_clauses, search

try:
    import numpy as _np  # type: ignore
except ImportError:
    _np = None

LOCAL_MODEL_ID = 'local-semantic-hash-256'
LOCAL_DIM = 256

_ASCII_WORD_RE = re.compile(r'[a-z0-9_.-]{2,}', re.IGNORECASE)
_CJK_SPAN_RE = re.compile(r'[\u4e00-\u9fff]+')

# Bilingual concept synonym bridges so zero-network semantic search matches intent across paraphrases
_CONCEPT_CLUSTERS: dict[str, tuple[str, ...]] = {
    '__c_quota': ('额度', '配额', '限流', '限额', '重置', '余额', '套餐', '订阅', '续费', '白嫖', '费用', '扣费', '账单', 'quota', 'rate', 'limit', 'reset', 'billing', 'subscription', '429', 'credit'),
    '__c_error': ('报错', '异常', '崩溃', '闪退', '失败', '故障', '超时', '挂了', '卡死', '断连', '错误', 'bug', 'error', 'exception', 'traceback', 'crash', 'timeout', '502', '500', '503', '403', 'broken', 'fail'),
    '__c_fix': ('修复', '解决', '方案', '绕过', '排查', '定位', '补丁', '优化', '恢复', '根因', 'fix', 'solve', 'workaround', 'patch', 'debug', 'resolve', 'repair'),
    '__c_deploy': ('部署', '打包', '发布', '构建', '上线', '安装', '镜像', '端口', '启动', '守护', '托盘', 'deploy', 'build', 'release', 'package', 'docker', 'exe', 'install', 'port', 'ci'),
    '__c_model': ('模型', '推理', '上下文', '提示词', '权重', '量化', '微调', '大模型', '智能体', 'llm', 'gpt', 'claude', 'gemini', 'deepseek', 'qwen', 'codex', 'agent', 'mcp', 'ollama', 'embedding', 'rag'),
    '__c_network': ('代理', '校园网', '内网', '隧道', '证书', '局域网', '防火墙', '反代', '转发', '网络', 'proxy', 'clash', 'tun', 'vpn', 'tailscale', 'ssl', 'tls', 'dns', 'webhook', 'lan', 'ssrf'),
    '__c_perf': ('性能', '速度', '耗时', '延迟', '内存', '显存', '并发', '索引', '缓存', '压测', '基准', 'perf', 'latency', 'slow', 'fast', 'memory', 'gpu', 'vram', 'cache', 'fts5', 'sqlite', 'benchmark'),
    '__c_media': ('语音', '音频', '图片', '截图', '视频', '转写', '识别', '字幕', 'voice', 'audio', 'image', 'screenshot', 'video', 'whisper', 'ocr'),
    '__c_research': ('论文', '文献', '实验', '计算', '模拟', '分子', '量子', '集群', '队列', '超算', 'paper', 'gaussian', 'gromacs', 'multiwfn', 'vmd', 'hpc', 'slurm', 'sge'),
    '__c_todo': ('待办', '计划', '任务', '提醒', '备忘', '日程', '简报', '看板', '工单', 'todo', 'task', 'reminder', 'briefing', 'kanban', 'issue'),
}


def embedding_config() -> dict:
    base_url = os.environ.get('WBOT_EMBED_BASE_URL', '').strip().rstrip('/')
    model = os.environ.get('WBOT_EMBED_MODEL', '').strip()
    api_key = os.environ.get('WBOT_EMBED_API_KEY', '').strip() or os.environ.get('WBOT_LLM_API_KEY', '').strip()
    configured = bool(base_url and model)
    is_local = False
    if base_url:
        host = (urlparse(base_url).hostname or '').lower()
        is_local = host in ('127.0.0.1', 'localhost', '::1')
    return {
        'api_configured': configured,
        'base_url': base_url,
        'model': model if configured else LOCAL_MODEL_ID,
        'is_local': True if not configured else is_local,
        'has_api_key': bool(api_key),
        'numpy_accelerated': _np is not None,
    }


def _pack_vector(vec: list[float]) -> bytes:
    arr = array.array('f', vec)
    return arr.tobytes()


def _unpack_vector(blob: bytes) -> array.array:
    arr = array.array('f')
    arr.frombytes(blob)
    return arr


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8', errors='replace')).hexdigest()[:20]


def _local_embed_one(text: str) -> list[float]:
    """Deterministic, zero-network 256-dim semantic hashing vector with bilingual concept bridges."""
    raw = str(text or '').strip()
    if not raw:
        return [0.0] * LOCAL_DIM
    lower = raw.lower()
    vec = [0.0] * LOCAL_DIM

    def add_feature(tok: str, weight: float) -> None:
        h = hashlib.md5(tok.encode('utf-8')).digest()
        idx = ((h[0] << 8) | h[1]) % LOCAL_DIM
        sign = 1.0 if (h[2] & 1) else -1.0
        vec[idx] += sign * weight
        # Second projection to reduce hash collisions
        idx2 = ((h[3] << 8) | h[4]) % LOCAL_DIM
        sign2 = 1.0 if (h[5] & 1) else -1.0
        vec[idx2] += sign2 * (weight * 0.5)

    # 1. Concept cluster bridge hits
    for cid, terms in _CONCEPT_CLUSTERS.items():
        hits = sum(1 for t in terms if t in lower)
        if hits:
            add_feature(cid, min(3.2, 1.8 + 0.4 * hits))

    # 2. ASCII words + character trigrams
    seen_words = 0
    for m in _ASCII_WORD_RE.finditer(lower):
        w = m.group(0)
        add_feature('w:' + w, 1.5)
        if len(w) >= 4:
            for i in range(min(len(w) - 2, 10)):
                add_feature('t:' + w[i:i + 3], 0.55)
        seen_words += 1
        if seen_words >= 200:
            break

    # 3. CJK bigrams and unigrams
    cjk_count = 0
    for m in _CJK_SPAN_RE.finditer(raw):
        span = m.group(0)
        for i in range(len(span) - 1):
            add_feature('b:' + span[i:i + 2], 1.45)
            cjk_count += 1
            if cjk_count >= 300:
                break
        for ch in span[:120]:
            add_feature('c:' + ch, 0.35)
        if cjk_count >= 300:
            break

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 1e-12:
        inv = 1.0 / norm
        return [v * inv for v in vec]
    return vec


def _api_embed_batch(texts: list[str], *, allow_remote: bool = False, opener=None) -> tuple[list[list[float]], str]:
    cfg = embedding_config()
    if not cfg['api_configured'] or (not cfg['is_local'] and not allow_remote):
        return [_local_embed_one(t) for t in texts], LOCAL_MODEL_ID
    endpoint = cfg['base_url']
    if not endpoint.endswith('/embeddings'):
        endpoint += '/embeddings'
    headers = {'Content-Type': 'application/json'}
    api_key = os.environ.get('WBOT_EMBED_API_KEY', '').strip() or os.environ.get('WBOT_LLM_API_KEY', '').strip()
    if api_key:
        headers['Authorization'] = 'Bearer ' + api_key
    body = json.dumps({'model': cfg['model'], 'input': [t[:2000] for t in texts]}, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(endpoint, data=body, headers=headers, method='POST')
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(req, timeout=45) as resp:
            payload = json.loads(resp.read().decode('utf-8'))
        data = sorted(payload.get('data') or [], key=lambda x: x.get('index', 0))
        vecs: list[list[float]] = []
        for item in data:
            v = [float(x) for x in item['embedding']]
            norm = math.sqrt(sum(x * x for x in v))
            if norm > 1e-12:
                v = [x / norm for x in v]
            vecs.append(v)
        if len(vecs) == len(texts):
            return vecs, cfg['model']
    except (urllib.error.URLError, KeyError, ValueError, json.JSONDecodeError):
        pass
    return [_local_embed_one(t) for t in texts], LOCAL_MODEL_ID


def _row_text_for_embed(row) -> str:
    parts = []
    if row['content_status'] == 'provided_text' and row['content']:
        parts.append(str(row['content']))
    if row['media_text']:
        parts.append(str(row['media_text']))
    return '\n'.join(parts).strip()


def build_semantic_index(
    conn,
    *,
    group: str = '',
    limit: int = 50000,
    allow_remote: bool = False,
    opener=None,
    progress_cb=None,
) -> dict:
    """Incrementally compute and store normalized embeddings in message_embeddings."""
    cfg = embedding_config()
    active_model = cfg['model'] if (cfg['api_configured'] and (cfg['is_local'] or allow_remote)) else LOCAL_MODEL_ID
    cond = ["(content_status='provided_text' OR media_text IS NOT NULL)"]
    values: list = []
    if group:
        cond.append('(chat_key=? OR group_name=?)')
        values.extend([group, group])
    where = 'WHERE ' + ' AND '.join(cond)
    rows = conn.execute(
        f'SELECT id, content, content_status, media_text FROM messages {where} ORDER BY id DESC LIMIT ?',
        values + [min(max(int(limit), 1), 200000)],
    ).fetchall()

    existing = {
        int(r['message_id']): (r['model'], r['content_hash'])
        for r in conn.execute('SELECT message_id, model, content_hash FROM message_embeddings')
    }
    to_index: list[tuple[int, str, str]] = []
    for r in rows:
        txt = _row_text_for_embed(r)
        if not txt:
            continue
        ch = _content_hash(txt)
        prev = existing.get(int(r['id']))
        if prev and prev[0] == active_model and prev[1] == ch:
            continue
        to_index.append((int(r['id']), txt, ch))

    now = datetime.now().astimezone().isoformat(timespec='seconds')
    indexed = 0
    batch_size = 32 if active_model != LOCAL_MODEL_ID else 500
    total_todo = len(to_index)
    used_model = active_model

    for start_i in range(0, total_todo, batch_size):
        chunk = to_index[start_i:start_i + batch_size]
        texts = [c[1] for c in chunk]
        if active_model == LOCAL_MODEL_ID:
            vecs = [_local_embed_one(t) for t in texts]
            used_model = LOCAL_MODEL_ID
        else:
            vecs, used_model = _api_embed_batch(texts, allow_remote=allow_remote, opener=opener)
        records = [
            (chunk[i][0], used_model, len(vecs[i]), _pack_vector(vecs[i]), chunk[i][2], now)
            for i in range(len(chunk))
        ]
        with conn:
            conn.executemany(
                'INSERT OR REPLACE INTO message_embeddings(message_id, model, dim, vector, content_hash, updated_at) '
                'VALUES (?,?,?,?,?,?)',
                records,
            )
        indexed += len(records)
        if progress_cb and total_todo:
            progress_cb(min(100, int(indexed * 100 / total_todo)), f'已向量化 {indexed}/{total_todo} 条')

    total_vectors = conn.execute('SELECT COUNT(*) FROM message_embeddings').fetchone()[0]
    return {
        'model': used_model,
        'scanned': len(rows),
        'indexed': indexed,
        'skipped': len(rows) - total_todo,
        'total_vectors': total_vectors,
    }


def semantic_search_only(
    conn,
    query: str,
    *,
    group: str = '',
    chat_type: str = '',
    start: str = '',
    end: str = '',
    limit: int = 30,
    min_score: float = 0.14,
    auto_index: bool = True,
    allow_remote: bool = False,
    opener=None,
) -> tuple[list[tuple[int, float]], str]:
    """Return top (message_id, cosine_similarity) pairs from message_embeddings."""
    q_text = str(query or '').strip()
    if not q_text:
        return [], LOCAL_MODEL_ID

    if auto_index:
        # Index missing recent messages on demand (bounded to keep interactive latency low)
        missing_count = conn.execute(
            "SELECT COUNT(*) FROM messages WHERE (content_status='provided_text' OR media_text IS NOT NULL) "
            'AND id NOT IN (SELECT message_id FROM message_embeddings)'
        ).fetchone()[0]
        if missing_count:
            build_semantic_index(conn, group=group, limit=min(missing_count, 5000), allow_remote=allow_remote, opener=opener)

    cfg = embedding_config()
    use_api = cfg['api_configured'] and (cfg['is_local'] or allow_remote)
    if use_api:
        q_vecs, used_model = _api_embed_batch([q_text], allow_remote=allow_remote, opener=opener)
        q_vec = q_vecs[0]
    else:
        q_vec = _local_embed_one(q_text)
        used_model = LOCAL_MODEL_ID

    cond, values = _build_query_clauses(group, '', '', '', start, end, chat_type, '')
    m_cond = ['m.' + c if not c.startswith('(') else c.replace('chat_key=?', 'm.chat_key=?').replace('group_name=?', 'm.group_name=?') for c in cond]
    m_cond.append('e.model=?')
    m_cond.append('e.dim=?')
    values_vec = list(values) + [used_model, len(q_vec)]
    where = 'WHERE ' + ' AND '.join(m_cond)
    rows = conn.execute(
        f'SELECT e.message_id, e.vector FROM message_embeddings e JOIN messages m ON m.id = e.message_id {where}',
        values_vec,
    ).fetchall()
    if not rows:
        return [], used_model

    if _np is not None and len(rows) >= 8:
        dim = len(q_vec)
        ids = [int(r['message_id']) for r in rows]
        buf = b''.join(r['vector'] for r in rows)
        mat = _np.frombuffer(buf, dtype=_np.float32).reshape(len(rows), dim)
        qv = _np.asarray(q_vec, dtype=_np.float32)
        scores = mat @ qv
        k = min(limit, len(ids))
        if k < len(ids):
            top_idx = _np.argpartition(scores, -k)[-k:]
            top_idx = top_idx[_np.argsort(scores[top_idx])[::-1]]
        else:
            top_idx = _np.argsort(scores)[::-1]
        out = [(ids[int(i)], float(scores[int(i)])) for i in top_idx if float(scores[int(i)]) >= min_score]
        return out, used_model

    scored: list[tuple[int, float]] = []
    for r in rows:
        vec = _unpack_vector(r['vector'])
        dot = sum(a * b for a, b in zip(q_vec, vec))
        if dot >= min_score:
            scored.append((int(r['message_id']), float(dot)))
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:limit], used_model


def hybrid_search(
    conn,
    query: str,
    *,
    group: str = '',
    chat_type: str = '',
    start: str = '',
    end: str = '',
    limit: int = 25,
    auto_index: bool = True,
    allow_remote: bool = False,
    opener=None,
) -> dict:
    """Reciprocal Rank Fusion (RRF) combining FTS5 lexical hits with semantic vector similarity."""
    query = str(query or '').strip()
    if not query:
        raise ValueError('检索内容不能为空')
    limit = min(max(int(limit), 1), 200)
    cand_k = min(max(limit * 3, 40), 150)

    # Leg 1: Lexical FTS5 / LIKE search
    fts_res = search(conn, group, query, limit=cand_k, start=start, end=end, chat_type=chat_type, newest_first=False)
    fts_rows = fts_res.get('messages') or []
    fts_rank_map = {int(r['id']): idx + 1 for idx, r in enumerate(fts_rows)}

    # Leg 2: Semantic vector search
    sem_hits, used_model = semantic_search_only(
        conn, query, group=group, chat_type=chat_type, start=start, end=end,
        limit=cand_k, auto_index=auto_index, allow_remote=allow_remote, opener=opener,
    )
    sem_rank_map = {mid: (idx + 1, score) for idx, (mid, score) in enumerate(sem_hits)}

    all_ids = set(fts_rank_map.keys()) | set(sem_rank_map.keys())
    if not all_ids:
        return {
            'query': query,
            'mode': 'hybrid_rrf',
            'embedding_model': used_model,
            'fts_hits': 0,
            'semantic_hits': 0,
            'total': 0,
            'messages': [],
        }

    # Reciprocal Rank Fusion
    rrf_k = 60.0
    scored: list[tuple[int, float, int | None, float]] = []
    for mid in all_ids:
        r_fts = fts_rank_map.get(mid)
        r_sem_info = sem_rank_map.get(mid)
        score = 0.0
        sem_sim = 0.0
        if r_fts is not None:
            score += 1.0 / (rrf_k + r_fts)
        if r_sem_info is not None:
            r_sem, sem_sim = r_sem_info
            score += 1.0 / (rrf_k + r_sem) + 0.012 * sem_sim
        scored.append((mid, score, r_fts, sem_sim))
    scored.sort(key=lambda x: (-x[1], -x[3], -x[0]))
    top = scored[:limit]

    # Fetch full message rows
    fts_by_id = {int(r['id']): dict(r) for r in fts_rows}
    missing_ids = [mid for mid, _, _, _ in top if mid not in fts_by_id]
    if missing_ids:
        ph = ','.join('?' for _ in missing_ids)
        for r in conn.execute(
            'SELECT id,group_name,chat_key,chat_id,chat_type,sender,sender_identity,'
            'ts,content,source_content,kind,source,original_timestamp,timestamp_basis,'
            f'content_status,media_meta,media_text FROM messages WHERE id IN ({ph})',
            missing_ids,
        ):
            fts_by_id[int(r['id'])] = dict(r)

    messages = []
    for mid, rrf_score, r_fts, sem_sim in top:
        row = fts_by_id.get(mid)
        if not row:
            continue
        sources = []
        if r_fts is not None:
            sources.append('fts5')
        if sem_sim > 0:
            sources.append('semantic')
        row['rrf_score'] = round(rrf_score, 5)
        row['semantic_score'] = round(sem_sim, 4)
        row['fts_rank'] = r_fts
        row['match_sources'] = sources
        messages.append(row)

    return {
        'query': query,
        'mode': 'hybrid_rrf',
        'embedding_model': used_model,
        'fts_hits': len(fts_rank_map),
        'semantic_hits': len(sem_rank_map),
        'total': len(all_ids),
        'messages': messages,
    }
