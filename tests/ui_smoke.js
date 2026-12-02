// Exercise the actual frontend against a minimal DOM and mocked local API.
// This is a logic check, not a replacement for a real browser/UI test.
const fs = require('fs');
const vm = require('vm');
const path = require('path');

const root = path.resolve(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
const code = fs.readFileSync(path.join(root, 'app.js'), 'utf8');
const ids = [...html.matchAll(/id="([^"]+)"/g)].map(m => m[1]);
if (new Set(ids).size !== ids.length) throw Error('Duplicate HTML IDs');

class Element {
  constructor(id) {
    this.id = id; this.value = ''; this.innerHTML = ''; this.textContent = '';
    this.hidden = false; this.disabled = false; this.checked = false; this.listeners = {};
    this.dataset = {};
    this.classList = { toggle() {} };
  }
  addEventListener(name, fn) { this.listeners[name] = fn; }
  async fire(name, event = {}) {
    if (!this.listeners[name]) throw Error(`No ${name} listener for ${this.id}`);
    return this.listeners[name]({ target: this, ...event });
  }
}

const elements = Object.fromEntries(ids.map(id => [id, new Element(id)]));
elements.wechatGroup.value = '合成测试群';
elements.wechatDelay.value = '10';
elements.reportGroup.value = '合成测试群';
elements.reportPeriod.value = 'day';
elements.captureReview.hidden = true;
elements.contextModal.hidden = true;
elements.aiPanel.hidden = true;

const document = {
  getElementById(id) { if (!elements[id]) throw Error(`Missing ID: ${id}`); return elements[id]; },
  querySelectorAll() { return []; },
  createElement() { return new Element('new'); },
};

let saved = null;
const sample = '<script>不要执行</script>';
const response = obj => ({ ok: true, json: async () => obj });

async function fetch(url, options = {}) {
  const endpoint = String(url).split('?')[0];
  if (endpoint === '/api/session') return response({ token: 'session-token', group: '合成测试群', chats: ['合成测试群'], timezone: 'Asia/Shanghai', llm: { configured: false } });
  if (endpoint === '/api/groups') return response([]);
  if (endpoint === '/api/stats') return response({ total: 0, members: 0, from: null, to: null, daily: [], topics: [], ranking: [], truncated: false });
  if (endpoint === '/api/report') return response({ group: '合成测试群', chat_type: 'group', start: '2026-11-20', end_exclusive: '2026-11-21', timezone: 'Asia/Shanghai', period: 'day', summary: '测试汇总', coverage: { available_messages: 0 }, totals: { messages: 0, sender_names: 0, active_days: 0 }, daily: [], topics: [], ranking: [], ranking_limited: false, caveats: ['完整性未知'] });
  if (endpoint === '/api/auto/status') return response({ enabled: true, running: false, schedule: '00:10', timezone: 'Asia/Shanghai', last_success: null, last_error: null });
  if (endpoint === '/api/auto/config') {
    if (options.headers['X-WBOT-Token'] !== 'session-token') throw Error('Missing session token');
    return response({ enabled: JSON.parse(options.body).enabled });
  }
  if (endpoint === '/api/wechat/chats') {
    if (options.headers['X-WBOT-Token'] !== 'session-token') throw Error('Missing session token');
    return response({ chats: [{ chat_id: 'wxid_self', display_name: '合成个人备忘', chat_type: 'self', message_count: 12 }], self_info: { username: 'wxid_self', nick_name: '合成个人备忘' } });
  }
  if (endpoint === '/api/action-items') return response({ status_counts: { open: 1 }, items: [{ id: 9, message_id: 9, group_name: '合成个人备忘', chat_type: 'self', sender: '我', ts: '2026-11-20 10:00:00', categories: ['bug'], status: 'open', content: 'bug: 演示备忘' }] });
  if (endpoint === '/api/action-items/create') return response({ id: 10, status: 'open' });
  if (endpoint === '/api/action-items/update') return response({ id: 9, status: 'done' });
  if (endpoint === '/api/briefings') return response({ briefings: [{ id: 1, start_date: '2026-11-20', model: 'deterministic', summary: '每日简报摘要' }] });
  if (endpoint === '/api/briefings/generate') return response({ id: 2, start: '2026-11-20', end_exclusive: '2026-11-21', model: 'deterministic', summary: '最新跨源简报' });
  if (endpoint === '/api/ask') return response({ mode: 'retrieval_only', cited_ids: [1], answer: '命中 [#1]', evidence: [{ id: 1, ts: '2026-11-20 10:00:00', sender: '甲', group_name: '合成测试群', content: '证据内容' }] });
  if (endpoint === '/api/boards') return response({ group: '合成测试群', timezone: 'Asia/Shanghai', summary: { total_messages: 5, text_ratio_pct: 80, unique_members: 2, active_days: 2, peak_day: { day: '2026-11-20', count: 3 }, peak_hour: { hour: '20', count: 2 } }, hourly_heatmap: [{ hour: '20', count: 2 }], weekday_board: [{ weekday: '周五', count: 3 }], member_board: [{ name: '甲', count: 3, share_pct: 60 }], term_board: [{ term: 'Codex', count: 2 }], domain_board: [{ domain: 'github.com', count: 1 }], peak_days: [{ day: '2026-11-20', count: 3 }] });
  if (endpoint === '/api/boards/export') {
    if (options.headers['X-WBOT-Token'] !== 'session-token') throw Error('Missing session token');
    return response({ path: 'E:\\demo\\board.html', group: '合成测试群', total_messages: 5 });
  }
  if (endpoint === '/api/alerts') return response({ unread_count: 1, alerts: [{ id: 1, rule_name: 'Bug 与报错告警', severity: 'high', group_name: '合成测试群', sender: '甲', ts: '2026-11-20 10:00:00', snippet: 'bug 演示', message_id: 1, is_read: 0 }] });
  if (endpoint === '/api/monitor/status') return response({ enabled: false, running: false, desktop_notify: false, last_poll: null });
  if (endpoint === '/api/sources') return response({ sources: [{ id: 'web_1', kind: 'web', name: 'Demo RSS', target: 'https://example.com/rss.xml', interval_sec: 180, enabled: true }] });
  if (endpoint === '/api/alert-rules') return response({ rules: [{ id: 'rule_1', name: 'Bug 与报错告警', severity: 'high', keywords: ['bug'], regex: '' }] });
  if (endpoint === '/api/monitor/config') return response({ enabled: true, running: false, desktop_notify: false });
  if (endpoint === '/api/sources/add') return response({ id: 'web_2', kind: 'web' });
  if (endpoint === '/api/sources/poll') return response({ added: 1, alerts: 1, errors: [] });
  if (endpoint === '/api/alerts/read') return response({ updated: 1, unread_count: 0 });
  if (endpoint === '/api/monitor/test-webhook') return response({ ok: true, message: '测试通知已发送' });
  if (endpoint === '/api/conflicts') return response({ open_count: 1, conflicts: [{ id: 7, group_name: '合成测试群', detected_at: '2026-11-29', reason: 'content_mismatch', old_ts: '2026-11-29 10:00:00', new_ts: '2026-11-29 10:00:00', old_kind: 'text', new_kind: 'text', old_content: '旧文本', new_content: '新文本' }] });
  if (endpoint === '/api/conflicts/resolve') return response({ id: 7, resolution: 'keep_old' });
  if (endpoint === '/api/adapters/import') return response({ added: 2, duplicates: 0, invalid: 0, errors: [] });
  if (endpoint === '/api/search/hybrid') return response({ embedding_model: 'local-semantic-hash-256', fts_hits: 1, semantic_hits: 1, messages: [{ id: 5, ts: '2026-11-29 10:00:00', sender: '甲', chat_type: 'group', group_name: '合成测试群', content: '语义命中内容', match_sources: ['fts5', 'semantic'], semantic_score: 0.72 }] });
  if (endpoint === '/api/jobs') return response({ jobs: [{ id: 'job_demo', title: '构建混合语义向量索引', status: 'done', progress: 100, message: '已完成', updated_at: '2026-11-29' }] });
  if (endpoint === '/api/jobs/submit') return response({ id: 'job_new', title: '构建混合语义向量索引', status: 'queued' });
  if (endpoint === '/api/connectors') return response({ connectors: [{ id: 'files_standard', name: '标准文件导入', tier: 'official_core', enabled: true, description: '合规离线导入' }] });
  if (endpoint === '/api/ops/logs') return response({ logs: [{ ts: '2026-11-29', level: 'info', component: 'http', event: 'server_started' }] });
  if (endpoint === '/api/briefings/push') return response({ ok: true, briefing_id: 2, message: '简报已推送至 Webhook' });
  if (endpoint === '/api/action-items/github-template') return response({ item_id: 9, title: '[Bug] 演示', labels: ['wbot-hub', 'bug'], body: '内容证据' });
  if (endpoint === '/api/settings') return response({ wechat_dir: 'D:\\WeChatData\\xwechat_files', allow_any_chat: true, timezone: 'Asia/Shanghai', wechat_running: true });
  if (endpoint === '/api/settings/detect-wechat') return response({ detected: [{ path: 'D:\\WeChatData\\xwechat_files', accounts: 1, shards: 1 }], wechat_running: true });
  if (endpoint === '/api/wechat/quick-watch') return response({ ok: true, chat: '合成测试群', message: '已开启持续监听', sync_job: null });
  if (endpoint === '/api/ai/config') return response({ provider: 'codex_cli', configured: true, model: 'codex-default', allow_remote: true, agents: [{ id: 'analyst', name: '情报精炼分析师', builtin: true }, { id: 'portrait_profiler', name: '成员贡献与肖像分析师', builtin: true }], detected: { clis: [{ provider: 'codex_cli', name: '原生 Codex CLI Agent', available: true }], local_ports: [] } });
  if (endpoint === '/api/ai/period-summary') return response({ group: '合成测试群', period: 'week', start: '2026-11-16', agent: '情报精炼分析师', model: 'codex-default', input_messages: 5, total_in_range: 5, summary: '周总结 [#1]', cited_ids: [1], unverified_citations: [] });
  if (endpoint === '/api/ai/member-portrait') return response({ group: '合成测试群', member: '甲', agent: '成员贡献与肖像分析师', model: 'codex-default', input_messages: 3, portrait: '成员甲深度肖像 [#1]', cited_ids: [1], unverified_citations: [] });
  if (endpoint === '/api/ai/prompt-bundle') return response({ label: '合成测试群', message_count: 3, prompt_text: 'PROMPT_BUNDLE_OK' });
  if (endpoint === '/api/reports/export-file') return response({ path: 'E:\\demo\\report.md', filename: 'report.md', format: 'md', content: '# 报告', dir: 'E:\\demo' });
  if (endpoint === '/api/history/start') {
    if (options.headers['X-WBOT-Token'] !== 'session-token') throw Error('Missing session token');
    return response({ id: 'synthetic-history', status: 'running' });
  }
  if (endpoint === '/api/history/status') return response({ status: 'ready', result: { group: '合成测试群', chat_type: 'group', added: 1, duplicates: 2, conflicts: 0, coverage: { available_messages: 3, available_from: '2026-01-01', available_to: '2026-01-02' } } });
  if (endpoint === '/api/wechat/summary') return response(saved ? { captures: 1, lines: saved.length, topics: [], keywords: [] } : { captures: 0, lines: 0, topics: [], keywords: [] });
  if (endpoint === '/api/wechat/search') return response(saved ? { lines: [{ capture_id: 1, captured_at: '2026-11-20', line_number: 1, content: sample }], total: 1 } : { lines: [], total: 0 });
  if (endpoint === '/api/wechat/start') {
    if (options.headers['X-WBOT-Token'] !== 'session-token') throw Error('Missing session token');
    return response({ id: 'synthetic-job', status: 'waiting', delay: 10 });
  }
  if (endpoint === '/api/wechat/status') return response({ status: 'ready', group: '合成测试群', result: { lines: [{ text: sample, score: 0.6 }] } });
  if (endpoint === '/api/wechat/save') {
    if (options.headers['X-WBOT-Token'] !== 'session-token') throw Error('Missing session token');
    saved = JSON.parse(options.body).lines;
    return response({ capture_id: 1, lines: saved.length });
  }
  throw Error(`Unexpected endpoint ${endpoint}`);
}

const timer = (fn, ms) => { if (ms === 1000 || ms === 1500) queueMicrotask(fn); return 1; };
const sandbox = {
  document, fetch, URLSearchParams, URL, Blob, Date, console, setTimeout: timer,
  window: { setTimeout: timer, scrollTo() {}, print() {} },
};
vm.runInNewContext(code, sandbox, { filename: 'app.js' });
const tick = () => new Promise(resolve => setImmediate(resolve));

(async () => {
  for (let i = 0; i < 6; i++) await tick();
  if (elements.tzBadge.textContent !== 'TZ: Asia/Shanghai') throw Error('Timezone badge mismatch');
  await elements.discoverChats.fire('click');
  if (!elements.discoveredList.innerHTML.includes('合成个人备忘')) throw Error('Discovered self chat did not render');
  await elements.notesRefresh.fire('click');
  if (!elements.notesList.innerHTML.includes('演示备忘')) throw Error('Bug memo notes did not render');
  elements.askInput.value = '演示问题';
  await elements.askBtn.fire('click');
  if (!elements.askOutput.innerHTML.includes('data-ctx-id="1"') || !elements.askOutput.innerHTML.includes('[#1]')) throw Error('Ask Hub clickable citation did not render');
  await elements.briefingBtn.fire('click');
  if (!elements.briefingOutput.innerHTML.includes('最新跨源简报')) throw Error('Briefing output did not render');
  await elements.conflictsRefreshBtn.fire('click');
  if (!elements.conflictsList.innerHTML.includes('旧文本')) throw Error('Conflicts audit panel did not render');
  elements.adapterFormat.value = 'markdown';
  elements.adapterPaste.value = '- 适配器冒烟测试';
  await elements.adapterImportBtn.fire('click');
  if (!elements.adapterResult.innerHTML.includes('导入 2 条')) throw Error('Adapter import UI did not render');
  await elements.monitorTestWebhookBtn.fire('click');
  await elements.monitorPushBriefNow.fire('click');
  elements.searchSemantic.checked = true;
  elements.searchTerm.value = '语义测试';
  await elements.searchButton.fire('click');
  if (!elements.searchResults.innerHTML.includes('语义命中内容')) throw Error('Hybrid semantic search UI did not render');
  await elements.opsRefreshBtn.fire('click');
  if (!elements.opsConnectorsList.innerHTML.includes('官方合规内核')) throw Error('Ops connectors panel did not render');
  await elements.opsBuildSemanticBtn.fire('click');
  if (!elements.opsActionOutput.innerHTML.includes('job_new')) throw Error('Ops job submission did not render');
  await elements.wxDetectBtn.fire('click');
  if (!elements.wxDetectedPills.innerHTML.includes('xwechat_files')) throw Error('WeChat auto-detect pill did not render');
  await elements.quickWatchBtn.fire('click');
  if (!elements.historyStatus.textContent.includes('已开启持续监听')) throw Error('Quick watch feedback did not render');
  await elements.aiPeriodBtn.fire('click');
  if (!elements.aiResult.innerHTML.includes('周总结')) throw Error('AI period summary did not render');
  elements.memberSelect.value = '甲';
  await elements.memberPortraitBtn.fire('click');
  if (!elements.memberPortraitOutput.innerHTML.includes('成员甲深度肖像')) throw Error('AI member portrait did not render');
  await elements.exportPeriodMd.fire('click');
  await elements.memberCopyPromptBtn.fire('click');
  if (!elements.contextBody.innerHTML.includes('PROMPT_BUNDLE_OK')) throw Error('Prompt bundle modal did not render');
  await elements.boardsRefresh.fire('click');
  if (!elements.boardsContainer.innerHTML.includes('github.com')) throw Error('Visual boards did not render');
  await elements.boardsExportBtn.fire('click');
  if (!elements.boardsExportStatus.innerHTML.includes('board.html')) throw Error('Visual boards export did not render');
  await elements.monitorToggleBtn.fire('click');
  if (!elements.sourcesList.innerHTML.includes('Demo RSS')) throw Error('Monitor sources did not render');
  if (!elements.alertsList.innerHTML.includes('bug 演示')) throw Error('Monitor alerts did not render');
  await elements.reportGenerate.fire('click');
  if (!elements.periodReport.innerHTML.includes('测试汇总')) throw Error('Period report did not render');
  await elements.autoToggle.fire('click');
  if (!elements.autoStatus.textContent.includes('已暂停')) throw Error('Automatic update did not pause');
  await elements.historySync.fire('click');
  for (let i = 0; i < 5; i++) await tick();
  if (!elements.historyStatus.textContent.includes('新增 1 条')) throw Error('History sync result did not render');
  await elements.captureStart.fire('click');
  for (let i = 0; i < 5; i++) await tick();
  if (elements.captureReview.hidden) throw Error('OCR preview did not appear');
  if (elements.captureText.value !== sample) throw Error('OCR preview text mismatch');
  if (!elements.captureConfidence.textContent.includes('1 行')) throw Error('Confidence warning missing');
  await elements.captureSave.fire('click');
  if (!saved || saved.length !== 1 || saved[0] !== sample) throw Error('Reviewed line was not saved');
  if (!elements.captureReview.hidden) throw Error('Preview should be hidden after saving');
  if (elements.wechatRecent.innerHTML.includes('<script>')) throw Error('Saved text was inserted as executable HTML');
  if (!elements.wechatRecent.innerHTML.includes('&lt;script&gt;')) throw Error('Saved text was not escaped');
  console.log('PASS frontend session, chat discovery, bug notes, period report, capture preview, and HTML escaping');
})().catch(err => { console.error(err); process.exitCode = 1; });
