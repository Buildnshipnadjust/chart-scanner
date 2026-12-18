/* Market Scanner PWA: reads data/stocks.json and data/crypto.json produced by the GitHub Actions scanner. */
(function () {
  'use strict';

  const LABELS = ['Strong Bullish', 'Bullish', 'Neutral', 'Bearish', 'Strong Bearish'];
  const LCLASS = { 'Strong Bullish': 'sb', 'Bullish': 'b', 'Neutral': 'n', 'Bearish': 'br', 'Strong Bearish': 'sbr' };
  const LCOLOR = { sb: '#15803d', b: '#4d9a5e', n: '#5b6270', br: '#b0524e', sbr: '#b91c1c' };
  const SHORT = {
    above_sma_fast: 'Above 50-day avg', below_sma_fast: 'Below 50-day avg',
    above_sma_slow: 'Above 200-day avg', below_sma_slow: 'Below 200-day avg',
    golden_cross: 'Golden cross', death_cross: 'Death cross',
    fast_above_slow: 'Uptrend (50 > 200)', fast_below_slow: 'Downtrend (50 < 200)',
    rsi_overbought: 'RSI overbought', rsi_oversold: 'RSI oversold', rsi_bullish: 'RSI > 50', rsi_bearish: 'RSI < 50',
    macd_bull_cross: 'MACD bullish cross', macd_bear_cross: 'MACD bearish cross',
    macd_above: 'MACD positive', macd_below: 'MACD negative',
    volume_spike_up: 'Volume spike up', volume_spike_down: 'Volume spike down',
    bb_breakout_up: 'Squeeze breakout up', bb_breakout_down: 'Squeeze breakout down', bb_squeeze: 'Bollinger squeeze',
  };
  const shortName = (id) => SHORT[id] || id.replace(/^high_(\d+)$/, 'New $1-day high').replace(/^low_(\d+)$/, 'New $1-day low');

  const state = {
    tab: localStorage.getItem('tab') || 'stocks',
    filter: 'all', sector: '', q: '',
    data: { stocks: null, crypto: null },
    range: Number(localStorage.getItem('range') || 180),
    chart: null, current: null,
  };

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function fmtPrice(p) {
    if (p == null || isNaN(p)) return '–';
    const a = Math.abs(p);
    const d = a >= 1000 ? 2 : a >= 1 ? 2 : a >= 0.01 ? 4 : 8;
    return '$' + p.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  const fmtPct = (c) => (c == null ? '' : (c >= 0 ? '+' : '') + c.toFixed(2) + '%');
  const isNew = (a) => (a.new && a.new.length) || (a.base_label && a.base_label !== a.label);

  function timeAgo(iso) {
    const ms = Date.now() - new Date(iso).getTime();
    const m = Math.round(ms / 60000);
    if (m < 60) return m + ' min ago';
    const h = Math.round(m / 60);
    if (h < 48) return h + ' h ago';
    return Math.round(h / 24) + ' days ago';
  }

  // ------------------------------------------------------------ data
  async function load(kind) {
    try {
      const r = await fetch('data/' + kind + '.json', { cache: 'no-cache' });
      if (!r.ok) throw new Error(r.status);
      state.data[kind] = await r.json();
    } catch (e) {
      state.data[kind] = state.data[kind] || { error: true };
    }
  }

  // ------------------------------------------------------------ list
  function renderList() {
    const d = state.data[state.tab];
    document.querySelectorAll('.tab').forEach((b) => b.classList.toggle('active', b.dataset.tab === state.tab));
    const sectorSel = $('sector');
    sectorSel.hidden = state.tab !== 'stocks';

    if (!d) { $('list').innerHTML = ''; $('updated').textContent = 'Loading…'; return; }
    if (d.error || !d.assets) {
      $('list').innerHTML = '';
      $('updated').textContent = 'No data yet';
      $('empty').hidden = false;
      $('empty').innerHTML = 'No scan results yet. The first scan runs automatically, or start one from the <b>Actions</b> tab on GitHub (see the setup guide).';
      $('summary').innerHTML = ''; $('status').innerHTML = '';
      return;
    }

    // updated + staleness (stocks: >4 days, crypto: >12 hours)
    const ageH = (Date.now() - new Date(d.generated_at).getTime()) / 36e5;
    const stale = state.tab === 'stocks' ? ageH > 96 : ageH > 12;
    const up = $('updated');
    up.textContent = 'Updated ' + new Date(d.generated_at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) +
      ' (' + timeAgo(d.generated_at) + ')' + (stale ? ' · may be out of date' : '');
    up.classList.toggle('stale', stale);

    // sectors
    if (state.tab === 'stocks') {
      const sectors = [...new Set(d.assets.map((a) => a.sector).filter(Boolean))].sort();
      const cur = state.sector;
      sectorSel.innerHTML = '<option value="">All sectors</option>' +
        sectors.map((s) => `<option${s === cur ? ' selected' : ''}>${esc(s)}</option>`).join('');
    }

    // chip counts
    const base = d.assets.filter((a) => state.tab !== 'stocks' || !state.sector || a.sector === state.sector);
    document.querySelectorAll('.chip').forEach((c) => {
      const f = c.dataset.filter;
      const n = f === 'all' ? base.length : f === 'new' ? base.filter(isNew).length : base.filter((a) => a.label === f).length;
      c.classList.toggle('active', f === state.filter);
      let span = c.querySelector('.count');
      if (!span) { span = document.createElement('span'); span.className = 'count'; c.appendChild(span); }
      span.textContent = n;
    });

    // summary bar
    const total = d.assets.length || 1;
    $('summary').innerHTML = LABELS.map((l) => {
      const n = d.summary ? d.summary[l] || 0 : 0;
      return `<span title="${l}: ${n}" style="width:${(n / total) * 100}%;background:${LCOLOR[LCLASS[l]]}"></span>`;
    }).join('');

    // filter
    const q = state.q.trim().toLowerCase();
    let rows = base;
    if (state.filter === 'new') rows = rows.filter(isNew);
    else if (state.filter !== 'all') rows = rows.filter((a) => a.label === state.filter);
    if (q) rows = rows.filter((a) => a.sym.toLowerCase().includes(q) || (a.name || '').toLowerCase().includes(q));

    $('list').innerHTML = rows.map((a) => rowHtml(a)).join('');
    $('empty').hidden = rows.length > 0;
    if (!rows.length) $('empty').textContent = state.filter === 'new' ? 'No new signals since the previous day.' : 'Nothing matches.';

    // status / failures
    const f = d.failures || [];
    const w = d.warnings || [];
    $('status').innerHTML = `Scanned ${d.count} of ${d.universe} ${state.tab === 'stocks' ? 'S&P 500 stocks' : 'top coins'}` +
      (f.length ? ` · ${f.length} with problems` : '') +
      (f.length || w.length ? `<details><summary>Details</summary><ul>${w.map((x) => `<li>${esc(x)}</li>`).join('')}${f.map((x) => `<li><b>${esc(x.symbol)}</b>: ${esc(x.reason)}</li>`).join('')}</ul></details>` : '');
  }

  function rowHtml(a) {
    const cls = LCLASS[a.label];
    const newList = (a.new || []).map(shortName);
    if (a.base_label && a.base_label !== a.label) newList.unshift(a.base_label + ' → ' + a.label);
    const showNew = state.filter === 'new' && newList.length;
    const img = a.img ? `<img src="${esc(a.img)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : '';
    return `<li class="row" data-key="${esc(a.key)}">
      <div class="left">${img}<div class="names">
        <div class="sym">${esc(a.sym)}${isNew(a) ? '<span class="dot" title="New signal today"></span>' : ''}${a.stale ? '<span class="stale-tag">old data</span>' : ''}</div>
        <div class="${showNew ? 'newtxt' : 'name'}">${esc(showNew ? 'New: ' + newList.join(', ') : a.name)}</div>
      </div></div>
      <div class="px"><div class="p">${fmtPrice(a.price)}</div><div class="c ${a.chg >= 0 ? 'up' : 'down'}">${fmtPct(a.chg)}</div></div>
      <div class="score-badge lbl-${cls}">${a.score > 0 ? '+' : ''}${a.score}<small>${esc(a.label.replace('Strong ', 'Strong\u00a0'))}</small></div>
    </li>`;
  }

  // ------------------------------------------------------------ detail
  async function openDetail(kind, key) {
    if (!state.data[kind]) await load(kind);
    const d = state.data[kind];
    const a = d && d.assets && d.assets.find((x) => x.key === key);
    if (!a) { location.hash = '#' + kind; return; }
    state.current = { kind, a, params: d.params || { sma_fast: 50, sma_slow: 200 } };
    $('listView').hidden = true;
    $('detailView').hidden = false;
    document.querySelector('.tabs').hidden = true;
    document.querySelector('.topbar').hidden = true;
    document.body.classList.add('in-detail');
    window.scrollTo(0, 0);

    const cls = LCLASS[a.label];
    $('dSym').textContent = a.sym;
    $('dName').textContent = [a.name, a.sector, a.rank ? '#' + a.rank + ' by market cap' : ''].filter(Boolean).join(' · ');
    $('dScore').className = 'score-badge big lbl-' + cls;
    $('dScore').textContent = (a.score > 0 ? '+' : '') + a.score;
    $('dPrice').textContent = fmtPrice(a.price);
    $('dChg').className = a.chg >= 0 ? 'up' : 'down';
    $('dChg').textContent = fmtPct(a.chg) + (kind === 'crypto' ? ' 24h' : ' day');
    $('dLabel').textContent = a.label;
    $('dLabel').style.background = LCOLOR[cls];

    // changes
    const parts = [];
    if (a.base_label && a.base_label !== a.label) parts.push(`<p><b>Label changed:</b> ${esc(a.base_label)} → ${esc(a.label)}</p>`);
    if (a.prev_score != null && a.prev_score !== a.score) {
      const diff = a.score - a.prev_score;
      parts.push(`<p>Score ${diff > 0 ? 'rose' : 'fell'} from ${a.prev_score} to ${a.score} since the previous scan (<span class="${diff > 0 ? 'up' : 'down'}">${diff > 0 ? '+' : ''}${diff}</span>).</p>`);
    }
    if (a.new && a.new.length) parts.push(`<p><b>New today:</b> ${a.new.map((i) => esc(shortName(i))).join(', ')}</p>`);
    if (a.gone && a.gone.length) parts.push(`<p><b>No longer active:</b> ${a.gone.map((i) => esc(shortName(i))).join(', ')}</p>`);
    $('dChanges').innerHTML = parts.length ? '<h3>What changed</h3><div class="changes">' + parts.join('') + '</div>' : '';

    // signals
    const sigs = [...a.sig].sort((x, y) => Math.abs(y.pts) - Math.abs(x.pts));
    $('dSignals').innerHTML = sigs.map((s) => {
      const ico = s.pts > 0 ? '<span class="ico up">▲</span>' : s.pts < 0 ? '<span class="ico down">▼</span>' : '<span class="ico">•</span>';
      const isN = (a.new || []).includes(s.id) ? '<span class="newtag">NEW</span>' : '';
      return `<li>${ico}<div><span class="cat">${esc(s.cat)}</span>${esc(s.text)}${isN}</div><span class="pts">${s.pts > 0 ? '+' : ''}${s.pts}</span></li>`;
    }).join('') || '<li>No signals.</li>';

    // values
    const v = a.val || {};
    const p = state.current.params;
    const rows = [
      ['RSI (14)', v.rsi],
      [p.sma_fast + '-day average', v.sma_fast != null ? fmtPrice(v.sma_fast) : null],
      [p.sma_slow + '-day average', v.sma_slow != null ? fmtPrice(v.sma_slow) : null],
      ['MACD / signal', v.macd != null ? `${v.macd} / ${v.macd_signal}` : null],
      ['Volume vs 20-day avg', v.volume_ratio != null ? v.volume_ratio + 'x' : null],
      ['Bollinger band', v.bb_lower != null ? `${fmtPrice(v.bb_lower)} – ${fmtPrice(v.bb_upper)}` : null],
      ['Last candle', a.bar],
      ['Data source', a.src + (a.stale ? ' (old data)' : '')],
    ];
    if (a.mcap) rows.splice(6, 0, ['Market cap', '$' + (a.mcap / 1e9).toFixed(1) + 'B']);
    $('dValues').innerHTML = rows.filter((r) => r[1] != null).map((r) => `<dt>${esc(r[0])}</dt><dd>${esc(r[1])}</dd>`).join('');

    renderChart();
  }

  function closeDetail() {
    if (state.chart) { state.chart.remove(); state.chart = null; }
    state.current = null;
    $('detailView').hidden = true;
    $('listView').hidden = false;
    document.querySelector('.tabs').hidden = false;
    document.querySelector('.topbar').hidden = false;
    document.body.classList.remove('in-detail');
  }

  function smaArr(values, n) {
    const out = new Array(values.length).fill(null);
    let sum = 0;
    for (let i = 0; i < values.length; i++) {
      sum += values[i];
      if (i >= n) sum -= values[i - n];
      if (i >= n - 1) out[i] = sum / n;
    }
    return out;
  }

  async function renderChart() {
    const cur = state.current;
    if (!cur) return;
    const el = $('chart');
    if (state.chart) { state.chart.remove(); state.chart = null; }
    el.innerHTML = '';
    $('chartNote').textContent = 'Loading chart…';
    document.querySelectorAll('#ranges button').forEach((b) => b.classList.toggle('active', Number(b.dataset.range) === state.range));

    let c;
    try {
      const r = await fetch(cur.a.cf, { cache: 'no-cache' });
      if (!r.ok) throw new Error(r.status);
      c = await r.json();
    } catch (e) {
      $('chartNote').textContent = 'Chart data is not available for this asset.';
      return;
    }
    if (state.current !== cur || typeof LightweightCharts === 'undefined') return;

    const css = getComputedStyle(document.documentElement);
    const col = (n) => css.getPropertyValue(n).trim();
    const LC = LightweightCharts;
    const chart = LC.createChart(el, {
      autoSize: true,
      layout: { background: { type: 'solid', color: 'transparent' }, textColor: col('--fg2'), fontSize: 11 },
      grid: { vertLines: { color: col('--line') }, horzLines: { color: col('--line') } },
      rightPriceScale: { borderColor: col('--line') },
      timeScale: { borderColor: col('--line'), fixLeftEdge: true, fixRightEdge: true },
      crosshair: { mode: LC.CrosshairMode.Normal },
      handleScroll: { vertTouchDrag: false },
    });
    state.chart = chart;

    const last = c.c[c.c.length - 1] || 1;
    const precision = last >= 1 ? 2 : last >= 0.01 ? 4 : 8;
    const priceFormat = { type: 'price', precision, minMove: Math.pow(10, -precision) };
    const up = col('--up'), down = col('--down');

    if (c.kind === 'candle') {
      const s = chart.addSeries(LC.CandlestickSeries, {
        upColor: up, downColor: down, borderUpColor: up, borderDownColor: down, wickUpColor: up, wickDownColor: down, priceFormat,
      });
      s.setData(c.d.map((t, i) => ({ time: t, open: c.o[i], high: c.h[i], low: c.l[i], close: c.c[i] })));
      $('chartNote').textContent = '';
    } else {
      const s = chart.addSeries(LC.AreaSeries, {
        lineColor: col('--accent'), topColor: 'rgba(96,165,250,0.30)', bottomColor: 'rgba(96,165,250,0.0)', lineWidth: 2, priceFormat,
      });
      s.setData(c.d.map((t, i) => ({ time: t, value: c.c[i] })));
      $('chartNote').textContent = 'Line chart: no free exchange offers candles for this coin, so only daily closing prices are shown.';
    }

    // moving averages
    const p = cur.params;
    [[p.sma_fast, '#f59e0b'], [p.sma_slow, '#a78bfa']].forEach(([n, color]) => {
      const vals = smaArr(c.c, n);
      const data = c.d.map((t, i) => (vals[i] == null ? null : { time: t, value: vals[i] })).filter(Boolean);
      if (!data.length) return;
      const s = chart.addSeries(LC.LineSeries, { color, lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, priceFormat });
      s.setData(data);
    });

    // volume
    if (c.v && c.v.some((x) => x)) {
      const vol = chart.addSeries(LC.HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: 'vol', lastValueVisible: false, priceLineVisible: false });
      vol.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
      vol.setData(c.d.map((t, i) => ({ time: t, value: c.v[i] || 0, color: c.c[i] >= (c.kind === 'candle' ? c.o[i] : (i ? c.c[i - 1] : c.c[i])) ? 'rgba(34,197,94,0.35)' : 'rgba(239,68,68,0.35)' })));
    }

    const n = c.d.length;
    const from = new Date(c.d[n - 1]);
    from.setDate(from.getDate() - state.range);
    const fromStr = from.toISOString().slice(0, 10);
    if (fromStr > c.d[0]) chart.timeScale().setVisibleRange({ from: fromStr, to: c.d[n - 1] });
    else chart.timeScale().fitContent();
  }

  // ------------------------------------------------------------ routing
  function route() {
    const h = decodeURIComponent(location.hash.slice(1));
    const [kind, key] = h.split('/');
    if (kind === 'stocks' || kind === 'crypto') {
      if (state.tab !== kind) { state.tab = kind; state.sector = ''; localStorage.setItem('tab', kind); }
      if (key) { openDetail(kind, key); return; }
    }
    closeDetail();
    renderList();
  }

  // ------------------------------------------------------------ events
  function bind() {
    document.querySelectorAll('.tab').forEach((b) => b.addEventListener('click', () => {
      state.tab = b.dataset.tab; state.sector = ''; state.filter = state.filter === 'new' ? 'new' : 'all';
      localStorage.setItem('tab', state.tab);
      location.hash = '#' + state.tab;
      renderList();
      if (!state.data[state.tab]) load(state.tab).then(renderList);
    }));
    $('chips').addEventListener('click', (e) => {
      const c = e.target.closest('.chip');
      if (!c) return;
      state.filter = c.dataset.filter;
      renderList();
    });
    $('sector').addEventListener('change', (e) => { state.sector = e.target.value; renderList(); });
    let t;
    $('search').addEventListener('input', (e) => { clearTimeout(t); t = setTimeout(() => { state.q = e.target.value; renderList(); }, 120); });
    $('list').addEventListener('click', (e) => {
      const row = e.target.closest('.row');
      if (row) location.hash = '#' + state.tab + '/' + encodeURIComponent(row.dataset.key);
    });
    $('backBtn').addEventListener('click', () => {
      if (state.cameFromList) history.back();
      else location.hash = '#' + (state.current ? state.current.kind : state.tab);
    });
    $('ranges').addEventListener('click', (e) => {
      const b = e.target.closest('button');
      if (!b) return;
      state.range = Number(b.dataset.range);
      localStorage.setItem('range', state.range);
      renderChart();
    });
    $('themeBtn').addEventListener('click', () => {
      const t2 = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = t2;
      localStorage.setItem('theme', t2);
      setThemeColor();
      if (state.current) renderChart();
    });
    if (!localStorage.getItem('nfaOk')) $('disclaimer').hidden = false;
    $('disclaimerOk').addEventListener('click', () => { localStorage.setItem('nfaOk', '1'); $('disclaimer').hidden = true; });
    window.addEventListener('hashchange', () => { state.cameFromList = !!state.lastWasList; state.lastWasList = !location.hash.includes('/'); route(); });
    document.addEventListener('visibilitychange', async () => {
      if (document.visibilityState === 'visible') {
        await Promise.all([load('stocks'), load('crypto')]);
        if (!state.current) renderList();
      }
    });
  }

  function setThemeColor() {
    $('themeColor').setAttribute('content', document.documentElement.dataset.theme === 'light' ? '#f6f7f9' : '#0f1115');
  }

  async function init() {
    setThemeColor();
    bind();
    state.lastWasList = !location.hash.includes('/');
    if (!location.hash) history.replaceState(null, '', '#' + state.tab);
    route();
    await Promise.all([load('stocks'), load('crypto')]);
    route();
    if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
  }

  init();
})();
