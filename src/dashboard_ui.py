#!/usr/bin/env python3
"""Lightweight offline bilingual (ZH/EN) Dashboard UI for Antigravity Usage Monitor v2."""
DASHBOARD_HTML = r"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8" /><meta name="viewport" content="width=device-width,initial-scale=1" />
<title>UsageMonitor</title><script src="/preload.js"></script><style>
:root { --bg: #0b0f17; --card: #121824; --bd: #243047; --fg: #e6edf7; --mut: #8b9ab5; --blue: #38bdf8; --ok: #34d399; }
* { box-sizing: border-box; }
body { background: var(--bg); color: var(--fg); max-width: 1180px; margin: 0 auto; padding: 10px 14px 20px; overflow-x: hidden; display: flex; gap: 10px;
  flex-direction: column; font: 12.5px/1.45 system-ui, -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif; }
.r, .hd { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.hd { justify-content: space-between; margin-bottom: 6px; }
.top { position: sticky; top: 0; z-index: 20; background: #0b0f17f2; border-bottom: 1px solid var(--bd); padding: 8px 14px; margin: -10px -14px 0; }
.p { display: inline-flex; align-items: center; gap: 4px; padding: 1px 7px; border-radius: 999px; font-weight: 600; font-size: 11px;
  background: #182132; color: var(--c, var(--mut)); border: 1px solid var(--c, var(--bd)); }
.b, select, input { background: #182132; color: var(--fg); border: 1px solid var(--bd); border-radius: 6px; padding: 3px 8px; font: inherit; height: 26px; }
.seg { background: var(--card); border: 1px solid var(--bd); border-radius: 7px; padding: 2px; gap: 2px; font-size: 11.5px; }
.seg button { border: 0; background: none; color: var(--mut); padding: 2px 8px; border-radius: 5px; font: inherit; font-weight: 600; }
button, select { cursor: pointer; }
.seg button.act { background: var(--blue); color: #07121f; }
.g { display: grid; grid-template-columns: repeat(auto-fit, minmax(var(--min, 180px), 1fr)); gap: 10px; }
.c { background: var(--card); border: 1px solid var(--bd); border-radius: 10px; padding: 10px 12px; min-width: 0; }
.sub, .mono, th { font-size: 11px; color: var(--mut); }
.mono, .num, .tip { font-family: ui-monospace, "Cascadia Mono", Consolas, Menlo, monospace; font-variant-numeric: tabular-nums; margin: 0; }
.bar { height: 7px; background: #1c2638; border-radius: 99px; overflow: hidden; display: flex; margin: 6px 0; }
table { width: 100%; border-collapse: collapse; font-size: 11.8px; }
th, td { padding: 5px 7px; border-bottom: 1px solid #243047b3; text-align: left; }
th { font-weight: 600; white-space: nowrap; }
.num { text-align: right; white-space: nowrap; }
.tip { position: absolute; top: 10px; display: none; pointer-events: none; z-index: 10; white-space: nowrap; background: #0f1622f5;
  border: 1px solid var(--bd); border-radius: 7px; padding: 6px 9px; font-size: 11px; line-height: 1.45; }
</style></head><body>
<header class="top hd">
  <div class="r"><b style="font-size:14px">UsageMonitor</b><span id="srcBadge" class="p">-</span><button id="hookBtn" class="b">Hook: -</button></div>
  <div class="r">
    <div class="r seg" id="winSeg"><button data-w="24h">24h</button><button data-w="7d" class="act">7d</button><button data-w="30d">30d</button>
      <button data-w="all" data-zh="全部" data-en="All">全部</button></div><input id="sinceIn" type="date" title="trackingSince" />
    <button id="sinceSet" class="b" data-zh="设起算" data-en="Apply">设起算</button><button id="sinceClr" class="b" data-zh="清除" data-en="Clear">清除</button>
    <select id="presetSel" title="Preset"><option value="none">Preset: none</option><option value="ultra_5x">Ultra 5x</option>
      <option value="ultra_20x">Ultra 20x</option></select>
    <button id="langBtn" class="b" data-zh="EN" data-en="中文">EN</button><button id="refBtn" class="b" title="Refresh">↻</button></div>
</header>
<div class="hd sub" style="margin:0"><span id="statusTxt">...</span><span id="toastTxt"></span></div>
<section id="heroes" class="g"></section><section class="g" style="--min:310px"><div id="recC" class="c"></div><div id="perC" class="c"></div></section>
<section class="c">
  <div class="hd"><div class="r"><b data-zh="额度剩余趋势" data-en="Quota Remaining Trend">额度剩余趋势</b><span id="chartMeta" class="sub"></span></div>
    <div class="r seg" id="cModeSeg"><button data-m="gem" class="act">Gemini</button><button data-m="all" data-zh="全池" data-en="All">全池</button></div></div>
  <div id="chartLeg" class="r mono" style="margin-bottom:4px"></div>
  <div style="position:relative">
    <svg id="chartSvg" viewBox="0 0 760 195" preserveAspectRatio="none" style="width:100%;height:195px;display:block;cursor:crosshair"></svg>
    <div id="cx" style="position:absolute;top:10px;bottom:22px;width:1px;background:#94a3b8b3;display:none;pointer-events:none"></div>
    <div id="tip" class="tip"></div></div></section>
<section id="modC" class="c"></section><section id="turnC" class="c"></section>
<script>
const $ = id => document.getElementById(id), uiToken = new URLSearchParams(location.search).get('token') || '';
let lang = String(navigator.language || '').toLowerCase().startsWith('zh') ? 'zh' : 'en', win = '7d', cMode = 'gem', lastData = null, reqSeq = 0, tick = 0;
try { lang = ['zh', 'en'].includes(localStorage.getItem('um_v2_lang')) ? localStorage.getItem('um_v2_lang') : lang; } catch (_e) {}
const expanded = new Set(), t = (z, e) => (lang === 'zh' ? z : e), n = (v, d = 0) => (v == null || Number.isNaN(Number(v)) ? d : Number(v));
const f = (v, d = 2) => n(v).toFixed(d), cl = (v, lo = 0, hi = 100) => Math.max(lo, Math.min(hi, n(v))), ts5 = s => esc(String(s || '').slice(5, 16));
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pill = (txt, c) => `<span class="p" style="--c:${c || 'var(--mut)'}">${esc(txt)}</span>`, dot = c => `<span style="color:${c}">●</span> `;
const fmtK = v => (n(v) >= 1e6 ? f(n(v) / 1e6) + 'M' : n(v) >= 1e3 ? f(n(v) / 1e3, 1) + 'k' : '' + Math.round(n(v)));
const fmtCd = iso => {
  const ms = iso ? Date.parse(iso) - Date.now() : NaN, m = Math.floor(ms / 60000);
  return !Number.isFinite(ms) ? '' : ms <= 0 ? '<1m'
    : m >= 1440 ? `${(m / 1440) | 0}d ${((m % 1440) / 60) | 0}h` : `${m >= 60 ? ((m / 60) | 0) + 'h ' : ''}${m % 60}m`;
};
const EN = { 正常: 'OK', 并发重叠: 'Overlap', 转录补录: 'Sync', 跨休眠剔除: 'Sleep', 假重置已剔除: 'Rollback',
  跨周重置: 'Reset', 仅Token: 'Tok only', 跨休眠: 'Sleep', 水位回退: 'Rollback' }, EN_RE = new RegExp(Object.keys(EN).join('|'), 'g');
const loc = s => (lang === 'zh' ? String(s || '-') : String(s || '-').replace(EN_RE, k => EN[k])
  .replace(/子代理波次\((\d+)\)/g, 'Subagents($1)').replace(/混合\((\d+)模型\)/g, 'Mixed($1)'));
const mkTbl = (id, title, sub, hdr, rows) => {
  const cols = hdr.split('|'), th = cols.map(c => (c[0] === '>' ? `<th class="num">${esc(c.slice(1))}</th>` : `<th>${esc(c)}</th>`)).join('');
  const emp = `<tr><td colspan="${cols.length}" class="sub" style="text-align:center;padding:12px">${t('暂无数据', 'No data')}</td></tr>`;
  $(id).innerHTML = `<div class="hd"><b>${esc(title)}</b><span class="sub">${esc(sub || '')}</span></div>`
    + `<div style="overflow-x:auto"><table><thead><tr>${th}</tr></thead><tbody>${rows || emp}</tbody></table></div>`;
};
async function api(path, body) {
  const headers = { 'Content-Type': 'application/json', ...(uiToken ? { 'x-sidecar-token': uiToken } : {}) };
  const res = await fetch(path, { method: 'POST', body: JSON.stringify(body || {}), headers }), data = res.ok ? await res.json() : null;
  if (!res.ok || (path !== '/api/action' && data && data.ok === false)) throw new Error((data && data.error) || ('HTTP ' + res.status));
  return data;
}
function renderHeroes(d) {
  const live = d.live || {}, pools = live.pools || {}, po = live.poolOrder || [];
  if (live.billingMode === 'paygo' && !po.length)
    return ($('heroes').innerHTML = `<div class="c sub" style="grid-column:1/-1;text-align:center">${t('按量计费模式', 'Pay-As-You-Go')}</div>`);
  const nm = { gemini_5h: 'Gemini 5h', gemini_weekly: t('Gemini 周', 'Gemini Weekly'),
    claude_gpt_5h: 'Claude/GPT 5h', claude_gpt_weekly: t('Claude/GPT 周', 'Claude/GPT Weekly') };
  $('heroes').innerHTML = [...new Set([...po, ...Object.keys(nm)])].map(k => {
    const p = pools[k], u = p ? cl(p.used) : 0, r = p ? (p.remaining != null ? cl(p.remaining) : cl(100 - u)) : 0;
    const sib = pools[k === 'gemini_5h' ? 'gemini_weekly' : k === 'claude_gpt_5h' ? 'claude_gpt_weekly' : ''];
    const [bTxt, col] = !p ? [t('离线', 'Offline'), 'var(--mut)'] : p.disabled ? [t('停用', 'Disabled'), 'var(--mut)']
      : r <= 0.1 ? [t('耗尽', 'Exhausted'), '#f87171'] : r < 1 ? [t('极低', 'Critical'), '#f87171']
      : sib && 100 - n(sib.used) < 1 && r > 100 - n(sib.used) ? [t('周限', 'Wk Cap'), '#fbbf24']
      : r < 15 ? [t('较低', 'Low'), '#f87171'] : r < 40 ? [t('偏紧', 'Tight'), '#fbbf24'] : [t('健康', 'Healthy'), 'var(--ok)'];
    const cd = p ? fmtCd(p.resetsAt) : '', rs = (p && p.resetShort) || '';
    const rst = !p ? '-' : cd ? `${cd} ${t('后刷新', 'to reset')}` : (rs && rs !== '-' ? rs : t('未激活', 'Idle'));
    return `<div class="c"><div class="hd"><span class="sub">${esc(nm[k] || (p && p.label) || k)}</span>${pill(bTxt, col)}</div>`
      + `<div class="mono" style="font-size:24px;font-weight:700;margin:4px 0;color:${col}">${p ? f(r, 3) + '%' : '--'}</div>`
      + `<div class="bar">${p ? `<i style="${r > 0 && r < 1.5 ? 'min-width:3px;' : ''}width:${f(r)}%;background:${col}"></i>` : ''}</div>`
      + `<div class="hd mono"><span>${p ? `${t('已用', 'Used')} ${f(u, 3)}%` : '-'}</span><span title="${esc(rs)}">${esc(rst)}</span></div></div>`;
  }).join('');
}
function renderReconcile(d) {
  const rw = (d.reconciliation || {}).week || {}, gem = rw.gemini || {}, lo = d.liveOverlay || {};
  const blocks = [[t('Gemini 周', 'Gemini Weekly'), gem, rw.geminiSince, rw.hasFallbackEst],
    [t('Claude/GPT 周', 'Claude/GPT Weekly'), rw.claude_gpt, rw.claudeGptSince, false]].map(([title, r = {}, since, fb], idx) => {
    const tot = n(r.poolTotal), lv = n(r.localEst), ext = n(r.externalTotal), den = Math.max(tot, lv + ext, 1e-6);
    const bars = [[lv, 'var(--blue)'], [n(r.monIdleOnline), '#fb923c'], [n(r.monOffline), '#c084fc'], [n(r.externalConcurrent), '#f472b6']]
      .map(([v, c]) => `<i style="width:${f(cl((v / den) * 100))}%;background:${c}"></i>`).join('');
    const brk = `(${t('静置', 'Idle')} ${f(r.monIdleOnline)} / ${t('离线', 'Off')} ${f(r.monOffline)} / ${t('并发', 'Conc')} ${f(r.externalConcurrent)})`;
    return `<div style="${idx ? 'border-top:1px solid var(--bd);margin-top:8px;padding-top:8px' : ''}"><div class="hd">`
      + `<span><b>${esc(title)}</b>${since ? ` <span class="sub">(${ts5(since)})</span>` : ''}</span>`
      + `<span class="r">${pill(`${t('本机', 'Local')} ${f(r.localSharePct, 1)}%`, 'var(--blue)')}`
      + `${pill(`${t('外部占比', 'Ext')} ${f(r.externalSharePct, 1)}%`, ext > 0.05 ? '#fb923c' : '')}</span></div>`
      + `<div class="bar">${bars}</div><div class="r mono"><span>${t('全池', 'Pool')} ${f(tot)}%</span>`
      + `<span>${dot('var(--blue)')}${t('本机', 'Local')} ${f(lv)}%${fb ? '*' : ''}</span>`
      + `<span>${dot('#fb923c')}${t('外部', 'Ext')} ${f(ext)}%</span><span>${esc(brk)}</span></div></div>`;
  }).join('');
  const ov = n(lo.estGw) + n(lo.estCw), notes = [n(gem.pendingPreReservation) > 0.05 && `${t('待结预扣', 'Pre-res')} ${f(gem.pendingPreReservation)}%`,
    ov >= 0.001 && `${t('活跃会话', 'In-flight')}(${lo.turns || lo.activeHooks || 0}) +${f(ov)}%`,
    rw.coveragePartial && rw.coverageSinceIso && `${t('监控自', 'Mon since')} ${String(rw.coverageSinceIso).slice(5, 16)}`].filter(Boolean);
  $('recC').innerHTML = `<div class="hd"><b>${t('共享池周对账', 'Weekly Reconciliation')}</b><span class="sub">${ts5(rw.geminiSince)}</span></div>`
    + blocks + (notes.length ? `<div class="sub" style="margin-top:6px">${esc(notes.join(' · '))}</div>` : '');
}
function renderPeriods(d) {
  const ps = d.periods || {}, sLbl = d.trackingSince ? `${t('自 ', 'Since ')}${d.trackingSince}` : t('全部', 'All');
  const rows = [[t('今日', 'Today'), ps.today], [t('当前周', 'This Week'), ps.week], [sLbl, ps.all]].map(([nm, p = {}]) => {
    const tok = n(p.inTok) + n(p.crTok) + n(p.outTok) > 0 ? `${fmtK(p.inTok)}/${fmtK(p.crTok)}/${fmtK(p.outTok)}` : '-';
    const cg = (p.hasFallbackEst ? '*' : '') + (n(p.localEstCg) > 1e-4 ? ' ' + pill(`C/G ${f(p.localEstCg, 1)}%`, '#fbbf24') : '');
    return `<tr><td><b>${esc(nm)}</b></td><td class="num">${n(p.turns)}/${n(p.steps)}</td><td class="num">${esc(tok)}</td>`
      + `<td class="num">${f(p.localEst)}%${cg}</td><td class="num">${f(p.active)}%</td><td class="num">${f(p.span)}%</td></tr>`;
  }).join('');
  mkTbl('perC', t('周期统计', 'Period Summary'), sLbl,
    t('周期|>轮/步|>In/Cache/Out|>本机理论|>对话实测|>全池总增', 'Period|>Turns/Steps|>In/Cache/Out|>Local Est|>Turn Obs|>Pool Span'), rows);
}
function renderChart(d, mode) {
  if (mode) cMode = mode;
  const mon = d.monitor || {}, raw = Array.isArray(mon.series) ? mon.series : [], svg = $('chartSvg'), tip = $('tip'), cx = $('cx');
  tip.style.display = cx.style.display = 'none';
  svg.onmousemove = null;
  $('chartMeta').textContent = `${raw.length} pts · Δ ${n(mon.changeCountWin)} · ↩ ${n(mon.rollbackCountWin)}`
    + (n(mon.excursionTicksWin) ? ` · ${t('降级隔离', 'Outage')} ${mon.excursionTicksWin}` : '');
  $('chartLeg').innerHTML = `<span>${dot('var(--blue)')}${t('Gemini 周', 'Gemini Weekly')}</span><span>${dot('var(--ok)')}Gemini 5h</span>`
    + (cMode === 'all' ? `<span>${dot('#f472b6')}Claude/GPT</span>` : '');
  if (raw.length < 2) return (svg.innerHTML = `<text x="380" y="100" text-anchor="middle" fill="#8b9ab5" font-size="12">${t('暂无数据', 'No points')}</text>`);
  const rem = v => cl(100 - n(v)), t0 = n(raw[0].ts), t1 = Math.max(t0 + 60, n(raw[raw.length - 1].ts));
  const lo = Math.min(...raw.filter(p => !p.excursion).map(p => Math.min(rem(p.gw), rem(p.g5), cMode === 'all' ? rem(p.cw) : 100)), 100);
  const yMin = lo >= 50 ? Math.max(0, Math.floor((lo - 5) / 10) * 10) : 0, ySpan = Math.max(10, 100 - yMin);
  const xOf = ts => 38 + ((n(ts) - t0) / (t1 - t0)) * 712, yOf = v => 173 - ((cl(v, yMin, 100) - yMin) / ySpan) * 163;
  const segsOf = k => raw.reduce((a, p, i) => {
    if (p.excursion || (i > 0 && (p.offlineGap || (k === 'gw' && p.resetGw)))) a.push([]);
    if (!p.excursion) a[a.length - 1].push([f(xOf(p.ts), 1), f(yOf(rem(p[k])), 1)]);
    return a;
  }, [[]]).filter(s => s.length);
  const toD = segs => segs.map(s => 'M' + s.join(' L')).join(' ');
  const gwS = segsOf('gw'), gwF = gwS.filter(s => s.length > 1).map(s => `M${s[0][0]},173 L${s.join(' L')} L${s[s.length - 1][0]},173 Z`).join(' ');
  const grid = [0, 1, 2, 3, 4].map(i => {
    const v = yMin + (ySpan * i) / 4, y = yOf(v), p = raw[Math.round(((raw.length - 1) * i) / 4)];
    return `<line x1="38" y1="${f(y, 1)}" x2="750" y2="${f(y, 1)}" stroke="#243047" stroke-dasharray="${i ? '2,3' : ''}"/>`
      + `<text x="33" y="${f(y + 3, 1)}" text-anchor="end">${Math.round(v)}%</text>`
      + `<text x="${f(xOf(p.ts), 1)}" y="190" text-anchor="${i ? (i === 4 ? 'end' : 'middle') : 'start'}">${ts5(p.iso)}</text>`;
  }).join('');
  const bg = raw.slice(1).map((p, i) => {
    const x1 = xOf(raw[i].ts), x2 = xOf(p.ts), col = p.excursion ? '#fbbf2429' : (p.offlineGap ? '#c084fc24' : '');
    return (col ? `<rect x="${f(x1, 1)}" y="10" width="${f(Math.max(1.5, x2 - x1), 1)}" height="163" fill="${col}"/>` : '')
      + (p.resetGw ? `<line x1="${f(x2, 1)}" y1="10" x2="${f(x2, 1)}" y2="173" stroke="#f87171" stroke-dasharray="3,3"/>` : '');
  }).join('');
  svg.innerHTML = `<g fill="#8b9ab5" font-size="10">${grid}</g>${bg}<path d="${gwF}" fill="#38bdf824"/><g fill="none">`
    + `<path d="${toD(segsOf('g5'))}" stroke="#34d399" stroke-width="1.4" stroke-dasharray="3,2"/><path d="${toD(gwS)}" stroke="#38bdf8" stroke-width="2"/>`
    + (cMode === 'all' ? `<path d="${toD(segsOf('cw'))}" stroke="#f472b6" stroke-width="1.5"/>` : '') + '</g>';
  svg.onmousemove = e => {
    const rect = svg.getBoundingClientRect(), rx = e.clientX - rect.left;
    const tgt = t0 + cl(((rx / Math.max(1, rect.width)) * 760 - 38) / 712, 0, 1) * (t1 - t0);
    const p = raw.reduce((a, b) => (Math.abs(n(b.ts) - tgt) < Math.abs(n(a.ts) - tgt) ? b : a));
    cx.style.left = f((xOf(p.ts) / 760) * rect.width, 1) + 'px';
    cx.style.display = tip.style.display = 'block';
    const tg = [p.excursion && t('降级隔离', 'Outage'), p.offlineGap && t('离线', 'Off'), p.idle && t('静置', 'Idle'), p.resetGw && t('重置', 'Reset')].filter(Boolean);
    tip.innerHTML = `<div><b>${esc(p.iso)}</b>${tg.length ? ' · ' + esc(tg.join('/')) : ''}</div>`
      + `<div style="color:var(--blue)">${t('Gem 周剩', 'Gem Wk')}: ${f(rem(p.gw))}%</div><div style="color:var(--ok)">Gem 5h: ${f(rem(p.g5))}%</div>`
      + (cMode === 'all' ? `<div style="color:#f472b6">C/G Wk: ${f(rem(p.cw))}%</div>` : '');
    tip.style.left = Math.min(rect.width - 175, Math.max(8, rx + 12)) + 'px';
  };
  svg.onmouseleave = () => (tip.style.display = cx.style.display = 'none');
}
function renderModels(d) {
  const rows = (Array.isArray(d.models) ? d.models : []).map(m => {
    const is3p = m.pool === 'claude_gpt', hit = m.hitPct != null ? ` (${f(m.hitPct, 1)}%)` : '', w = cl(m.sharePct);
    const tag = m.rateKind === 'preset' ? pill(t('预设', 'preset'), '#fbbf24') : (m.estimated ? pill(t('估', 'est')) : pill(`n=${n(m.samples)}`, 'var(--ok)'));
    const rate = m.rateWeekly != null ? `${f(m.rateWeekly, 4)}% ${tag}` : `<span class="sub">${t('待校准', 'Pending')}</span>`;
    const est = m.estGw != null ? `${f(m.estGw)}%${m.estimated ? '*' : ''}` : '-', bc = is3p ? '#f472b6' : 'var(--blue)';
    return `<tr><td>${pill(is3p ? 'C/G' : 'Gem', is3p ? '#fbbf24' : 'var(--blue)')} ${esc(m.model)}</td>`
      + `<td class="num">${n(m.turns)}/${n(m.steps)}</td><td class="num">${esc(`${fmtK(m.inTok)} / ${fmtK(m.crTok)}${hit} / ${fmtK(m.outTok)}`)}</td>`
      + `<td class="num">${rate}</td><td class="num"><div>${esc(est)} <span class="sub">(${f(w, 1)}%)</span></div>`
      + `<div class="bar" style="height:4px;margin:3px 0 0"><i style="width:${f(w, 1)}%;background:${bc}"></i></div></td></tr>`;
  }).join('');
  mkTbl('modC', t('模型单价校准', 'Model Calibration'), d.cacheFilterVersion ? `Cache Hit: v${d.cacheFilterVersion}+` : '',
    t('模型|>轮/步|>In / Cache(命中率) / Out|>校准单价 (%/1M等效)|>本机理论', 'Model|>Turns/Steps|>In / Cache(Hit) / Out|>Rate (%/1M Eq)|>Local Est'), rows);
}
function renderTurns(d) {
  const sub = t('子代理波次已折叠', 'Subagent waves folded') + (n(d.missingTokens) > 0 ? ` · ${d.missingTokens} no-tok` : '');
  const rowHtml = (r, idx, isSub) => {
    const st = String(r.status || ''), hasCh = !isSub && Array.isArray(r.children) && r.children.length > 0;
    const canExp = !isSub && (hasCh || (Array.isArray(r.modelsFull) && r.modelsFull.length > 1));
    const col = r.contaminated ? '#fbbf24' : (st.includes('波次') || hasCh ? '#c084fc' : st === '正常' ? 'var(--ok)' : 'var(--blue)');
    const tipM = Array.isArray(r.modelsFull) && r.modelsFull.length ? r.modelsFull.join(' + ') : (r.fullModel || r.model || '');
    const sty = isSub ? 'background:#c084fc10' : `${r.contaminated ? 'background:#fbbf2410;' : ''}${canExp ? 'cursor:pointer' : ''}`;
    const out = `<tr class="${isSub ? 'sub' : ''}" style="${sty}" data-exp="${canExp ? idx : ''}">`
      + `<td class="num" style="text-align:left">${isSub ? '↳ ' : ''}${ts5(r.endIso)}</td><td>${esc(String(r.workspace || '-').slice(0, 14))}</td>`
      + `<td title="${esc(tipM)}">${canExp ? (expanded.has(idx) ? '▾ ' : '▸ ') : ''}${esc(r.model || '-')}</td>`
      + `<td class="num">${n(r.steps)}</td><td class="num">${esc(r.tokens || '-')}</td>`
      + `<td class="num">${esc(r.est || '-')} <span class="sub">/ ${esc(loc(r.obs))}</span></td>`
      + `<td>${isSub ? esc(loc(st)) : pill(loc(st || '正常'), col)}</td></tr>`;
    return (!canExp || !expanded.has(idx)) ? out
      : out + (hasCh ? r.children.map(c => rowHtml(c, -1, 1)).join('') : `<tr class="sub"><td colspan="7">${esc(tipM)}</td></tr>`);
  };
  mkTbl('turnC', t('最近对话明细', 'Recent Turns'), sub,
    t('时间|项目|模型|>步数|>Token|>理论 / 实测|状态', 'Time|Project|Model|>Steps|>Token|>Est / Obs|Status'),
    (Array.isArray(d.recentTurns) ? d.recentTurns : []).map((r, i) => rowHtml(r, i, false)).join(''));
}
function renderAll() {
  document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
  document.querySelectorAll('[data-zh]').forEach(el => (el.textContent = t(el.dataset.zh, el.dataset.en)));
  if (!lastData) return;
  const d = lastData, live = d.live || {}, on = Boolean(live.source && live.source !== 'offline');
  const lc = on ? 'var(--ok)' : '#f87171', diag = d.diagnostics || {}, gr = (diag.geminiRatio || {}).ratio;
  $('srcBadge').style.setProperty('--c', lc);
  $('srcBadge').innerHTML = `${dot(lc)}${esc(on ? `${t('在线', 'Online')} · ${live.source} ${n(live.ms)}ms` : t('离线', 'Offline'))}`;
  $('hookBtn').style.borderColor = d.hookEnabled ? 'var(--ok)' : '#f87171';
  $('hookBtn').textContent = d.hookEnabled ? t('Hook 开', 'Hook ON') : t('Hook 关', 'Hook OFF');
  $('presetSel').value = d.ratePreset || 'none';
  if (document.activeElement !== $('sinceIn')) $('sinceIn').value = d.trackingSince || '';
  $('statusTxt').textContent = [`${t('更新于', 'Updated')} ${d.generatedAt || '-'}`,
    gr && `5h:Wk ${f(gr, 1)}:1`, n(diag.falseResetCount) > 0 && `FR ${diag.falseResetCount}`].filter(Boolean).join(' · ');
  [renderHeroes, renderReconcile, renderPeriods, renderChart, renderModels, renderTurns].forEach(fn => fn(d));
}
async function refresh(nextWin) {
  if (typeof nextWin === 'string') win = nextWin;
  const seq = ++reqSeq;
  $('refBtn').disabled = true;
  try {
    const d = await api('/api/dashboard', { window: win, recent: 25 });
    if (seq !== reqSeq) return;
    lastData = d;
    expanded.clear();
    renderAll();
  } catch (err) { if (seq === reqSeq) $('statusTxt').innerHTML = `<span style="color:#f87171">${esc(t('请求失败: ', 'Failed: ') + err.message)}</span>`; }
  finally { if (seq === reqSeq) $('refBtn').disabled = false; }
}
async function doAction(action, extra) {
  $('toastTxt').textContent = t('处理中...', 'Working...');
  try {
    const res = await api('/api/action', { action, lang: lang === 'zh' ? 'zh-CN' : 'en', ...(extra || {}) });
    $('toastTxt').textContent = res.message || (res.ok ? 'OK' : (res.error || 'Error'));
    await refresh();
  } catch (err) { $('toastTxt').innerHTML = `<span style="color:#f87171">${esc(t('操作失败: ', 'Failed: ') + err.message)}</span>`; }
}
const bindSeg = (id, attr, cb) => ($(id).onclick = e => {
  const b = e.target.closest(`button[data-${attr}]`);
  if (b) $(id).querySelectorAll('button').forEach(x => x.classList.toggle('act', x === b));
  if (b) cb(b.dataset[attr]);
});
bindSeg('winSeg', 'w', refresh);
bindSeg('cModeSeg', 'm', v => lastData && renderChart(lastData, v));
$('turnC').onclick = e => {
  const tr = e.target.closest('tr[data-exp]'), i = tr && tr.dataset.exp ? Number(tr.dataset.exp) : -1;
  if (i < 0 || !lastData) return;
  expanded.has(i) ? expanded.delete(i) : expanded.add(i);
  renderTurns(lastData);
};
$('sinceSet').onclick = () => doAction('set_tracking_since', { since: ($('sinceIn').value || '').trim() });
$('sinceClr').onclick = () => doAction('set_tracking_since', { since: ($('sinceIn').value = '') });
$('presetSel').onchange = e => doAction('set_preset', { preset: e.target.value || 'none' });
$('hookBtn').onclick = () => doAction('toggle_hook');
$('refBtn').onclick = refresh;
$('langBtn').onclick = () => {
  lang = lang === 'zh' ? 'en' : 'zh';
  try { localStorage.setItem('um_v2_lang', lang); } catch (_e) {}
  renderAll();
};
renderAll();
refresh();
setInterval(() => !document.hidden && (++tick % 2 === 0 ? refresh() : lastData && renderHeroes(lastData)), 15000);
</script></body></html>"""
