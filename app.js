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
const typeLabel = t => ({ group: '群聊', private: '私聊', self: '本人备忘', service: '助手/服务', imported: '导入' }[t] || t || '群聊');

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
    boards: '榜单与可视化',
    notes: 'Bug 与备忘提取',
    wechat: '微信画面识别',
    overview: '分析总览',
    ranking: '成员活跃榜',
    daily: '每日讨论简报',
    member: '成员画像',
    search: '原文检索',
    import: '数据导入',
  };
  $('breadcrumb').textContent = `工作空间 / ${names[v] || v}`;
  if (v === 'boards') loadBoards();
  if (v === 'notes') loadNotes();
  if (v === 'daily') loadDaily();
  if (v === 'member') loadMember();
  if (v === 'search') loadSearch(true);
  if (v === 'wechat') loadWechatSummary();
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
    const j = await api('/api/search', {
      group: state.group,
      chat_type: state.chatType,
      keyword: $('searchTerm').value.trim(),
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
      const alpha = (0.08 + 0.88 * (h.count / maxH)).toFixed(2);
      const fg = Number(alpha) > 0.55 ? '#fff' : '#0f172a';
      return `<div class="heat-cell" style="background:rgba(51,92,239,${alpha});color:${fg}"><b>${esc(h.hour)}</b><small>${num(h.count)}</small></div>`;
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

async function loadNotes() {
  try {
    const j = await api('/api/notes', {
      group: state.group,
      chat_type: state.chatType,
      category: $('notesCategory').value,
      keyword: $('notesKeyword').value.trim(),
      limit: 120,
    });
    const counts = Object.entries(j.category_counts || {});
    $('notesCounts').innerHTML = counts.length
      ? counts.map(([k, v]) => `<span class="chip">${esc(k.toUpperCase())} · ${num(v)}</span>`).join('')
      : '<span class="muted">未提取到匹配的 Bug/待办/代码/链接记录</span>';
    $('notesList').innerHTML = j.items.map(item => `<div class="resultrow"><div class="resultmeta"><span>#${item.id} · ${esc(item.ts)} · <b>${esc(item.sender)}</b> · [${esc(typeLabel(item.chat_type))}] ${esc(item.group_name)} · ${item.categories.map(c => `<span class="chip">${esc(c)}</span>`).join(' ')}</span><button class="plainlink" data-ctx-id="${item.id}">查看上下文 ↗</button></div><div class="resultbody">${esc(item.content)}</div></div>`).join('')
      || empty('当前筛选下没有提取到 Bug、待办、代码或链接线索');
  } catch (e) {
    $('notesList').innerHTML = empty(e.message);
  }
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
    const selfTip = res.self_info?.nick_name ? `当前微信账号：${esc(res.self_info.nick_name)}（${esc(res.self_info.username)}） · ` : '';
    box.innerHTML = `<p class="muted">${selfTip}共发现 ${num(chats.length)} 个有记录的会话，点击即可填入同步框：</p><div class="chat-chips">${chats.slice(0, 60).map(c => `<button type="button" class="chat-chip" data-pick-chat="${esc(c.display_name)}" data-pick-id="${esc(c.chat_id)}"><b>[${esc(typeLabel(c.chat_type))}]</b> ${esc(c.display_name)} <small>(${num(c.message_count)})</small></button>`).join('')}</div>`;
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
$('notesCategory').addEventListener('change', loadNotes);
$('notesKeyword').addEventListener('keydown', e => { if (e.key === 'Enter') loadNotes(); });
$('exportJson').addEventListener('click', exportData);
$('file').addEventListener('change', e => importFile(e.target.files[0]));
$('demoButton').addEventListener('click', async () => {
  try {
    const r = await post('/api/demo', {});
    toast(`演示数据已导入 ${r.added} 条，去重 ${r.duplicates} 条`);
    await refresh();
    view('overview');
  } catch (e) {
    toast(e.message, true);
  }
});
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
$('discoveredList').addEventListener('click', e => {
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
$('notesList').addEventListener('click', e => {
  const btn = e.target.closest('[data-ctx-id]');
  if (btn) openContext(btn.dataset.ctxId);
});
$('contextClose').addEventListener('click', () => { $('contextModal').hidden = true; });
$('now').textContent = new Date().toLocaleDateString('zh-CN');
{
  const d = new Date();
  const today = [d.getFullYear(), String(d.getMonth() + 1).padStart(2, '0'), String(d.getDate()).padStart(2, '0')].join('-');
  $('reportAnchor').value = today;
  $('aiStartDate').value = today;
  $('aiEndDate').value = today;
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
  } catch (e) {
    toast('初始化失败：' + e.message, true);
  }
}

init();
