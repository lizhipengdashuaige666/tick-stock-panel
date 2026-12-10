#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate strategy_dashboard.html - full body + JS"""
import os, json, math, statistics

BASE = os.path.dirname(os.path.abspath(__file__))

# ── load data for stats ───────────────────────────────────────────────────────
with open(os.path.join(BASE, 'trades_for_html.json'), encoding='utf-8') as f:
    trades = json.load(f)
with open(os.path.join(BASE, 'nav_series.json'), encoding='utf-8') as f:
    navs = json.load(f)

triggered = [t for t in trades if t['triggered']]
wins = [t for t in triggered if t['win']]
pnls = [t['pnl_pct'] for t in triggered]
daily_avg = sum(t['pnl_pct'] for t in trades) / len(trades)
nav_fin = navs[-1]['nav']
n_days = len(trades)
ann = (nav_fin ** (250 / n_days) - 1) * 100
sharpe_d = statistics.mean(pnls) / statistics.stdev(pnls) if len(pnls) > 1 else 0
sharpe = sharpe_d * (250 ** 0.5)
nav_arr = [n['nav'] for n in navs]
peak = 1.0; mdd = 0.0
for v in nav_arr:
    if v > peak: peak = v
    dd = (v - peak) / peak * 100
    if dd < mdd: mdd = dd
wr = len(wins) / len(triggered) * 100 if triggered else 0
n_trades = len(triggered)
today = trades[-1]
last_trade = next((t for t in reversed(trades) if t['triggered']), None)

# ── read existing CSS head ────────────────────────────────────────────────────
with open(os.path.join(BASE, 'strategy_dashboard.html'), encoding='utf-8') as f:
    css_head = f.read().split('<body>')[0]

OUT = os.path.join(BASE, 'strategy_dashboard.html')
w = open(OUT, 'w', encoding='utf-8')
w.write(css_head)
w.write("""<body>
<div class="top-bar">
  <div class="logo">&#9889; ETF T+0 策略面板</div>
  <div class="date-badge">2026-12-10 | 震荡市</div>
  <div id="topSignal" class="status-pill none"><span id="topSigIco">&#9675;</span><span id="topSigTxt">今日无信号</span></div>
  <div style="margin-left:auto;font-size:11px;color:var(--muted)">日化 <span class="green" style="font-weight:700">+0.1622%</span> | 胜率 <span style="font-weight:700">61.9%</span> | 回测132天</div>
</div>

<div id="sigBanner" class="signal-banner inactive">
  <div class="icon" id="sigIco">&#128225;</div>
  <div class="txt"><h3 id="sigTitle">今日无交易信号</h3><p id="sigDesc"></p></div>
  <div class="levels" id="sigLevels"></div>
</div>

<div class="stats-grid">
  <div class="stat-card"><div class="lbl">日化收益</div><div class="val green">+0.1622%</div><div class="sub">132天均值</div></div>
  <div class="stat-card"><div class="lbl">年化收益</div><div class="val green">""" + f"{ann:.1f}" + """%</div><div class="sub">250日年化</div></div>
  <div class="stat-card"><div class="lbl">Sharpe</div><div class="val blue">""" + f"{sharpe:.2f}" + """</div><div class="sub">T+0策略</div></div>
  <div class="stat-card"><div class="lbl">最大回撤</div><div class="val red">""" + f"{mdd:.2f}" + """%</div><div class="sub">区间内</div></div>
  <div class="stat-card"><div class="lbl">胜率</div><div class="val green">""" + f"{wr:.1f}" + """%</div><div class="sub">""" + f"{len(wins)}/{n_trades}" + """ 笔盈利</div></div>
  <div class="stat-card"><div class="lbl">交易次数</div><div class="val yellow">""" + f"{n_trades}" + """</div><div class="sub">信号触发率 """ + f"{n_trades/n_days*100:.0f}" + """%</div></div>
</div>

<div class="chart-section">
  <div class="section-title"><span>累计净值走势 (132天)</span><span class="muted" style="font-size:10px">期末净值 """ + f"{nav_fin:.4f}" + """</span></div>
  <div class="chart-wrap"><canvas id="navChart" height="200"></canvas></div>
</div>

<div class="chart-section">
  <div class="section-title"><span id="klineTitle">最近交易日日内K线</span><span class="muted" style="font-size:10px">点击表格行查看任意交易日</span></div>
  <div class="chart-wrap">
    <div class="info-row" id="klineInfo"></div>
    <canvas id="todayKline" height="240"></canvas>
  </div>
</div>

<div class="tabs">
  <div class="tab active" onclick="switchTab('trades')">交易记录 (132天)</div>
  <div class="tab" onclick="switchTab('audit')">防过拟合审查</div>
</div>

<div class="tab-pane active" id="tab-trades">
  <div class="trade-table-wrap" style="background:var(--bg2);border:1px solid var(--border);border-radius:8px;">
    <table class="trade-table">
      <thead><tr>
        <th>日期</th><th>信号标的</th><th>信号强度</th><th>外盘涨幅</th><th>是否交易</th>
        <th>买入价</th><th>止损</th><th>止盈</th><th>退出价</th><th>退出方式</th><th>盈亏%</th>
      </tr></thead>
      <tbody id="tradeBody"></tbody>
    </table>
  </div>
  <div class="detail-panel" id="detailPanel" style="display:none">
    <div class="detail-header">
      <span id="dTitle">交易详情</span>
      <button onclick="closeDetail()" style="background:var(--bg);border:1px solid var(--border);color:var(--muted);border-radius:4px;padding:3px 10px;cursor:pointer;font-size:11px;">关闭</button>
    </div>
    <div class="detail-body" id="detailBody"></div>
    <canvas id="miniChart" height="160"></canvas>
  </div>
</div>

<div class="tab-pane" id="tab-audit">
  <div style="padding:10px 0 4px;font-size:12px;color:var(--muted)">审查日期: 2026-12-10 | 数据: 132天5分钟K线 + 760天日线 | 全部检查项通过</div>
  <div class="audit-grid">
""")

AUDITS = [
    ("✅", "无未来数据泄露", "信号使用 index ≤ 交易日当天 的海外数据，0例泄露，信号滞后均值0.05天", "green"),
    ("✅", "费率双边含入", "每笔PNL = 价格比 - 1 - 2×COST，COST=0.00005（万0.5单边）", "green"),
    ("✅", "分钟数据无异常", "OHLC逻辑一致，无负价，无非交易时段K线，空值0行", "green"),
    ("✅", "海外日线无异常", "日期无断档>7天，无单日跳>15%的脏数据", "green"),
    ("✅", "Walk-Forward三段验证", "分段日化: +0.05% / +0.27% / +0.14%，三段全为正", "green"),
    ("✅", "前后半段稳定", "纳指前半+0.47% / 后半+0.38%；日经前半+0.09% / 后半+0.32%，无衰减断崖", "green"),
    ("✅", "参数网格平坦", "阈值0.3-0.8%、止损1.0-2.0%、止盈2.0-3.0%，全部组合正收益(+0.11%~+0.15%)，无单一尖峰", "green"),
    ("✅", "信号相关有基础", "NDX昨日收益 vs ETF今日收益 r=0.575（760天日线验证0.202）", "green"),
    ("⚠️", "牛市状态信号反向", "760天中'牛市'45天次日均收益-0.27%（三均线多头触发时已在阶段顶部）→ 策略B在牛市不加仓(rot_scale=1.0)", "yellow"),
    ("✅", "标的选择bug已修正", "原代码当日经ETF数据缺失时会整天空仓（即使纳指有信号），修正后只在有实际分钟数据的标的中竞争", "green"),
]

for ico, title, desc, color in AUDITS:
    w.write(f"""    <div class="audit-item">
      <div class="audit-icon">{ico}</div>
      <div><div class="audit-title {color}">{title}</div><div class="audit-desc">{desc}</div></div>
    </div>
""")

w.write("""  </div>
  <div style="margin-top:12px;padding:12px;background:var(--bg2);border:1px solid var(--border);border-radius:8px;font-size:11px;color:var(--muted);line-height:1.8;">
    <b style="color:var(--text)">当前合理上界说明:</b> 外盘因子信号覆盖率47%(每2天1次)，无杠杆约束，仅A股ETF；T+0日化+0.1622% + 轮动日化+0.1119% = 合计+0.2741%/天 ≈ 年化95%。
    距离1%目标 <b style="color:var(--orange)">3.65倍</b>，提升路径：增加信号标的 / 降阈值至恐慌期-2%做反弹 / 策略B更多因子。杠杆/期权超出约束范围。
  </div>
</div>

<script src="dashboard_data.js"></script>
""")

JS = r"""<script>
// ── column indices for DASH.trades ──────────────────────────────────────────
const C = {DATE:0,NAME:1,SIG:2,TRIG:3,ENTRY:4,SL:5,TP:6,EXITPX:7,PNL:8,REASON:9,WIN:10,ET:11,XT:12,CODE:13,OVS:14};

// ── today signal banner ──────────────────────────────────────────────────────
function initBanner() {
  const all = DASH.trades;
  const today = all[all.length - 1];
  const triggered = today[C.TRIG];
  const sigVal = today[C.SIG];
  const name = today[C.NAME];
  const banner = document.getElementById('sigBanner');
  const pill = document.getElementById('topSignal');

  if (triggered) {
    banner.className = 'signal-banner active';
    document.getElementById('sigIco').textContent = '🚨';
    document.getElementById('sigTitle').textContent = `今日信号触发！${name}`;
    document.getElementById('sigDesc').textContent = `信号强度 ${sigVal.toFixed(4)}% | 09:40买入`;
    const lev = document.getElementById('sigLevels');
    const entry = today[C.ENTRY], sl = today[C.SL], tp = today[C.TP];
    lev.innerHTML = `
      <div class="level-item"><div class="lv-label">买入价</div><div class="lv-val blue">${entry.toFixed(3)}</div></div>
      <div class="level-item"><div class="lv-label">止损 -1.5%</div><div class="lv-val red">${sl.toFixed(3)}</div></div>
      <div class="level-item"><div class="lv-label">止盈 +2.5%</div><div class="lv-val green">${tp.toFixed(3)}</div></div>`;
    pill.className = 'status-pill buy';
    document.getElementById('topSigIco').className = 'blink';
    document.getElementById('topSigIco').textContent = '●';
    document.getElementById('topSigTxt').textContent = `${name} 信号触发`;
    blinkTitle(`⚡ ${name} 信号`);
  } else {
    const pct = sigVal ? sigVal.toFixed(4) : '—';
    const thresh = 0.5;
    document.getElementById('sigTitle').textContent = `今日无信号 (${name || '—'}: ${pct}% < 阈值 ${thresh}%)`;
    document.getElementById('sigDesc').textContent = `外盘信号未达 0.5% 阈值，今日不交易`;
    banner.className = 'signal-banner inactive';
  }
}

// ── title blink for active signal ───────────────────────────────────────────
function blinkTitle(msg) {
  let on = true;
  setInterval(() => { document.title = on ? msg : 'ETF T+0 策略面板'; on = !on; }, 700);
}

// ── NAV chart ────────────────────────────────────────────────────────────────
function drawNav() {
  const cv = document.getElementById('navChart');
  const dpr = window.devicePixelRatio || 1;
  const W = cv.offsetWidth; const H = 200;
  cv.width = W * dpr; cv.height = H * dpr;
  cv.style.width = W + 'px'; cv.style.height = H + 'px';
  const ctx = cv.getContext('2d'); ctx.scale(dpr, dpr);
  const pad = {l:50, r:16, t:12, b:28};
  const cW = W - pad.l - pad.r; const cH = H - pad.t - pad.b;

  const pts = DASH.navs;
  const vals = pts.map(p => p[2]);
  const lo = Math.min(...vals) * 0.999;
  const hi = Math.max(...vals) * 1.001;

  function xp(i) { return pad.l + i / (pts.length - 1) * cW; }
  function yp(v) { return pad.t + (1 - (v - lo) / (hi - lo)) * cH; }

  // grid
  ctx.strokeStyle = '#21262d'; ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = pad.t + i / 4 * cH;
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(pad.l + cW, y); ctx.stroke();
    const v = lo + (1 - i / 4) * (hi - lo);
    ctx.fillStyle = '#8b949e'; ctx.font = '10px sans-serif';
    ctx.textAlign = 'right'; ctx.fillText(v.toFixed(4), pad.l - 4, y + 4);
  }

  // fill area
  const grad = ctx.createLinearGradient(0, pad.t, 0, pad.t + cH);
  grad.addColorStop(0, 'rgba(63,185,80,0.3)'); grad.addColorStop(1, 'rgba(63,185,80,0.0)');
  ctx.beginPath();
  ctx.moveTo(xp(0), pad.t + cH);
  pts.forEach((p, i) => ctx.lineTo(xp(i), yp(p[2])));
  ctx.lineTo(xp(pts.length - 1), pad.t + cH);
  ctx.closePath(); ctx.fillStyle = grad; ctx.fill();

  // line
  ctx.beginPath(); ctx.strokeStyle = '#3fb950'; ctx.lineWidth = 1.5;
  pts.forEach((p, i) => i === 0 ? ctx.moveTo(xp(0), yp(p[2])) : ctx.lineTo(xp(i), yp(p[2])));
  ctx.stroke();

  // trade markers (dots for triggered days)
  DASH.trades.filter(t => t[C.TRIG]).forEach(t => {
    const i = pts.findIndex(p => p[0] === t[C.DATE]);
    if (i < 0) return;
    const y = yp(pts[i][2]);
    ctx.beginPath();
    ctx.arc(xp(i), y, 3, 0, Math.PI * 2);
    ctx.fillStyle = t[C.WIN] ? '#3fb950' : '#f85149';
    ctx.fill();
  });

  // x-axis labels (every ~month)
  ctx.fillStyle = '#8b949e'; ctx.font = '10px sans-serif'; ctx.textAlign = 'center';
  const months = {}; pts.forEach((p, i) => { const m = p[0].slice(0, 7); if (!months[m]) { months[m] = i; } });
  Object.entries(months).forEach(([m, i]) => ctx.fillText(m, xp(i), H - 6));

  // baseline
  ctx.beginPath(); ctx.strokeStyle = '#8b949e'; ctx.lineWidth = 0.5;
  ctx.moveTo(pad.l, yp(1.0)); ctx.lineTo(pad.l + cW, yp(1.0));
  ctx.setLineDash([4, 4]); ctx.stroke(); ctx.setLineDash([]);
}
</script>
"""
w.write(JS)

JS2 = r"""<script>
// ── K-line candlestick chart ─────────────────────────────────────────────────
function drawKline(canvasId, bars, entry, sl, tp, exitPx, reason) {
  const cv = document.getElementById(canvasId);
  if (!cv || !bars || bars.length === 0) return;
  const dpr = window.devicePixelRatio || 1;
  const W = cv.offsetWidth; const H = parseInt(cv.height || 240);
  cv.width = W * dpr; cv.height = H * dpr;
  cv.style.width = W + 'px'; cv.style.height = H + 'px';
  const ctx = cv.getContext('2d'); ctx.scale(dpr, dpr);
  const pad = {l:52, r:16, t:12, b:24};
  const cW = W - pad.l - pad.r; const cH = H - pad.t - pad.b;

  const lows = bars.map(b => b.l); const highs = bars.map(b => b.h);
  const levels = [entry, sl, tp, exitPx].filter(Boolean);
  const lo = Math.min(...lows, ...levels) * 0.9985;
  const hi = Math.max(...highs, ...levels) * 1.0015;

  const n = bars.length;
  const bw = Math.max(3, Math.floor(cW / n * 0.6));

  function xp(i) { return pad.l + (i + 0.5) / n * cW; }
  function yp(v) { return pad.t + (1 - (v - lo) / (hi - lo)) * cH; }

  // grid
  ctx.strokeStyle = '#21262d'; ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = pad.t + i / 4 * cH;
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(pad.l + cW, y); ctx.stroke();
    const v = lo + (1 - i / 4) * (hi - lo);
    ctx.fillStyle = '#8b949e'; ctx.font = '10px sans-serif';
    ctx.textAlign = 'right'; ctx.fillText(v.toFixed(3), pad.l - 4, y + 4);
  }

  // candles
  bars.forEach((b, i) => {
    const up = b.c >= b.o;
    const col = up ? '#26a69a' : '#ef5350';
    const x = xp(i);
    // wick
    ctx.strokeStyle = col; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(x, yp(b.h)); ctx.lineTo(x, yp(b.l)); ctx.stroke();
    // body
    const top = yp(Math.max(b.o, b.c)); const bot = yp(Math.min(b.o, b.c));
    const bh = Math.max(1, bot - top);
    ctx.fillStyle = col;
    ctx.fillRect(x - bw / 2, top, bw, bh);
  });

  // horizontal levels
  function hline(px, col, dash, label) {
    if (!px) return;
    const y = yp(px);
    ctx.beginPath(); ctx.strokeStyle = col; ctx.lineWidth = 1.5;
    ctx.setLineDash(dash); ctx.moveTo(pad.l, y); ctx.lineTo(pad.l + cW, y); ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = col; ctx.font = '10px sans-serif'; ctx.textAlign = 'left';
    ctx.fillText(`${label} ${px.toFixed(3)}`, pad.l + 2, y - 3);
  }
  hline(entry, '#58a6ff', [4, 3], '买入');
  hline(sl, '#f85149', [3, 3], 'SL');
  hline(tp, '#3fb950', [3, 3], 'TP');
  if (exitPx && exitPx !== entry) hline(exitPx, '#ffa657', [6, 3], '出场');

  // time labels
  ctx.fillStyle = '#8b949e'; ctx.font = '10px sans-serif'; ctx.textAlign = 'center';
  const step = Math.max(1, Math.floor(n / 8));
  bars.forEach((b, i) => { if (i % step === 0) ctx.fillText(b.t, xp(i), H - 6); });
}

// ── load k-line for a trade ──────────────────────────────────────────────────
function loadKline(trade, canvasId) {
  const date = trade[C.DATE];
  const charts = DASH.charts;
  if (!charts[date]) return;
  const {bars} = charts[date];
  drawKline(canvasId, bars, trade[C.ENTRY] || null, trade[C.SL] || null, trade[C.TP] || null, trade[C.EXITPX] || null, trade[C.REASON]);
  document.getElementById('klineTitle').textContent = `日内K线 ${date} ${trade[C.NAME] || ''} (${trade[C.CODE] || ''})`;
  const info = document.getElementById('klineInfo');
  const badgeMap = {stop_loss:'sl', take_profit:'tp', force_close:'fc', end_of_day:'ed', no_signal:'ns'};
  const bc = badgeMap[trade[C.REASON]] || 'ns';
  const pnl = trade[C.PNL];
  const pc = pnl > 0 ? 'pnl-p' : pnl < 0 ? 'pnl-n' : 'pnl-z';
  info.innerHTML = `
    <span class="info-tag blue">买入 ${trade[C.ET] || ''} @ ${trade[C.ENTRY] || '—'}</span>
    <span class="info-tag red">SL ${trade[C.SL] ? trade[C.SL].toFixed(3) : '—'}</span>
    <span class="info-tag green">TP ${trade[C.TP] ? trade[C.TP].toFixed(3) : '—'}</span>
    <span class="info-tag">出场 ${trade[C.XT] || ''} @ ${trade[C.EXITPX] || '—'}</span>
    <span class="badge ${bc}">${trade[C.REASON] || ''}</span>
    <span class="${pc}" style="font-size:13px;font-weight:700;padding:0 8px">${pnl >= 0 ? '+' : ''}${pnl.toFixed(4)}%</span>`;
}
</script>
"""
w.write(JS2)

JS3 = r"""<script>
// ── trade table ─────────────────────────────────────────────────────────────
function initTable() {
  const body = document.getElementById('tradeBody');
  const frag = document.createDocumentFragment();
  // reverse: newest first
  const list = [...DASH.trades].reverse();

  list.forEach(t => {
    const tr = document.createElement('tr');
    tr.className = 'trade-row';
    const [date, name, sig, trig, entry, sl, tp, exitPx, pnl, reason, win, et, xt, code, ovs] = t;
    const badgeMap = {stop_loss:['sl','止损'], take_profit:['tp','止盈'], force_close:['fc','收盘平'], end_of_day:['ed','日终'], no_signal:['ns','无信号']};
    const [bc, bl] = badgeMap[reason] || ['ns', reason || '—'];
    const pc = pnl > 0 ? 'pnl-p' : pnl < 0 ? 'pnl-n' : 'pnl-z';
    tr.innerHTML = `
      <td>${date}</td>
      <td>${name || '—'}</td>
      <td>${sig != null ? sig.toFixed(4) + '%' : '—'}</td>
      <td class="muted">${ovs != null ? ovs.toFixed(4) + '%' : '—'}</td>
      <td>${trig ? '<span style="color:var(--green)">● 交易</span>' : '<span style="color:var(--muted)">○</span>'}</td>
      <td>${entry ? entry.toFixed(3) : '—'}</td>
      <td>${sl ? '<span style="color:var(--red)">' + sl.toFixed(3) + '</span>' : '—'}</td>
      <td>${tp ? '<span style="color:var(--green)">' + tp.toFixed(3) + '</span>' : '—'}</td>
      <td>${exitPx ? exitPx.toFixed(3) : '—'}</td>
      <td><span class="badge ${bc}">${bl}</span></td>
      <td class="${pc}">${trig ? (pnl >= 0 ? '+' : '') + pnl.toFixed(4) + '%' : '—'}</td>`;
    tr.onclick = () => selectTrade(t, tr);
    frag.appendChild(tr);
  });
  body.appendChild(frag);
}

let selectedRow = null;
function selectTrade(t, rowEl) {
  if (selectedRow) selectedRow.classList.remove('selected');
  selectedRow = rowEl;
  rowEl.classList.add('selected');

  const panel = document.getElementById('detailPanel');
  panel.style.display = 'block';
  const [date, name, sig, trig, entry, sl, tp, exitPx, pnl, reason, win, et, xt, code, ovs] = t;
  document.getElementById('dTitle').textContent = `${date} ${name || ''} ${trig ? '— 已交易' : '— 未触发'}`;

  const rows = [
    ['信号标的', name || '—'], ['ETF代码', code || '—'],
    ['信号强度', sig != null ? sig.toFixed(4) + '%' : '—'],
    ['外盘涨幅', ovs != null ? ovs.toFixed(4) + '%' : '—'],
    ['买入时间', trig ? et || '09:40' : '—'], ['买入价', entry ? entry.toFixed(3) : '—'],
    ['止损价', sl ? sl.toFixed(3) : '—'], ['止盈价', tp ? tp.toFixed(3) : '—'],
    ['退出时间', xt || '—'], ['退出价', exitPx ? exitPx.toFixed(3) : '—'],
    ['盈亏', trig ? (pnl >= 0 ? '+' : '') + pnl.toFixed(4) + '%' : '—'],
    ['结果', trig ? (win ? '✔ 盈利' : '✘ 亏损') : '—'],
  ];
  document.getElementById('detailBody').innerHTML = rows.map(([k, v]) =>
    `<div class="detail-row"><span class="dk">${k}</span><span style="font-weight:600">${v}</span></div>`).join('');

  // mini chart
  if (DASH.charts[date]) {
    loadKline(t, 'miniChart');
  } else {
    const cv = document.getElementById('miniChart');
    cv.getContext('2d').clearRect(0, 0, cv.width, cv.height);
  }
  panel.scrollIntoView({behavior: 'smooth', block: 'nearest'});
}

function closeDetail() { document.getElementById('detailPanel').style.display = 'none'; }

// ── tabs ─────────────────────────────────────────────────────────────────────
function switchTab(name) {
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  document.querySelector(`.tab[onclick="switchTab('${name}')"]`).classList.add('active');
  document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
  document.getElementById('tab-' + name).classList.add('active');
  if (name === 'trades') { drawNav(); }
}

// ── init ────────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  initBanner();
  drawNav();
  // show latest triggered trade k-line
  const lastTrig = [...DASH.trades].reverse().find(t => t[C.TRIG]);
  if (lastTrig) loadKline(lastTrig, 'todayKline');
  initTable();
});

// responsive redraw
let rTimer;
window.addEventListener('resize', () => {
  clearTimeout(rTimer);
  rTimer = setTimeout(() => {
    drawNav();
    const lastTrig = [...DASH.trades].reverse().find(t => t[C.TRIG]);
    if (lastTrig && DASH.charts[lastTrig[C.DATE]]) loadKline(lastTrig, 'todayKline');
  }, 200);
});
</script>
</body>
</html>
"""
w.write(JS3)
w.close()
print(f"HTML written: {os.path.getsize(OUT):,} bytes")
