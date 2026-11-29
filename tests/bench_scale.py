"""100k-row synthetic scale & query latency benchmark for W-BOT Hub."""
from __future__ import annotations

import os
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST_TMP = ROOT / 'runtime' / 'bench'
TEST_TMP.mkdir(parents=True, exist_ok=True)


def run_benchmark(total_rows: int = 100000) -> dict:
    with tempfile.TemporaryDirectory(dir=TEST_TMP) as tmp:
        os.environ['WBOT_DATA_DIR'] = tmp
        sys.path.insert(0, str(ROOT))
        import core
        import visual_boards

        db = core.connect(Path(tmp) / 'bench_100k.sqlite3')
        try:
            base = datetime(2026, 1, 1, 8, 0, 0)
            t0 = time.perf_counter()
            rows = []
            for i in range(total_rows):
                ts = (base + timedelta(seconds=i * 15)).strftime('%Y-%m-%d %H:%M:%S')
                content = (
                    f'讨论 Codex 与 DeepSeek 缓存优化 #{i} https://github.com/example/r{i % 20}'
                    if i % 10 == 0 else
                    f'日常交流消息编号 {i} 测试性能基准'
                )
                rows.append((
                    f'bench-{i}', '十万压测群', 'room100k@chatroom', 'room100k@chatroom',
                    'group', f'成员_{i % 80}', ts, content, '文本',
                    '2026-11-28', 'bench', None, 'epoch_utc_converted',
                    f'id-{i}', 'provided_text', core.tokenize_cjk_bigrams(content) if i % 10 == 0 else '测试 性能 基准',
                ))
            with db:
                db.executemany(
                    'INSERT INTO messages(digest,group_name,chat_key,chat_id,chat_type,sender,ts,content,kind,imported_at,source,original_timestamp,timestamp_basis,source_identity,content_status,fts_tokens) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    rows,
                )
            insert_ms = round((time.perf_counter() - t0) * 1000, 1)

            t1 = time.perf_counter()
            s = core.stats(db, '十万压测群')
            stats_ms = round((time.perf_counter() - t1) * 1000, 1)

            t2 = time.perf_counter()
            b = visual_boards.build_boards(db, '十万压测群', top_n=15)
            boards_ms = round((time.perf_counter() - t2) * 1000, 1)

            t3 = time.perf_counter()
            q = core.search(db, '十万压测群', '缓存优化', limit=20)
            fts_ms = round((time.perf_counter() - t3) * 1000, 1)

            return {
                'rows': s['total'],
                'insert_100k_ms': insert_ms,
                'stats_ms': stats_ms,
                'boards_ms': boards_ms,
                'fts5_search_ms': fts_ms,
                'fts5_hits': q['total'],
                'boards_domains': len(b['domain_board']),
            }
        finally:
            db.close()


if __name__ == '__main__':
    import json
    print(json.dumps(run_benchmark(), ensure_ascii=False))
