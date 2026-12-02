'use strict';
let state = {
  group: '',
  chatType: '',
  view: 'report',
  stats: null,
  groups: [],
  captureId: null,
  wechatOffset: 0,
  searchOffset: 0,
  searchLimit: 50,
  autoEnabled: true,
  session: null,
};
let csrfToken = '';
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = x => (x ?? 0).toLocaleString('zh-CN');
const qs = o => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== '')).toString();
const typeLabel = t => ({ group: '群聊', private: '私聊', self: '本人备忘', service: '助手/服务', imported: '导入', web_feed: '网页/RSS' }[t] || t || '群聊');

async function api(endpoint, query) {
  const r = await fetch(endpoint + (query ? '?' + qs(query) : ''), { cache: 'no-store' });
  const j = await r.json();
  if (!r.ok) throw Error(j.error || '请求失败');
  return j;
}

async function post(endpoint, data) {
  const r = await fetch(endpoint, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-WBOT-Token': csrfToken },
    body: JSON.stringify(data),
  });
  const j = await r.json();
  if (!r.ok) throw Error(j.error || '提交失败');
  return j;
}

function toast(message, error = false) {
  const el = $('notification');
  el.innerHTML = `<div class="notice${error ? ' error' : ''}">${esc(message)}</div>`;
  window.setTimeout(() => { el.textContent = ''; }, 7000);
}

function empty(message) {
  return `<div class="empty">${esc(message)}</div>`;
}

function view(v) {
  state.view = v;
  document.querySelectorAll('.view').forEach(e => e.classList.toggle('active', e.id === `view-${v}`));
  document.querySelectorAll('[data-view]').forEach(e => e.classList.toggle('active', e.dataset.view === v));
  const names = {
    report: '同步与周期报告',
    monitor: '实时监控与告警',
    ask: 'Ask Hub 问答与简报',
    boards: '榜单与可视化',
    notes: 'Bug 与待办看板',
    wechat: '微信画面识别',
    overview: '分析总览',
    ranking: '成员活跃榜',
    daily: '每日讨论简报',
    member: '成员画像',
    search: '原文检索',
    import: '数据导入',
    ops: '任务与系统运维',
  };
  $('breadcrumb').textContent = `工作空间 / ${names[v] || v}`;
  if (v === 'monitor') loadMonitorView();
  if (v === 'ask') loadAskView();
  if (v === 'boards') loadBoards();
  if (v === 'notes') loadNotes();
  if (v === 'daily') loadDaily();
  if (v === 'member') loadMember();
  if (v === 'search') loadSearch(true);
  if (v === 'wechat') loadWechatSummary();
  if (v === 'ops') loadOpsView();
  window.scrollTo(0, 0);
}

function bars(data) {
  if (!data.length) return empty('导入消息后，日期趋势将在此显示');
  const max = Math.max(...data.map(x => x.count), 1);
  return data.slice(-14).map(x => `<div class="barcol"><span class="barval">${num(x.count)}</span><div class="bar" style="height:${Math.max(4, x.count / max * 143)}px"></div><span class="barlabel">${esc(x.day.slice(5))}</span></div>`).join('');
}

function topicsHTML(data) {
  if (!data.length) return empty('暂无关键词命中');
  const max = Math.max(...data.map(x => x.count), 1);
  return data.map(t => `<div class="topicrow"><div>${esc(t.topic)}</div><span>${num(t.count)}</span><div class="track"><i style="width:${t.count / max * 100}%"></i></div></div>`).join('');
}

function renderStats(s) {
  state.stats = s;
  $('m-total').textContent = num(s.total);
  $('m-members').textContent = num(s.members);
  $('m-days').textContent = num(s.daily.length);
  $('m-topics').textContent = num(s.topics.length);
  $('range').textContent = s.from ? `${s.from.slice(0, 10)} ~ ${s.to.slice(0, 10)}` : '尚未导入数据';
  $('dailyChart').innerHTML = bars(s.daily);
  $('topicChart').innerHTML = topicsHTML(s.topics);
  const max = s.ranking[0]?.count || 1;
  $('quickRanking').innerHTML = s.ranking.length
    ? s.ranking.slice(0, 5).map((m, i) => `<div class="rankmini"><span class="miniindex">${String(i + 1).padStart(2, '0')}</span><span class="mininame">${esc(m.name)}</span><div class="minibar"><b style="width:${100 * m.count / max}%"></b></div><span class="minicount">${num(m.count)}</span></div>`).join('')
    : empty('尚未导入记录');
  $('rankRows').innerHTML = s.ranking.map((m, i) => `<tr><td>${i + 1}</td><td>${esc(m.name)}</td><td>${num(m.count)}</td><td>${m.share}%</td><td>${num(m.days)}</td><td><button class="plainlink" data-member="${esc(m.name)}">画像 ↗</button></td></tr>`).join('')
    || `<tr><td colspan="6">${empty('尚未导入记录')}</td></tr>`;
  const sel = $('memberSelect');
  const old = sel.value;
  sel.innerHTML = s.ranking.map(m => `<option value="${esc(m.name)}">${esc(m.name)}</option>`).join('');
  if (s.ranking.some(m => m.name === old)) sel.value = old;
  if (s.to && !$('daySelect').value) $('daySelect').value = s.to.slice(0, 10);
}

async function refresh() {
  try {
    state.groups = await api('/api/groups', { chat_type: state.chatType });
    const group = $('group');
    const old = state.group;
    group.innerHTML = '<option value="">全部会话</option>' + state.groups.map(g => `<option value="${esc(g.name)}">[${esc(typeLabel(g.chat_type))}] ${esc(g.name)} · ${g.count} 条</option>`).join('');
    if (state.groups.some(g => g.name === old)) {
      group.value = old;
    } else {
      state.group = state.groups.length === 1 ? state.groups[0].name : '';
      group.value = state.group;
    }
    const s = await api('/api/stats', { group: state.group, chat_type: state.chatType });
    renderStats(s);
    if ($('onboardingBanner')) {
      $('onboardingBanner').hidden = state.onboardingDismissed || (s.total > 0);
    }
    if (state.view === 'daily') loadDaily();
    if (state.view === 'member') loadMember();
    if (state.view === 'notes') loadNotes();
    if (state.view === 'boards') loadBoards();
  } catch (e) {
    toast(e.message, true);
  }
}

function evidence(m) {
  return `<div class="quote"><small>#${esc(m.id)} · ${esc(m.ts)} · ${esc(m.sender || '')}</small><p>${esc(m.content)}</p></div>`;
}

async function loadDaily() {
  try {
    const day = $('daySelect').value;
    if (!day) { $('dailyContent').innerHTML = empty('请先导入记录并选择日期'); return; }
    const d = await api('/api/daily', { group: state.group, day });
    $('dailyContent').innerHTML = `<div class="cardrow"><div class="smcard"><label>当日消息量</label><strong>${num(d.total)}</strong></div><div class="smcard"><label>参与人数</label><strong>${num(d.members)}</strong></div><div class="smcard"><label>命中话题类别</label><strong>${d.topics.length}</strong></div></div><article class="panel"><div class="panelhead"><h3>${esc(day)} / 讨论简报</h3><span>${esc(state.group || '全部会话')} · ${esc(d.timezone || '')}</span></div><p class="reportintro">本日报基于导入消息生成，话题按照固定关键词规则命中，所有引用均带原始消息编号。统计描述不代表事实验证或人物判断。</p>${d.topics.length ? d.topics.map(t => `<div class="reporttopic"><b>${esc(t.topic)}　<span class="chip">${t.count} 条命中</span></b>${t.examples.map(evidence).join('')}</div>`).join('') : '<p class="muted">当日无关键词命中。可在原文检索中查看完整消息。</p>'}</article><article class="panel"><div class="panelhead"><h3>当日成员发言 TOP 10</h3><span>消息条数</span></div>${d.top_members.map((m, i) => `<div class="rankmini"><span>${i + 1}</span><b>${esc(m.name)}</b><span></span><strong class="minicount">${m.count}</strong></div>`).join('') || empty('该日无消息')}</article>`;
  } catch (e) {
    $('dailyContent').innerHTML = empty(e.message);
  }
}

async function loadMember() {
  try {
    const member = $('memberSelect').value;
    if (!member) { $('memberContent').innerHTML = empty('请先导入消息'); return; }
    const d = await api('/api/member', { group: state.group, member });
    $('memberContent').innerHTML = `<div class="cardrow"><div class="smcard"><label>发言量</label><strong>${num(d.count)}</strong></div><div class="smcard"><label>占会话消息</label><strong>${d.share}%</strong></div><div class="smcard"><label>活跃天数</label><strong>${d.active_days}</strong></div></div><div class="twocol"><article class="panel"><div class="panelhead"><h3>${esc(member)} / 发言趋势</h3><span>按日</span></div><div class="bars">${bars(d.daily)}</div></article><article class="panel"><div class="panelhead"><h3>关注话题 · 关键词匹配</h3><span>非性格测评</span></div><div class="topics">${topicsHTML(d.topics)}</div></article></div><article class="panel"><div class="panelhead"><h3>最近原文片段</h3><span>可审计的消息编号</span></div>${d.recent.map(m => evidence({ ...m, sender: member })).join('') || empty('暂无发言')}</article>`;
  } catch (e) {
    $('memberContent').innerHTML = empty(e.message);
  }
}

async function loadSearch(reset = true) {
  try {
    if (reset) state.searchOffset = 0;
    const kw = $('searchTerm').value.trim();
    if ($('searchSemantic')?.checked && kw) {
      const j = await api('/api/search/hybrid', {
        group: state.group,
        chat_type: state.chatType,
        keyword: kw,
        start: $('searchStart').value,
        end: $('searchEnd').value,
        limit: 40,
      });
      $('searchCount').textContent = `混合语义检索引擎 (${j.embedding_model || 'local'}) · FTS5 命中 ${num(j.fts_hits || 0)} 条，语义向量命中 ${num(j.semantic_hits || 0)} 条，融合展示 ${num((j.messages || []).length)} 条`;
      $('searchResults').innerHTML = (j.messages || []).map(m => {
        const badges = (m.match_sources || []).map(s => `<span class="chip">${esc(s)}</span>`).join(' ');
        const sim = m.semantic_score ? ` · 语义 ${m.semantic_score}` : '';
        return `<div class="resultrow"><div class="resultmeta"><span>#${m.id} · ${esc(m.ts)} · <b>${esc(m.sender)}</b> · [${esc(typeLabel(m.chat_type))}] ${esc(m.group_name)} ${badges}${esc(sim)}</span><button class="plainlink" data-ctx-id="${m.id}">上下文 ↗</button></div><div class="resultbody">${esc(m.content)}</div></div>`;
      }).join('') || empty('混合语义检索未找到相关记录');
      $('searchPrev').hidden = true;
      $('searchNext').hidden = true;
      return;
    }
    const j = await api('/api/search', {
      group: state.group,
      chat_type: state.chatType,
      keyword: kw,
      day: $('searchDay').value,
      start: $('searchStart').value,
      end: $('searchEnd').value,
      regex: $('searchRegex').checked ? '1' : '',
      newest: $('searchNewest').checked ? '1' : '',
      limit: state.searchLimit,
      offset: state.searchOffset,
    });
    const startIdx = j.total ? j.offset + 1 : 0;
    const endIdx = j.offset + j.messages.length;
    $('searchCount').textContent = j.total ? `共命中 ${num(j.total)} 条消息，当前展示第 ${num(startIdx)}–${num(endIdx)} 条` : '共命中 0 条消息';
    $('searchResults').innerHTML = j.messages.map(m => `<div class="resultrow"><div class="resultmeta"><span>#${m.id} · ${esc(m.ts)} · <b>${esc(m.sender)}</b> · [${esc(typeLabel(m.chat_type))}] ${esc(m.group_name)}</span><button class="plainlink" data-ctx-id="${m.id}">上下文 ↗</button></div><div class="resultbody">${esc(m.content)}</div></div>`).join('')
      || empty('未找到匹配消息');
    $('searchPrev').hidden = j.offset <= 0;
    $('searchNext').hidden = !j.has_more;
  } catch (e) {
    $('searchResults').innerHTML = empty(e.message);
  }
}

async function loadMonitorView() {
  try {
    const [m, srcRes, ruleRes, alertRes] = await Promise.all([
      api('/api/monitor/status'),
      api('/api/sources'),
      api('/api/alert-rules'),
      api('/api/alerts', { unread: $('alertsUnreadOnly').checked ? '1' : '', limit: 60 }),
    ]);
    state.monitorEnabled = !!m.enabled;
    $('monitorToggleBtn').textContent = m.enabled ? '暂停实时监控' : '开启实时监控';
    $('monitorStatusBadge').textContent = m.running ? '巡检中…' : (m.enabled ? '监控运行中' : '未开启');
    $('monitorDesktopNotify').checked = !!m.desktop_notify;
    if ($('monitorBriefPushEnabled')) $('monitorBriefPushEnabled').checked = !!m.briefing_push_enabled;
    if ($('monitorBriefPushTime') && m.briefing_push_time) $('monitorBriefPushTime').value = m.briefing_push_time;
    $('monitorStatusText').textContent = (m.enabled ? '实时监控已开启。' : '实时监控当前未开启。')
      + (m.last_poll ? ` 上次巡检：${m.last_poll}，新增告警 ${m.last_alerts_count || 0} 条。` : '')
      + (m.last_error ? ` 最近错误：${m.last_error}` : '');
    renderAlertBadge(alertRes.unread_count || 0);
    const sources = srcRes.sources || [];
    $('sourcesList').innerHTML = sources.length
      ? sources.map(s => `<div class="resultrow"><div class="resultmeta"><span><span class="chip">${esc(s.kind === 'web' ? '网页/RSS' : '微信')}</span> <b>${esc(s.name)}</b> · 每 ${num(s.interval_sec || 180)}s</span><div class="control-btns"><button class="plainlink" data-src-poll="${esc(s.id)}">立即抓取</button><button class="plainlink" data-src-toggle="${esc(s.id)}" data-src-enabled="${s.enabled ? '1' : '0'}">${s.enabled ? '停用' : '启用'}</button><button class="plainlink" data-src-del="${esc(s.id)}">移除</button></div></div><div class="muted">${esc(s.target)}${s.last_sync ? ' · 上次同步: ' + esc(s.last_sync) : ''}${s.last_error ? ' · 错误: ' + esc(s.last_error) : ''}</div></div>`).join('')
      : empty('暂未配置信息源，请在上方添加微信会话或网页/RSS 网址');
    const rules = ruleRes.rules || [];
    state.alertRules = rules;
    $('alertRulesList').innerHTML = rules.length
      ? rules.map(r => `<div class="resultrow"><div class="resultmeta"><span><span class="chip">${esc((r.severity || 'info').toUpperCase())}</span> <b>${esc(r.name)}</b></span><button class="plainlink" data-rule-del="${esc(r.id)}">删除</button></div><div class="muted">关键词：${esc((r.keywords || []).join('、') || '无')}${r.regex ? ' · 正则：' + esc(r.regex) : ''}</div></div>`).join('')
      : empty('暂无告警规则');
    const alerts = alertRes.alerts || [];
    $('alertsList').innerHTML = alerts.length
      ? alerts.map(a => `<div class="resultrow${a.is_read ? '' : ' ctx-target'}"><div class="resultmeta"><span><span class="chip">${esc((a.severity || 'info').toUpperCase())}</span> <b>${esc(a.rule_name)}</b> · ${esc(a.group_name)} · ${esc(a.sender)} · ${esc(a.ts)}</span><div class="control-btns">${a.message_id ? `<button class="plainlink" data-ctx-id="${a.message_id}">上下文 ↗</button>` : ''}${a.is_read ? '' : `<button class="plainlink" data-alert-read="${a.id}">标为已读</button>`}</div></div><div class="resultbody">${esc(a.snippet)}</div></div>`).join('')
      : empty('暂无命中重要信息告警');
  } catch (e) {
    toast(e.message, true);
  }
}

function renderAlertBadge(count) {
  const badge = $('alertBadge');
  if (!badge) return;
  badge.textContent = count > 99 ? '99+' : String(count);
  badge.hidden = !count;
}

async function pollAlertsBadge() {
  try {
    const res = await api('/api/alerts', { unread: '1', limit: 5 });
    const count = res.unread_count || 0;
    const prev = state.lastUnreadAlerts ?? count;
    renderAlertBadge(count);
    if (count > prev && res.alerts && res.alerts.length) {
      const top = res.alerts[0];
      toast(`新重要信息 [${top.rule_name}] ${top.group_name}: ${top.snippet.slice(0, 60)}`);
      if ($('monitorBrowserNotify')?.checked && typeof Notification !== 'undefined' && Notification.permission === 'granted') {
        new Notification(`W-BOT 告警: ${top.rule_name}`, { body: `${top.group_name} · ${top.sender}: ${top.snippet.slice(0, 120)}` });
      }
      if (state.view === 'monitor') loadMonitorView();
    }
    state.lastUnreadAlerts = count;
  } catch (_) {}
  setTimeout(pollAlertsBadge, 15000);
}

async function loadBoards() {
  try {
    const b = await api('/api/boards', { group: state.group, chat_type: state.chatType, top_n: 20 });
    const s = b.summary;
    if (!s.total_messages) {
      $('boardsContainer').innerHTML = empty('当前会话暂无已收录消息，请先同步或导入数据');
      return;
    }
    const maxH = Math.max(...b.hourly_heatmap.map(x => x.count), 1);
    const heatHtml = b.hourly_heatmap.map(h => {
      const alpha = (0.06 + 0.86 * (h.count / maxH)).toFixed(2);
      const fg = Number(alpha) > 0.52 ? '#fff' : '#171717';
      return `<div class="heat-cell" style="background:rgba(23,23,23,${alpha});color:${fg}"><b>${esc(h.hour)}</b><small>${num(h.count)}</small></div>`;
    }).join('');
    const renderBoardRows = (items, getLabel, getVal, getMeta) => items.length
      ? items.map((x, i) => `<div class="rankmini"><span class="miniindex">${String(i + 1).padStart(2, '0')}</span><span class="mininame">${esc(getLabel(x))}</span><div class="minibar"><b style="width:${100 * getVal(x) / Math.max(getVal(items[0]), 1)}%"></b></div><span class="minicount">${num(getVal(x))}${getMeta ? ' · ' + esc(getMeta(x)) : ''}</span></div>`).join('')
      : empty('暂无命中');
    $('boardsContainer').innerHTML = `
      <div class="cardrow">
        <div class="smcard"><label>总消息 / 纯文字占比</label><strong>${num(s.total_messages)} (${s.text_ratio_pct}%)</strong></div>
        <div class="smcard"><label>参与成员 / 活跃天</label><strong>${num(s.unique_members)} / ${num(s.active_days)}天</strong></div>
        <div class="smcard"><label>峰值日 / 峰值时段</label><strong>${s.peak_day ? esc(s.peak_day.day) : '—'} · ${s.peak_hour ? esc(s.peak_hour.hour) + ':00' : '—'}</strong></div>
      </div>
      <div class="twocol">
        <article class="panel"><div class="panelhead"><h3>24 小时热力榜</h3><span>${esc(b.timezone)}</span></div><div class="heat-grid">${heatHtml}</div></article>
        <article class="panel"><div class="panelhead"><h3>星期活跃分布</h3><span>周一至周日</span></div><div class="bars">${b.weekday_board.map(w => `<div class="barcol"><span class="barval">${num(w.count)}</span><div class="bar" style="height:${Math.max(4, w.count / Math.max(...b.weekday_board.map(x => x.count), 1) * 143)}px"></div><span class="barlabel">${esc(w.weekday)}</span></div>`).join('')}</div></article>
      </div>
      <div class="twocol">
        <article class="panel"><div class="panelhead"><h3>成员发言活跃榜</h3><span>TOP 15</span></div>${renderBoardRows(b.member_board.slice(0, 15), x => x.name, x => x.count, x => x.share_pct + '%')}</article>
        <article class="panel"><div class="panelhead"><h3>AI 模型与工具热度榜</h3><span>规则关键词</span></div>${renderBoardRows(b.term_board.slice(0, 15), x => x.term, x => x.count)}</article>
      </div>
      <div class="twocol">
        <article class="panel"><div class="panelhead"><h3>分享域名资源榜</h3><span>TOP 15</span></div>${renderBoardRows(b.domain_board.slice(0, 15), x => x.domain, x => x.count)}</article>
        <article class="panel"><div class="panelhead"><h3>峰值活跃日榜</h3><span>TOP 10</span></div>${renderBoardRows(b.peak_days.slice(0, 10), x => x.day, x => x.count)}</article>
      </div>`;
  } catch (e) {
    $('boardsContainer').innerHTML = empty(e.message);
  }
}

async function exportBoardsHtml() {
  $('boardsExportBtn').disabled = true;
  $('boardsExportStatus').textContent = '正在导出独立可视化 HTML 看板…';
  try {
    const res = await post('/api/boards/export', {
      group: state.group,
      chat_type: state.chatType,
      anonymize: $('boardsAnonymize').checked,
    });
    $('boardsExportStatus').innerHTML = `<div class="notice">已导出 ${num(res.total_messages)} 条消息的多维榜单 HTML：<code>${esc(res.path)}</code></div>`;
  } catch (e) {
    $('boardsExportStatus').innerHTML = `<div class="notice error">${esc(e.message)}</div>`;
  } finally {
    $('boardsExportBtn').disabled = false;
  }
}

function renderCitedHtml(text) {
  return esc(text || '').replace(/\[?#(\d+)\]?/g, (m, id) => `<button type="button" class="cite-link" data-ctx-id="${id}">${m}</button>`);
}

function renderBriefingDetail(b) {
  const start = b.start || b.start_date || '';
  const end = b.end_exclusive || b.end_date || '';
  const periodRange = end ? `${start} ~ ${end}` : start;
  return `<div class="notice">简报 #${b.id} (${esc(periodRange)}) · ${esc(b.model || 'deterministic')}</div><pre class="ai-output">${renderCitedHtml(b.summary)}</pre>`;
}

async function loadAskView() {
  try {
    const res = await api('/api/briefings', { limit: 8 });
    const items = res.briefings || [];
    state.briefings = items;
    const hist = $('briefingHistoryList');
    if (hist) {
      hist.innerHTML = items.length
        ? items.map(b => `<button type="button" class="chat-chip" data-briefing-id="${b.id}">#${b.id} ${esc(b.start_date)} (${esc(b.period)})</button>`).join('')
        : '<span class="muted">暂无历史简报，点击上方按钮生成</span>';
    }
    if (items.length && !$('briefingOutput').dataset.loaded) {
      $('briefingOutput').innerHTML = renderBriefingDetail(items[0]);
    }
  } catch (_) {}
}

async function runAskHub() {
  const q = $('askInput').value.trim();
  if (!q) { toast('请输入问题', true); return; }
  $('askBtn').disabled = true;
  $('askOutput').innerHTML = '<p class="muted">正在跨源检索并汇总证据…</p>';
  try {
    const res = await post('/api/ask', { question: q, group: state.group, chat_type: state.chatType });
    const ev = (res.evidence || []).map(e => `<div class="resultrow"><div class="resultmeta"><span>#${e.id} · ${esc(e.ts)} · <b>${esc(e.sender)}</b> · ${esc(e.group_name)}</span><button class="plainlink" data-ctx-id="${e.id}">上下文 ↗</button></div><div class="resultbody">${esc(e.content)}</div></div>`).join('');
    $('askOutput').innerHTML = `<div class="notice">模式：${esc(res.mode)} · 有效引用 ${res.cited_ids.length} 条（点击 [#ID] 可直接回查原文上下文）</div><pre class="ai-output">${renderCitedHtml(res.answer)}</pre>${ev}`;
  } catch (e) {
    $('askOutput').innerHTML = `<div class="notice error">${esc(e.message)}</div>`;
  } finally {
    $('askBtn').disabled = false;
  }
}

async function runBriefing() {
  $('briefingBtn').disabled = true;
  $('briefingOutput').innerHTML = '<p class="muted">正在生成跨源情报简报…</p>';
  try {
    const res = await post('/api/briefings/generate', {
      period: $('briefingPeriod').value,
      anchor: $('briefingAnchor').value,
      group: state.group,
    });
    $('briefingOutput').dataset.loaded = '1';
    $('briefingOutput').innerHTML = renderBriefingDetail(res);
    await loadAskView();
  } catch (e) {
    $('briefingOutput').innerHTML = `<div class="notice error">${esc(e.message)}</div>`;
  } finally {
    $('briefingBtn').disabled = false;
  }
}

async function loadConflicts() {
  const box = $('conflictsList');
  if (!box) return;
  box.innerHTML = '<p class="muted">正在查询未裁决数据冲突…</p>';
  try {
    const res = await api('/api/conflicts', { resolution: 'open', limit: 50 });
    const items = res.conflicts || [];
    if (!items.length) {
      box.innerHTML = '<div class="notice">当前没有未裁决的数据冲突。</div>';
      return;
    }
    box.innerHTML = items.map(c => `<div class="resultrow"><div class="resultmeta"><span>冲突 #${c.id} · ${esc(c.group_name)} · ${esc(c.detected_at)} · ${esc(c.reason)}</span><div class="control-btns"><button class="plainlink" data-conflict-id="${c.id}" data-conflict-action="keep_old">保留旧记录</button><button class="plainlink" data-conflict-id="${c.id}" data-conflict-action="accept_new">采用新记录</button><button class="plainlink" data-conflict-id="${c.id}" data-conflict-action="ignore">忽略</button></div></div><div class="conflict-diff"><div class="conflict-box"><b>旧记录 (${esc(c.old_ts || '-')} · ${esc(c.old_kind || '')})</b><br>${esc((c.old_content || '').slice(0, 260))}</div><div class="conflict-box new"><b>新记录 (${esc(c.new_ts || '-')} · ${esc(c.new_kind || '')})</b><br>${esc((c.new_content || '').slice(0, 260))}</div></div></div>`).join('');
  } catch (e) {
    box.innerHTML = `<div class="notice error">${esc(e.message)}</div>`;
  }
}

async function importAdapterPayload(rawText) {
  const fmt = $('adapterFormat').value;
  const group = $('adapterGroup').value.trim();
  const data = (rawText !== undefined ? rawText : $('adapterPaste').value).trim();
  if (!data) { toast('请先选择导出文件或粘贴内容', true); return; }
  if (data.length > 14 * 1024 * 1024) { toast('内容过大，请控制在 14 MB 以内', true); return; }
  $('adapterImportBtn').disabled = true;
  try {
    const r = await post('/api/adapters/import', { format: fmt, group, data });
    $('adapterResult').innerHTML = `<div class="notice">适配器 (${esc(fmt)}) 导入 ${num(r.added)} 条，重复 ${num(r.duplicates)} 条，无效 ${num(r.invalid)} 条</div>`;
    $('adapterPaste').value = '';
    await refresh();
  } catch (e) {
    $('adapterResult').innerHTML = `<div class="notice error">${esc(e.message)}</div>`;
  } finally {
    $('adapterImportBtn').disabled = false;
  }
}

async function loadNotes() {
  try {
    const j = await api('/api/action-items', {
      group: state.group,
      chat_type: state.chatType,
      category: $('notesCategory').value,
      status: $('notesStatus').value,
      keyword: $('notesKeyword').value.trim(),
      limit: 120,
    });
    const counts = Object.entries(j.status_counts || {});
    $('notesCounts').innerHTML = counts.length
      ? counts.map(([k, v]) => `<span class="chip">${esc(k.toUpperCase())} · ${num(v)}</span>`).join('')
      : '<span class="muted">暂无持久化 Bug/待办条目</span>';
    $('notesList').innerHTML = (j.items || []).map(item => {
      const cats = (item.categories || []).map(c => `<span class="chip">${esc(c)}</span>`).join(' ');
      const ctxBtn = item.message_id ? `<button class="plainlink" data-ctx-id="${item.message_id}">上下文 ↗</button>` : '';
      return `<div class="resultrow"><div class="resultmeta"><span>#${item.id} · ${esc(item.ts)} · <b>${esc(item.sender)}</b> · [${esc(typeLabel(item.chat_type))}] ${esc(item.group_name)} · ${cats} <span class="chip">${esc(item.status)}</span></span><div class="control-btns">${ctxBtn}<button class="plainlink" data-github-tpl="${item.id}">GitHub Issue 模板</button><button class="plainlink" data-item-status="${item.id}" data-next-status="${item.status === 'done' ? 'open' : 'done'}">${item.status === 'done' ? '重开' : '标为完成'}</button><button class="plainlink" data-item-status="${item.id}" data-next-status="ignored">忽略</button></div></div><div class="resultbody">${esc(item.content)}</div></div>`;
    }).join('') || empty('当前筛选下没有 Bug、待办或线索条目');
  } catch (e) {
    $('notesList').innerHTML = empty(e.message);
  }
}

async function openGithubTemplate(itemId) {
  try {
    const tpl = await api('/api/action-items/github-template', { id: itemId });
    $('contextTitle').textContent = `GitHub Issue 模板 · 条目 #${tpl.item_id}`;
    const text = `# ${tpl.title}\n\nLabels: ${(tpl.labels || []).join(', ')}\n\n${tpl.body}`;
    $('contextBody').innerHTML = `<div class="notice">可直接复制下方 Markdown 创建 GitHub Issue${tpl.github_token_configured ? '（已检测到 WBOT_GITHUB_TOKEN，也可通过 API 直推）' : ''}</div><pre class="ai-output">${esc(text)}</pre>`;
    $('contextModal').hidden = false;
  } catch (e) {
    toast(e.message, true);
  }
}

async function loadOpsView() {
  try {
    const [jobsRes, connRes, logsRes] = await Promise.all([
      api('/api/jobs', { limit: 20 }),
      api('/api/connectors'),
      api('/api/ops/logs', { limit: 40 }),
    ]);
    const jobs = jobsRes.jobs || [];
    $('opsJobsList').innerHTML = jobs.length
      ? jobs.map(j => `<div class="resultrow"><div class="resultmeta"><span><b>${esc(j.title)}</b> · <code>${esc(j.id)}</code></span><span class="chip">${esc(j.status)} · ${num(j.progress || 0)}%</span></div><div class="muted">${esc(j.message || '')}${j.error ? ' · 错误：' + esc(j.error) : ''} · ${esc(j.updated_at || '')}</div></div>`).join('')
      : empty('暂无后台队列任务');
    const conns = connRes.connectors || [];
    $('opsConnectorsList').innerHTML = conns.map(c => {
      const tierCls = c.tier === 'official_core' ? 'tier-official' : 'tier-community';
      const tierLabel = c.tier === 'official_core' ? '官方合规内核' : (c.tier === 'community_opt_in' ? '社区可选插件' : '用户插件');
      return `<div class="resultrow"><div class="resultmeta"><span><b>${esc(c.name)}</b></span><span class="chip ${tierCls}">${tierLabel} · ${c.enabled ? '已启用' : '未启用'}</span></div><div class="muted">${esc(c.description)}</div></div>`;
    }).join('');
    const logs = logsRes.logs || [];
    $('opsLogsList').innerHTML = logs.length
      ? logs.slice(0, 20).map(l => `<div class="resultrow"><div class="resultmeta"><span><span class="chip">${esc((l.level || 'info').toUpperCase())}</span> <b>${esc(l.component || 'core')}</b> · ${esc(l.event || '')}</span><span class="muted">${esc(l.ts || '')}</span></div></div>`).join('')
      : empty('暂无运行日志');
  } catch (e) {
    toast(e.message, true);
  }
}

async function submitOpsJob(jobType, params = {}) {
  try {
    const job = await post('/api/jobs/submit', { job_type: jobType, params });
    $('opsActionOutput').innerHTML = `<div class="notice">后台任务已提交：<code>${esc(job.id)}</code>（${esc(job.title)}），状态自动刷新。</div>`;
    await loadOpsView();
    window.setTimeout(() => { if (state.view === 'ops') loadOpsView(); }, 1500);
  } catch (e) {
    $('opsActionOutput').innerHTML = `<div class="notice error">${esc(e.message)}</div>`;
  }
}

function connectEventStream() {
  if (typeof EventSource === 'undefined') return;
  try {
    const es = new EventSource('/api/events');
    es.addEventListener('job_update', () => {
      if (state.view === 'ops') loadOpsView();
    });
    es.addEventListener('alert_new', () => {
      pollAlertsBadge();
    });
  } catch (_) {}
}

async function openContext(messageId) {
  try {
    const data = await api('/api/context', { id: messageId, before: 6, after: 6 });
    const rows = [...data.before, data.target, ...data.after];
    $('contextTitle').textContent = `${data.target.group_name} · 消息 #${data.target.id} 上下文`;
    $('contextBody').innerHTML = rows.map(m => `<div class="resultrow${m.id === data.target.id ? ' ctx-target' : ''}"><div class="resultmeta">#${m.id} · ${esc(m.ts)} · <b>${esc(m.sender)}</b></div><div class="resultbody">${esc(m.content)}</div></div>`).join('');
    $('contextModal').hidden = false;
  } catch (e) {
    toast(e.message, true);
  }
}

async function discoverWechatChats() {
  const btn = $('discoverChats');
  const box = $('discoveredList');
  btn.disabled = true;
  box.hidden = false;
  box.innerHTML = '<p class="muted">正在从已登录微信读取会话列表（只读元数据，不导入消息正文）…</p>';
  try {
    const res = await post('/api/wechat/chats', {});
    const chats = res.chats || [];
    if (!chats.length) {
      box.innerHTML = empty('未在本机微信中发现有消息记录的会话');
      return;
    }
    const selfTip = res.self_info?.nick_name ? `当前微信账号：${esc(res.self_info.nick_name)} · ` : '';
    box.innerHTML = `<p class="muted">${selfTip}共发现 ${num(chats.length)} 个会话：点会话名填入分析框，点右侧“持续监听”即可后台自动盯群：</p><div class="chat-chips">${chats.slice(0, 60).map(c => `<div class="chat-chip"><button type="button" class="plainlink" data-pick-chat="${esc(c.display_name)}" data-pick-id="${esc(c.chat_id)}">[${esc(typeLabel(c.chat_type))}] ${esc(c.display_name)} <small>(${num(c.message_count)})</small></button><button type="button" class="mini-watch" data-watch-chat="${esc(c.display_name)}">⚡ 持续监听</button></div>`).join('')}</div>`;
  } catch (e) {
    box.innerHTML = `<div class="notice error">${esc(e.message)}</div>`;
  } finally {
    btn.disabled = false;
  }
}

async function importFile(file) {
  if (!file) return;
  if (file.size > 15 * 1024 * 1024) return toast('文件不能超过15 MB', true);
  const name = file.name;
  const text = await file.text();
  try {
    const r = await post('/api/import', { filename: name, data: text });
    $('importResult').innerHTML = `<div class="notice">导入 ${r.added} 条，重复 ${r.duplicates} 条，无效 ${r.invalid} 条${r.errors.length ? '；示例错误：' + esc(r.errors.slice(0, 2).join('，')) : ''}</div>`;
    await refresh();
  } catch (e) {
    toast(e.message, true);
  }
}

async function exportData() {
  try {
    const j = await api('/api/export', { group: state.group });
    const a = document.createElement('a');
    const url = URL.createObjectURL(new Blob([JSON.stringify(j, null, 2)], { type: 'application/json' }));
    a.href = url;
    a.download = 'wbot_messages_export.json';
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    toast('已准备消息 JSON；单次导入请求上限为 15 MB。');
  } catch (e) {
    toast(e.message, true);
  }
}

function periodChart(daily, period) {
  let items = daily;
  if (period === 'year') {
    const months = {};
    daily.forEach(d => {
      const key = d.day.slice(0, 7);
      months[key] = (months[key] || 0) + d.count;
    });
    items = Object.entries(months).map(([day, count]) => ({ day, count }));
  }
  if (!items.length) return empty('该周期没有已收录消息');
  const max = Math.max(...items.map(x => x.count), 1);
  return items.map(x => `<div class="barcol"><span class="barval">${num(x.count)}</span><div class="bar" style="height:${Math.max(4, x.count / max * 143)}px"></div><span class="barlabel">${esc(x.day.slice(5))}</span></div>`).join('');
}

async function loadPeriodReport() {
  try {
    const group = $('reportGroup').value.trim();
    const anchor = $('reportAnchor').value;
    const period = $('reportPeriod').value;
    if (!group || !anchor) throw Error('请填写会话名称和日期');
    const r = await api('/api/report', { group, period, anchor });
    const c = r.coverage;
    const t = r.totals;
    let coverage = c.available_messages ? `${esc(c.available_from)} 至 ${esc(c.available_to)}，共 ${num(c.available_messages)} 条` : '该会话尚无已收录消息';
    coverage += '；文字 ' + num(c.text_messages || 0) + ' 条，非文字元数据 ' + num(c.nontext_metadata_messages || 0) + ' 条，占位 ' + num(c.placeholder_messages || 0) + ' 条，无有效时间 ' + num(c.undated_messages || 0) + ' 条';
    $('periodReport').innerHTML = `<div class="cardrow"><div class="smcard"><label>本期消息</label><strong>${num(t.messages)}</strong></div><div class="smcard"><label>发送者显示名</label><strong>${num(t.sender_names)}</strong></div><div class="smcard"><label>有记录的日期</label><strong>${num(t.active_days)}</strong></div></div><article class="panel"><div class="panelhead"><h3>[${esc(typeLabel(r.chat_type))}] ${esc(r.group)} · ${esc(r.start)} 至 ${esc(r.end_exclusive)}（不含结束日）</h3><span>${esc(r.timezone)}</span></div><p class="reportintro">${esc(r.summary)}</p><p class="muted">已收录范围：${coverage}。范围完整性未知；不能将缺失历史视为无讨论。</p></article><div class="twocol"><article class="panel"><div class="panelhead"><h3>消息趋势</h3><span>${r.period === 'year' ? '按月' : '按日'}</span></div><div class="bars">${periodChart(r.daily, r.period)}</div></article><article class="panel"><div class="panelhead"><h3>关键词话题</h3><span>可多重命中</span></div><div class="topics">${topicsHTML(r.topics)}</div></article></div><article class="panel"><div class="panelhead"><h3>话题证据</h3><span>片段可按消息编号回查</span></div>${r.topics.map(x => `<div class="reporttopic"><b>${esc(x.topic)} · ${num(x.count)} 条</b>${x.examples.map(evidence).join('')}</div>`).join('') || empty('没有命中预设关键词')}</article><article class="panel"><div class="panelhead"><h3>活跃显示名</h3><span>${r.ranking_limited ? '显示前 20 名' : '全部'}</span></div>${r.ranking.map((m, i) => `<div class="rankmini"><span>${i + 1}</span><b>${esc(m.name)}</b><span>${num(m.active_days)} 天</span><strong class="minicount">${num(m.count)}</strong></div>`).join('') || empty('本期无发送者记录')}</article><div class="footnote">统计口径：${r.caveats.map(esc).join(' ')}</div>`;
  } catch (e) {
    $('periodReport').innerHTML = empty(e.message);
  }
}

async function runAiSummary() {
  const group = $('reportGroup').value.trim();
  const start = $('aiStartDate').value;
  const end = $('aiEndDate').value;
  if (!group || !start || !end) { toast('请填写目标会话与总结起止日期', true); return; }
  $('aiSummarizeBtn').disabled = true;
  $('aiResult').innerHTML = '<p class="muted">正在调用已配置的语义模型生成带证据总结…</p>';
  try {
    const res = await post('/api/ai/summarize', {
      group, start, end,
      focus: $('aiFocus').value.trim(),
      allow_remote: $('aiAllowRemote').checked,
    });
    $('aiResult').innerHTML = `<div class="notice">模型：${esc(res.model)} · 分析 ${num(res.input_messages)} 条消息 · 有效引用 ${res.cited_ids.length} 条${res.unverified_citations.length ? ' · 警告存在未核验引用 #' + res.unverified_citations.join(', #') : ''}</div><pre class="ai-output">${esc(res.summary)}</pre>`;
  } catch (e) {
    $('aiResult').innerHTML = `<div class="notice error">${esc(e.message)}</div>`;
  } finally {
    $('aiSummarizeBtn').disabled = false;
  }
}

async function loadAutoStatus() {
  try {
    const s = await api('/api/auto/status');
    state.autoEnabled = s.enabled;
    $('autoToggle').textContent = s.enabled ? '暂停自动更新' : '开启自动更新';
    let text = s.enabled ? `每日自动更新已开启（${s.schedule || '00:10'}，${s.timezone || ''}；启动后可补跑）。` : '每日自动更新已暂停。';
    if (s.running) text += ' 正在同步并生成报告…';
    if (s.last_success) text += ` 上次成功：${s.last_success.finished_at}；报告目录：${s.last_success.report_path}。`;
    if (s.last_error) text += ' 最近失败：' + s.last_error + '；将在 ' + s.retry_after + ' 后重试。';
    if (s.load_error) text += ' ' + s.load_error;
    $('autoStatus').textContent = text;
  } catch (e) {
    $('autoStatus').textContent = '无法读取自动更新状态：' + e.message;
  }
  setTimeout(loadAutoStatus, 15000);
}

async function toggleAuto() {
  const button = $('autoToggle');
  button.disabled = true;
  try {
    const s = await post('/api/auto/config', { enabled: !state.autoEnabled });
    state.autoEnabled = s.enabled;
    button.textContent = s.enabled ? '暂停自动更新' : '开启自动更新';
    $('autoStatus').textContent = s.enabled ? '每日自动更新已开启；请保持程序运行及微信登录。' : '每日自动更新已暂停；正在执行的任务不会中断。';
  } catch (e) {
    toast(e.message, true);
  } finally {
    button.disabled = false;
  }
}

async function pollHistory(id) {
  try {
    const j = await api('/api/history/status', { id });
    if (j.status === 'running') {
      $('historyStatus').textContent = '正在只读读取并校验本机历史，请保持微信登录…';
      setTimeout(() => pollHistory(id), 1500);
      return;
    }
    $('historySync').disabled = false;
    if (j.status === 'error') { $('historyStatus').textContent = '同步失败：' + j.error; return; }
    if (j.status === 'ready') {
      const r = j.result;
      const c = r.coverage;
      $('historyStatus').textContent = `同步完成 [${typeLabel(r.chat_type)}] ${r.group}：本次新增 ${num(r.added)} 条，已存在 ${num(r.duplicates)} 条，内容冲突 ${num(r.conflicts)} 条${r.conflict_aborted ? '（已整批中止保护数据）' : ''}；本地共 ${num(c.available_messages)} 条，范围 ${c.available_from || '无'} 至 ${c.available_to || '无'}。完整性未知。`;
      await refresh();
      await loadPeriodReport();
    }
  } catch (e) {
    $('historySync').disabled = false;
    $('historyStatus').textContent = '读取同步状态失败：' + e.message;
  }
}

async function startHistory() {
  const group = $('reportGroup').value.trim();
  if (!group) { toast('请填写会话名称（群名 / 联系人 / 微信号）', true); return; }
  $('historySync').disabled = true;
  $('historyStatus').textContent = '正在准备同步…';
  try {
    const j = await post('/api/history/start', { group, chat: group });
    setTimeout(() => pollHistory(j.id), 1500);
  } catch (e) {
    $('historySync').disabled = false;
    $('historyStatus').textContent = '无法开始：' + e.message;
  }
}

async function pollReports(id) {
  try {
    const j = await api('/api/reports/status', { id });
    if (j.status === 'running') {
      $('reportBatchStatus').textContent = '正在生成报告，消息较多时需要等待…';
      setTimeout(() => pollReports(id), 1000);
      return;
    }
    $('reportBatch').disabled = false;
    if (j.status === 'error') { $('reportBatchStatus').textContent = '生成失败：' + j.error; return; }
    if (j.status === 'ready') {
      const c = j.result.counts;
      $('reportBatchStatus').textContent = `已生成日报 ${c.day}、周报 ${c.week}、月报 ${c.month}、年报 ${c.year}；目录：${j.result.path}`;
    }
  } catch (e) {
    $('reportBatch').disabled = false;
    $('reportBatchStatus').textContent = '读取报告状态失败：' + e.message;
  }
}

async function startReports() {
  const group = $('reportGroup').value.trim();
  if (!group) { toast('请填写会话名称', true); return; }
  $('reportBatch').disabled = true;
  $('reportBatchStatus').textContent = '正在准备生成报告…';
  try {
    const j = await post('/api/reports/start', { group });
    setTimeout(() => pollReports(j.id), 1000);
  } catch (e) {
    $('reportBatch').disabled = false;
    $('reportBatchStatus').textContent = '无法开始：' + e.message;
  }
}

async function loadWechatSummary() {
  try {
    const group = $('wechatGroup').value.trim();
    if (!group) return;
    const s = await api('/api/wechat/summary', { group });
    $('wechatCaptureCount').textContent = num(s.captures);
    $('wechatLineCount').textContent = num(s.lines);
    $('wechatTopicCount').textContent = num(s.topics.length);
    $('wechatTopics').innerHTML = topicsHTML(s.topics);
    $('wechatKeywords').innerHTML = (s.keywords || []).slice(0, 16).map(k => `<span class="chip">${esc(k.term)} · ${num(k.count)}</span>`).join('');
    $('wechatEvidence').innerHTML = s.topics.map(t => `<div class="reporttopic"><b>${esc(t.topic)} · ${num(t.count)} 行</b>${t.examples.map(e => `<div class="quote"><small>文字 #${esc(e.id)} · 采集于 ${esc(e.ts)}</small><p>${esc(e.content)}</p></div>`).join('')}</div>`).join('')
      || empty('保存文字后，这里会展示关键词命中线索');
    await loadWechatSearch(true);
  } catch (e) {
    toast(e.message, true);
  }
}

async function loadWechatSearch(reset) {
  try {
    const offset = reset ? 0 : state.wechatOffset;
    const j = await api('/api/wechat/search', {
      group: $('wechatGroup').value.trim(),
      keyword: $('wechatSearch').value.trim(),
      offset, limit: 100,
    });
    const rows = j.lines.map(r => `<div class="resultrow"><div class="resultmeta">采集 #${esc(r.capture_id)} · ${esc(r.captured_at)} · 第 ${esc(r.line_number)} 行</div><div class="resultbody">${esc(r.content)}</div></div>`).join('');
    if (reset) $('wechatRecent').innerHTML = rows || empty('没有匹配的识别文字');
    else $('wechatRecent').innerHTML += rows;
    state.wechatOffset = offset + j.lines.length;
    $('wechatSearchCount').textContent = `${num(j.total)} 行匹配`;
    $('wechatMore').hidden = state.wechatOffset >= j.total;
  } catch (e) {
    toast(e.message, true);
  }
}

async function backupData() {
  try {
    const r = await post('/api/backup', {});
    toast('已备份并校验：' + r.path);
  } catch (e) {
    toast('备份失败：' + e.message, true);
  }
}

function captureControls(busy) {
  $('captureStart').disabled = busy;
  $('wechatGroup').disabled = busy;
  $('wechatDelay').disabled = busy;
}

async function pollCapture(id) {
  try {
    const j = await api('/api/wechat/status', { id });
    const labels = {
      waiting: '倒计时进行中，请切回微信并保持目标会话可见。',
      capturing: '正在读取微信窗口画面…',
      recognizing: '画面已读取，正在本机识别文字；首次加载模型可能较慢。',
    };
    if (labels[j.status]) {
      $('captureStatus').textContent = labels[j.status];
      setTimeout(() => pollCapture(id), 1000);
      return;
    }
    captureControls(false);
    if (j.status === 'error') { $('captureStatus').textContent = '读取失败：' + j.error; return; }
    if (j.status === 'ready') {
      const lines = j.result.lines || [];
      state.captureId = id;
      $('wechatGroup').value = j.group;
      $('captureText').value = lines.map(x => x.text).join('\n');
      $('captureReview').hidden = false;
      const low = lines.filter(x => x.score < 0.8).length;
      $('captureConfidence').textContent = `识别 ${lines.length} 行，其中 ${low} 行置信度低于 0.8；请逐行核对。`;
      $('captureSave').disabled = !lines.length;
      $('captureStatus').textContent = lines.length ? '识别完成，请核对后再保存。' : '没有识别到可保存的文字，请调整窗口后重试。';
      return;
    }
    $('captureStatus').textContent = '采集状态：' + j.status;
  } catch (e) {
    captureControls(false);
    $('captureStatus').textContent = '读取状态失败：' + e.message;
  }
}

async function startCapture() {
  const group = $('wechatGroup').value.trim();
  if (!group) { toast('请填写完整会话名', true); return; }
  state.captureId = null;
  $('captureReview').hidden = true;
  captureControls(true);
  $('captureStatus').textContent = '正在准备采集…';
  try {
    const j = await post('/api/wechat/start', { group, delay: Number($('wechatDelay').value) });
    $('captureStatus').textContent = `请在 ${j.delay} 秒内切回微信，打开目标会话并保持窗口完整可见。`;
    setTimeout(() => pollCapture(j.id), 1000);
  } catch (e) {
    captureControls(false);
    $('captureStatus').textContent = '无法开始：' + e.message;
  }
}

async function saveCapture() {
  if (!state.captureId) return;
  const lines = $('captureText').value.split(/\r?\n/).map(x => x.trim()).filter(Boolean);
  if (!lines.length) { toast('请至少保留一行核对后的文字', true); return; }
  $('captureSave').disabled = true;
  try {
    const result = await post('/api/wechat/save', { id: state.captureId, lines });
    $('captureStatus').textContent = `已保存 ${result.lines} 行核对后的文字。`;
    state.captureId = null;
    $('captureReview').hidden = true;
    await loadWechatSummary();
  } catch (e) {
    $('captureSave').disabled = false;
    toast(e.message, true);
  }
}

document.querySelectorAll('[data-view]').forEach(e => e.addEventListener('click', () => view(e.dataset.view)));
document.querySelectorAll('[data-go]').forEach(e => e.addEventListener('click', () => view(e.dataset.go)));
$('chatTypeFilter').addEventListener('change', e => { state.chatType = e.target.value; state.group = ''; refresh(); });
$('group').addEventListener('change', e => { state.group = e.target.value; if (state.group) $('reportGroup').value = state.group; $('daySelect').value = ''; refresh(); });
$('daySelect').addEventListener('change', loadDaily);
$('memberSelect').addEventListener('change', loadMember);
$('printReport').addEventListener('click', () => window.print());
$('printMember').addEventListener('click', () => window.print());
$('searchButton').addEventListener('click', () => loadSearch(true));
$('searchTerm').addEventListener('keydown', e => { if (e.key === 'Enter') loadSearch(true); });
$('searchPrev').addEventListener('click', () => { state.searchOffset = Math.max(0, state.searchOffset - state.searchLimit); loadSearch(false); });
$('searchNext').addEventListener('click', () => { state.searchOffset += state.searchLimit; loadSearch(false); });
$('notesRefresh').addEventListener('click', loadNotes);
$('boardsRefresh').addEventListener('click', loadBoards);
$('boardsExportBtn').addEventListener('click', exportBoardsHtml);
$('monitorToggleBtn').addEventListener('click', async () => {
  try {
    const res = await post('/api/monitor/config', { enabled: !state.monitorEnabled });
    toast(res.enabled ? '实时监控已开启' : '实时监控已暂停');
    await loadMonitorView();
  } catch (e) { toast(e.message, true); }
});
$('monitorPollNow').addEventListener('click', async () => {
  $('monitorPollNow').disabled = true;
  try {
    const res = await post('/api/sources/poll', {});
    toast(`巡检完成：新增 ${num(res.added)} 条，触发告警 ${num(res.alerts)} 条${res.errors?.length ? '；部分源失败' : ''}`);
    await refresh();
    await loadMonitorView();
  } catch (e) { toast(e.message, true); }
  finally { $('monitorPollNow').disabled = false; }
});
$('monitorSaveOpts').addEventListener('click', async () => {
  try {
    if ($('monitorBrowserNotify').checked && typeof Notification !== 'undefined' && Notification.permission === 'default') {
      await Notification.requestPermission();
    }
    await post('/api/monitor/config', {
      desktop_notify: $('monitorDesktopNotify').checked,
      webhook_url: $('monitorWebhookUrl').value.trim(),
      briefing_push_enabled: $('monitorBriefPushEnabled')?.checked,
      briefing_push_time: $('monitorBriefPushTime')?.value || '08:30',
    });
    toast('通知与定时简报设置已保存');
    await loadMonitorView();
  } catch (e) { toast(e.message, true); }
});
$('monitorPushBriefNow').addEventListener('click', async () => {
  try {
    const r = await post('/api/briefings/push', {
      period: 'day',
      group: state.group,
      webhook_url: $('monitorWebhookUrl').value.trim(),
    });
    toast(r.message || (r.ok ? '今日简报已推送' : '推送失败'), !r.ok);
  } catch (e) { toast(e.message, true); }
});
$('sourceAddBtn').addEventListener('click', async () => {
  try {
    await post('/api/sources/add', {
      kind: $('sourceKind').value,
      name: $('sourceName').value.trim(),
      target: $('sourceTarget').value.trim(),
      parser: $('sourceParser').value,
      interval_sec: Number($('sourceInterval').value || 180),
    });
    $('sourceName').value = '';
    $('sourceTarget').value = '';
    toast('信息源已添加');
    await loadMonitorView();
  } catch (e) { toast(e.message, true); }
});
$('sourcesList').addEventListener('click', async e => {
  const pollBtn = e.target.closest('[data-src-poll]');
  if (pollBtn) {
    pollBtn.disabled = true;
    try {
      const r = await post('/api/sources/poll', { id: pollBtn.dataset.srcPoll });
      toast(`抓取完成：新增 ${num(r.added)} 条，触发告警 ${num(r.alerts)} 条`);
      await refresh();
      await loadMonitorView();
    } catch (err) { toast(err.message, true); }
    finally { pollBtn.disabled = false; }
    return;
  }
  const togBtn = e.target.closest('[data-src-toggle]');
  if (togBtn) {
    try {
      await post('/api/sources/toggle', { id: togBtn.dataset.srcToggle, enabled: togBtn.dataset.srcEnabled !== '1' });
      await loadMonitorView();
    } catch (err) { toast(err.message, true); }
    return;
  }
  const delBtn = e.target.closest('[data-src-del]');
  if (delBtn) {
    try {
      await post('/api/sources/remove', { id: delBtn.dataset.srcDel });
      await loadMonitorView();
    } catch (err) { toast(err.message, true); }
  }
});
$('ruleAddBtn').addEventListener('click', async () => {
  try {
    const name = $('ruleNameInput').value.trim();
    const keywords = $('ruleKeywordsInput').value.split(/[,，]/).map(s => s.trim()).filter(Boolean);
    const severity = $('ruleSeverityInput').value;
    const next = [...(state.alertRules || []), { name, keywords, severity, enabled: true, regex: '' }];
    await post('/api/alert-rules', { rules: next });
    $('ruleNameInput').value = '';
    $('ruleKeywordsInput').value = '';
    toast('告警规则已保存');
    await loadMonitorView();
  } catch (e) { toast(e.message, true); }
});
$('alertRulesList').addEventListener('click', async e => {
  const delBtn = e.target.closest('[data-rule-del]');
  if (!delBtn) return;
  try {
    const next = (state.alertRules || []).filter(r => r.id !== delBtn.dataset.ruleDel);
    await post('/api/alert-rules', { rules: next });
    await loadMonitorView();
  } catch (err) { toast(err.message, true); }
});
$('alertsUnreadOnly').addEventListener('change', loadMonitorView);
$('alertsMarkRead').addEventListener('click', async () => {
  try {
    await post('/api/alerts/read', {});
    await loadMonitorView();
  } catch (e) { toast(e.message, true); }
});
$('alertsList').addEventListener('click', async e => {
  const ctxBtn = e.target.closest('[data-ctx-id]');
  if (ctxBtn) { openContext(ctxBtn.dataset.ctxId); return; }
  const readBtn = e.target.closest('[data-alert-read]');
  if (readBtn) {
    try {
      await post('/api/alerts/read', { ids: [Number(readBtn.dataset.alertRead)] });
      await loadMonitorView();
    } catch (err) { toast(err.message, true); }
  }
});
$('notesCategory').addEventListener('change', loadNotes);
$('notesStatus').addEventListener('change', loadNotes);
$('notesKeyword').addEventListener('keydown', e => { if (e.key === 'Enter') loadNotes(); });
$('manualTodoAdd').addEventListener('click', async () => {
  const title = $('manualTodoTitle').value.trim();
  if (!title) { toast('请输入待办内容', true); return; }
  try {
    await post('/api/action-items/create', { title, category: $('manualTodoCat').value, group: state.group || '个人待办' });
    $('manualTodoTitle').value = '';
    toast('待办已添加');
    await loadNotes();
  } catch (e) { toast(e.message, true); }
});
$('askBtn').addEventListener('click', runAskHub);
$('askInput').addEventListener('keydown', e => { if (e.key === 'Enter') runAskHub(); });
$('askOutput').addEventListener('click', e => { const b = e.target.closest('[data-ctx-id]'); if (b) openContext(b.dataset.ctxId); });
$('briefingBtn').addEventListener('click', runBriefing);
$('briefingOutput').addEventListener('click', e => { const b = e.target.closest('[data-ctx-id]'); if (b) openContext(b.dataset.ctxId); });
$('briefingHistoryList').addEventListener('click', e => {
  const b = e.target.closest('[data-briefing-id]');
  if (!b) return;
  const hit = (state.briefings || []).find(x => String(x.id) === String(b.dataset.briefingId));
  if (hit) {
    $('briefingOutput').dataset.loaded = '1';
    $('briefingOutput').innerHTML = renderBriefingDetail(hit);
  }
});
$('conflictsRefreshBtn').addEventListener('click', loadConflicts);
$('conflictsList').addEventListener('click', async e => {
  const b = e.target.closest('[data-conflict-id]');
  if (!b) return;
  try {
    await post('/api/conflicts/resolve', { id: Number(b.dataset.conflictId), action: b.dataset.conflictAction });
    toast('冲突已裁决');
    await loadConflicts();
  } catch (err) { toast(err.message, true); }
});
$('monitorTestWebhookBtn').addEventListener('click', async () => {
  try {
    const res = await post('/api/monitor/test-webhook', { webhook_url: $('monitorWebhookUrl').value.trim() });
    toast(res.message || (res.ok ? '测试通知已发送' : '发送失败'), !res.ok);
  } catch (e) { toast(e.message, true); }
});
$('adapterImportBtn').addEventListener('click', () => importAdapterPayload());
$('adapterFile').addEventListener('change', async e => {
  const f = e.target.files[0];
  if (!f) return;
  if (f.size > 14 * 1024 * 1024) { toast('文件不能超过 14 MB', true); return; }
  await importAdapterPayload(await f.text());
});
$('exportJson').addEventListener('click', exportData);
$('file').addEventListener('change', e => importFile(e.target.files[0]));
async function loadDemoData() {
  try {
    const r = await post('/api/demo', {});
    toast(`演示数据已导入 ${r.added} 条，去重 ${r.duplicates} 条`);
    await refresh();
    view('overview');
  } catch (e) {
    toast(e.message, true);
  }
}
$('demoButton').addEventListener('click', loadDemoData);
$('captureStart').addEventListener('click', startCapture);
$('captureSave').addEventListener('click', saveCapture);
$('wechatGroup').addEventListener('change', loadWechatSummary);
$('backupData').addEventListener('click', backupData);
$('wechatSearchButton').addEventListener('click', () => loadWechatSearch(true));
$('wechatSearch').addEventListener('keydown', e => { if (e.key === 'Enter') loadWechatSearch(true); });
$('wechatMore').addEventListener('click', () => loadWechatSearch(false));
$('closeApp').addEventListener('click', async () => {
  try {
    const r = await post('/api/shutdown', {});
    $('closeApp').disabled = true;
    $('autoStatus').textContent = r.message;
    toast(r.message);
  } catch (e) {
    toast(e.message, true);
  }
});
$('autoToggle').addEventListener('click', toggleAuto);
$('discoverChats').addEventListener('click', discoverWechatChats);
$('quickWatchBtn').addEventListener('click', () => quickWatchChat());
$('wxConnBadge').addEventListener('click', () => {
  view('report');
  if ($('wxConnectBody')) {
    state.wxConfigManuallyToggled = true;
    $('wxConnectBody').hidden = false;
  }
  $('wxDirInput')?.focus?.();
});
$('wxToggleConfigBtn').addEventListener('click', () => {
  if ($('wxConnectBody')) {
    state.wxConfigManuallyToggled = true;
    $('wxConnectBody').hidden = !$('wxConnectBody').hidden;
  }
});
$('wxDetectBtn').addEventListener('click', async () => {
  $('wxDetectBtn').disabled = true;
  try {
    const res = await api('/api/settings/detect-wechat');
    renderDetectedDirs(res.detected || []);
    if ((res.detected || []).length === 1 && !$('wxDirInput').value.trim()) {
      await saveGuiSettings(res.detected[0].path);
    }
  } catch (e) { toast(e.message, true); }
  finally { $('wxDetectBtn').disabled = false; }
});
$('wxBrowseBtn').addEventListener('click', async () => {
  $('wxBrowseBtn').disabled = true;
  try {
    const res = await post('/api/settings/pick-folder', {});
    if (res.path) {
      $('wxDirInput').value = res.path;
      await saveGuiSettings(res.path);
    }
  } catch (e) { toast(e.message, true); }
  finally { $('wxBrowseBtn').disabled = false; }
});
$('wxSaveSettingsBtn').addEventListener('click', () => saveGuiSettings());
$('wxDetectedPills').addEventListener('click', async e => {
  const btn = e.target.closest('[data-use-wxdir]');
  if (btn) await saveGuiSettings(btn.dataset.useWxdir);
});
$('discoveredList').addEventListener('click', e => {
  const watchBtn = e.target.closest('[data-watch-chat]');
  if (watchBtn) {
    quickWatchChat(watchBtn.dataset.watchChat);
    return;
  }
  const chip = e.target.closest('[data-pick-chat]');
  if (chip) {
    $('reportGroup').value = chip.dataset.pickChat;
    $('wechatGroup').value = chip.dataset.pickChat;
  }
});
$('historySync').addEventListener('click', startHistory);
$('reportGenerate').addEventListener('click', loadPeriodReport);
$('reportBatch').addEventListener('click', startReports);
$('printPeriod').addEventListener('click', () => window.print());
$('aiSummarizeBtn').addEventListener('click', runAiSummary);
$('rankRows').addEventListener('click', e => {
  const btn = e.target.closest('[data-member]');
  if (btn) { $('memberSelect').value = btn.dataset.member; view('member'); }
});
$('searchResults').addEventListener('click', e => {
  const btn = e.target.closest('[data-ctx-id]');
  if (btn) openContext(btn.dataset.ctxId);
});
$('notesList').addEventListener('click', async e => {
  const btn = e.target.closest('[data-ctx-id]');
  if (btn) { openContext(btn.dataset.ctxId); return; }
  const ghBtn = e.target.closest('[data-github-tpl]');
  if (ghBtn) { openGithubTemplate(ghBtn.dataset.githubTpl); return; }
  const stBtn = e.target.closest('[data-item-status]');
  if (stBtn) {
    try {
      await post('/api/action-items/update', { id: Number(stBtn.dataset.itemStatus), status: stBtn.dataset.nextStatus });
      await loadNotes();
    } catch (err) { toast(err.message, true); }
  }
});
$('onboardingDismiss').addEventListener('click', () => { state.onboardingDismissed = true; $('onboardingBanner').hidden = true; });
$('onbDemoBtn').addEventListener('click', loadDemoData);
$('onbImportBtn').addEventListener('click', () => view('import'));
$('onbMonitorBtn').addEventListener('click', () => view('monitor'));
$('opsRefreshBtn').addEventListener('click', loadOpsView);
$('opsBuildSemanticBtn').addEventListener('click', () => submitOpsJob('semantic_index', { group: state.group }));
$('opsBackupRotateBtn').addEventListener('click', () => submitOpsJob('backup_rotate', { keep: 7 }));
$('opsDbVerifyBtn').addEventListener('click', () => submitOpsJob('db_verify', { rebuild_fts: true }));
$('opsDiagExportBtn').addEventListener('click', () => submitOpsJob('diagnostic_bundle', {}));
$('opsMediaEnqueueBtn').addEventListener('click', () => submitOpsJob('media_enqueue', { group: state.group }));
$('contextClose').addEventListener('click', () => { $('contextModal').hidden = true; });
$('now').textContent = new Date().toLocaleDateString('zh-CN');
{
  const d = new Date();
  const today = [d.getFullYear(), String(d.getMonth() + 1).padStart(2, '0'), String(d.getDate()).padStart(2, '0')].join('-');
  $('reportAnchor').value = today;
  $('briefingAnchor').value = today;
  $('aiStartDate').value = today;
  $('aiEndDate').value = today;
}

function renderWxConnState(s) {
  const badge = $('wxConnBadge');
  const statusChip = $('wxConnectStatusText');
  const summary = $('wxDirSummary');
  const body = $('wxConnectBody');
  if ($('wxDirInput') && s.wechat_dir !== undefined) $('wxDirInput').value = s.wechat_dir || '';
  if ($('wxAllowAnyCheck') && s.allow_any_chat !== undefined) $('wxAllowAnyCheck').checked = !!s.allow_any_chat;
  if ($('wxTzSelect') && s.timezone) {
    const sel = $('wxTzSelect');
    if ([...((sel.options) || [])].some(o => o.value === s.timezone)) sel.value = s.timezone;
    $('tzBadge').textContent = 'TZ: ' + s.timezone;
  }
  const connected = !!s.wechat_dir;
  const wxRun = s.wechat_running;
  const label = connected
    ? (wxRun === false ? '微信目录已连 · 请登录微信' : '微信已连接')
    : '未连接微信 · 点击设置';
  if (badge) {
    badge.textContent = label;
    badge.className = 'wxpill ' + (connected ? 'connected' : 'disconnected');
  }
  if (statusChip) {
    statusChip.textContent = connected ? (wxRun === false ? '目录已连 · 微信未运行' : '已连接 · 微信运行中') : '未配置目录';
    statusChip.className = 'chip ' + (connected ? 'tier-official' : 'tier-community');
  }
  if (summary) {
    summary.textContent = connected
      ? `${s.wechat_dir} · ${s.timezone || 'Asia/Shanghai'}`
      : '请点击右侧“修改目录与时区”选择本机微信数据目录';
  }
  // Auto-collapse configuration form once connected so the main screen stays calm and clean
  if (body && state.wxConfigManuallyToggled === undefined) {
    body.hidden = connected;
  }
}

async function loadGuiSettings(detect = false) {
  try {
    const s = await api('/api/settings', detect ? { detect: '1' } : {});
    renderWxConnState(s);
    if (detect && Array.isArray(s.detected_dirs)) {
      renderDetectedDirs(s.detected_dirs);
    }
  } catch (_) {}
}

function renderDetectedDirs(dirs) {
  const box = $('wxDetectedPills');
  if (!box) return;
  if (!dirs || !dirs.length) {
    box.innerHTML = '<span class="muted">未自动扫描到微信数据目录，请点击“浏览文件夹”手动选择 xwechat_files 目录。</span>';
    return;
  }
  box.innerHTML = dirs.map(d => `<button type="button" class="detected-pill" data-use-wxdir="${esc(d.path)}">检测到目录：${esc(d.path)}（${num(d.accounts)} 账号 · 点击一键连接）</button>`).join('');
}

async function saveGuiSettings(explicitDir) {
  const wdir = explicitDir !== undefined ? explicitDir : $('wxDirInput').value.trim();
  const allowAny = $('wxAllowAnyCheck') ? $('wxAllowAnyCheck').checked : true;
  const tz = $('wxTzSelect') ? $('wxTzSelect').value : '';
  try {
    const s = await post('/api/settings', { wechat_dir: wdir, allow_any_chat: allowAny, timezone: tz });
    renderWxConnState(s);
    toast(s.wechat_dir ? '微信目录与设置已保存！现在可直接点击“发现本机微信会话”' : '设置已保存');
  } catch (e) {
    toast(e.message, true);
  }
}

async function quickWatchChat(chatName) {
  const target = (chatName || $('reportGroup').value).trim();
  if (!target) { toast('请先选择或填写要监听的微信群名/会话名', true); return; }
  $('reportGroup').value = target;
  $('historyStatus').textContent = `正在为「${target}」开启持续监听并同步最新记录…`;
  try {
    const res = await post('/api/wechat/quick-watch', { chat: target, interval_sec: 180, desktop_notify: true });
    toast(res.message || `已开启对「${target}」的持续监听`);
    $('historyStatus').textContent = res.message + '（后台巡检已启动）';
    if (res.sync_job && res.sync_job.id) {
      state.historyId = res.sync_job.id;
      window.setTimeout(pollHistory, 1000);
    }
    await loadGuiSettings(false);
    await pollAlertsBadge();
  } catch (e) {
    $('historyStatus').textContent = '开启监听失败：' + e.message;
    toast(e.message, true);
  }
}

async function init() {
  try {
    const session = await api('/api/session');
    state.session = session;
    csrfToken = session.token;
    if (session.timezone) $('tzBadge').textContent = 'TZ: ' + session.timezone;
    if (session.llm && session.llm.configured) $('aiPanel').hidden = false;
    if (session.group) {
      $('reportGroup').value = session.group;
      $('wechatGroup').value = session.group;
    }
    await refresh();
    await loadWechatSummary();
    if ($('reportGroup').value) await loadPeriodReport();
    await loadAutoStatus();
    await loadGuiSettings(false);
    await pollAlertsBadge();
    connectEventStream();
    if (typeof navigator !== 'undefined' && navigator.serviceWorker && typeof navigator.serviceWorker.register === 'function') {
      navigator.serviceWorker.register('/sw.js').catch(() => {});
    }
  } catch (e) {
    toast('初始化失败：' + e.message, true);
  }
}

init();
