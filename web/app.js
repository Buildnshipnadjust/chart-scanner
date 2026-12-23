/* Market Scanner PWA: reads data/stocks.json, data/global.json and data/crypto.json produced by the GitHub Actions scanner. */
(function () {
  'use strict';

  const LABELS = ['Strong Bullish', 'Bullish', 'Neutral', 'Bearish', 'Strong Bearish'];
  const LCLASS = { 'Strong Bullish': 'sb', 'Bullish': 'b', 'Neutral': 'n', 'Bearish': 'br', 'Strong Bearish': 'sbr' };
  const KINDS = ['stocks', 'global', 'crypto'];
  const UNIVERSE = { stocks: 'S&P 500 stocks', global: 'ETFs, indices and Korean stocks', crypto: 'top coins' };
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
    bull_div: 'Bullish divergence', hidden_bull_div: 'Hidden bullish divergence',
    bear_div: 'Bearish divergence', hidden_bear_div: 'Hidden bearish divergence',
    hs_forming: 'Head & shoulders forming', hs_breakdown: 'Head & shoulders breakdown',
    inv_hs_forming: 'Inverse H&S forming', inv_hs_breakout: 'Inverse H&S breakout',
  };
  const shortName = (id) => SHORT[id] || id.replace(/^high_(\d+)$/, 'New $1-day high').replace(/^low_(\d+)$/, 'New $1-day low');

  const state = {
    tab: localStorage.getItem('tab') || 'stocks',
    filter: 'all', sector: '', q: '',
    data: { stocks: null, global: null, crypto: null },
    range: Number(localStorage.getItem('range') || 180),
    tf: localStorage.getItem('tf') || 'D',
    chart: null, current: null,
  };

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // cur: currency sign; '' for index points. Won and yen have no cents.
  function fmtPrice(p, cur = '$') {
    if (p == null || isNaN(p)) return '–';
    const a = Math.abs(p);
    const d = cur === '₩' || cur === '¥' ? 0 : a >= 1 ? 2 : a >= 0.01 ? 4 : 8;
    return cur + p.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  const fmtPct = (c) => (c == null ? '' : (c >= 0 ? '+' : '') + c.toFixed(2) + '%');
  const setupDir = (a) => (a.setup ? a.setup.dir : null);
  const hasDiv = (a) => (a.sig || []).some((s) => s.cat === 'Divergence');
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
    sectorSel.hidden = state.tab === 'crypto';

    if (!d) { $('list').innerHTML = ''; $('updated').textContent = 'Loading…'; return; }
    if (d.error || !d.assets) {
      $('list').innerHTML = '';
      $('updated').textContent = 'No data yet';
      $('empty').hidden = false;
      $('empty').innerHTML = 'No scan results yet. The first scan runs automatically, or start one from the <b>Actions</b> tab on GitHub (see the setup guide).';
      $('summary').innerHTML = ''; $('status').innerHTML = '';
      return;
    }

    // updated + staleness (stocks and global: >4 days, crypto: >12 hours)
    const ageH = (Date.now() - new Date(d.generated_at).getTime()) / 36e5;
    const stale = state.tab === 'crypto' ? ageH > 12 : ageH > 96;
    const up = $('updated');
    up.textContent = 'Updated ' + new Date(d.generated_at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) +
      ' (' + timeAgo(d.generated_at) + ')' + (stale ? ' · may be out of date' : '') +
      (!d.intraday ? '' : state.tab === 'global' ? ' · Some markets are open: their candle is still forming' : ' · Intraday: today\u2019s candle is still forming, signals can change by the close');
    up.classList.toggle('stale', stale);

    // sectors
    if (state.tab !== 'crypto') {
      const sectors = [...new Set(d.assets.map((a) => a.sector).filter(Boolean))].sort();
      const cur = state.sector;
      sectorSel.innerHTML = `<option value="">${state.tab === 'global' ? 'All groups' : 'All sectors'}</option>` +
        sectors.map((s) => `<option${s === cur ? ' selected' : ''}>${esc(s)}</option>`).join('');
    }

    // chip counts
    const base = d.assets.filter((a) => state.tab === 'crypto' || !state.sector || a.sector === state.sector);
    document.querySelectorAll('.chip').forEach((c) => {
      const f = c.dataset.filter;
      const n = f === 'all' ? base.length : f === 'new' ? base.filter(isNew).length : f === 'div' ? base.filter(hasDiv).length : f === 'bullsetup' ? base.filter((a) => setupDir(a) === 'bull').length : f === 'bearsetup' ? base.filter((a) => setupDir(a) === 'bear').length : base.filter((a) => a.label === f).length;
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
    else if (state.filter === 'div') rows = rows.filter(hasDiv);
    else if (state.filter === 'bullsetup') rows = rows.filter((a) => setupDir(a) === 'bull');
    else if (state.filter === 'bearsetup') rows = rows.filter((a) => setupDir(a) === 'bear');
    else if (state.filter !== 'all') rows = rows.filter((a) => a.label === state.filter);
    if (q) rows = rows.filter((a) => a.sym.toLowerCase().includes(q) || (a.name || '').toLowerCase().includes(q));

    $('list').innerHTML = rows.map((a) => rowHtml(a)).join('');
    $('empty').hidden = rows.length > 0;
    if (!rows.length) $('empty').textContent = state.filter === 'new' ? 'No new signals since the previous day.' : 'Nothing matches.';

    // status / failures
    const f = d.failures || [];
    const w = d.warnings || [];
    $('status').innerHTML = `Scanned ${d.count} of ${d.universe} ${esc(UNIVERSE[state.tab])}` +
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
        <div class="sym">${esc(a.sym)}${isNew(a) ? '<span class="dot" title="New signal today"></span>' : ''}${a.stale ? '<span class="stale-tag">old data</span>' : ''}${a.setup ? `<span class="setup-tag ${a.setup.dir}">${a.setup.dir === 'bull' ? '▲' : '▼'} setup</span>` : ''}</div>
        <div class="${showNew ? 'newtxt' : 'name'}">${esc(showNew ? 'New: ' + newList.join(', ') : a.name)}</div>
      </div></div>
      <div class="px"><div class="p">${fmtPrice(a.price, a.cur)}</div><div class="c ${a.chg >= 0 ? 'up' : 'down'}">${fmtPct(a.chg)}</div></div>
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
    $('askNote').textContent = '';
    $('dSym').textContent = a.sym;
    $('dName').textContent = [a.name, a.sector, a.rank ? '#' + a.rank + ' by market cap' : ''].filter(Boolean).join(' · ');
    $('dScore').className = 'score-badge big lbl-' + cls;
    $('dScore').textContent = (a.score > 0 ? '+' : '') + a.score;
    $('dPrice').textContent = fmtPrice(a.price, a.cur);
    $('dChg').className = a.chg >= 0 ? 'up' : 'down';
    $('dChg').textContent = fmtPct(a.chg) + (kind === 'crypto' ? ' 24h' : ' day');
    $('dLabel').textContent = a.label;
    $('dLabel').style.background = LCOLOR[cls];

    // inverse funds: bullish here means bearish for the market behind it
    $('dInverse').hidden = !a.inverse;
    $('dForming').hidden = !a.forming;

    // setup
    const su = a.setup;
    if (su) {
      const bull = su.dir === 'bull';
      const names = su.ids.map((i) => esc(shortName(i))).join(', ');
      const tg = (su.targets || []).map((t) => `<li>${esc(t.label)}: <b>${fmtPrice(t.v, a.cur)}</b> <span class="${t.pct >= 0 ? 'up' : 'down'}">(${t.pct > 0 ? '+' : ''}${t.pct}%)</span></li>`).join('');
      $('dSetup').innerHTML = `<h3 class="${bull ? 'up' : 'down'}">${bull ? '▲ Bullish setup' : '▼ Bearish setup'}</h3>
        <p>${names}.${su.against_trend ? (bull ? ' The overall trend is still down, so this is a <b>bounce / reversal</b> setup: it goes against the trend and carries more risk.' : ' The overall trend is still up, so this is a <b>pullback / reversal</b> setup against the trend.') : ' It agrees with the overall trend.'}</p>
        ${tg ? `<p class="tg-title">${bull ? 'Possible upside levels' : 'Possible downside levels'}:</p><ul class="targets">${tg}</ul>` : ''}`;
      $('dSetup').className = 'card setup-card ' + su.dir;
    } else {
      $('dSetup').innerHTML = '';
      $('dSetup').className = 'card';
    }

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

    // signals, split into bullish / bearish / watch
    const sigs = [...a.sig].sort((x, y) => Math.abs(y.pts) - Math.abs(x.pts));
    const DRAWN = { mark: 1, level: 1, bb: 1, div: 1, hs: 1 };
    const li = (s) => {
      const ico = s.pts > 0 ? '<span class="ico up">▲</span>' : s.pts < 0 ? '<span class="ico down">▼</span>' : '<span class="ico">•</span>';
      const isN = (a.new || []).includes(s.id) ? '<span class="newtag">NEW</span>' : '';
      const onChart = s.draw && DRAWN[s.draw.t] ? '<span class="onchart">shown on chart</span>' : '';
      return `<li>${ico}<div><span class="cat">${esc(s.cat)}</span>${esc(s.text)}${isN}${onChart}</div><span class="pts">${s.pts > 0 ? '+' : ''}${s.pts}</span></li>`;
    };
    const bull = sigs.filter((s) => s.pts > 0), bear = sigs.filter((s) => s.pts < 0), watch = sigs.filter((s) => s.pts === 0);
    $('dBull').innerHTML = bull.map(li).join('') || '<li class="none">No bullish signals right now.</li>';
    $('dBear').innerHTML = bear.map(li).join('') || '<li class="none">No bearish signals right now.</li>';
    $('dWatch').innerHTML = watch.map(li).join('');
    $('dWatchCard').hidden = !watch.length;

    // values
    const v = a.val || {};
    const p = state.current.params;
    const rows = [
      ['RSI (14)', v.rsi],
      [p.sma_fast + '-day average', v.sma_fast != null ? fmtPrice(v.sma_fast, a.cur) : null],
      [p.sma_slow + '-day average', v.sma_slow != null ? fmtPrice(v.sma_slow, a.cur) : null],
      ['MACD / signal', v.macd != null ? `${v.macd} / ${v.macd_signal}` : null],
      ['Volume vs 20-day avg', v.volume_ratio != null ? v.volume_ratio + 'x' : null],
      ['Bollinger band', v.bb_lower != null ? `${fmtPrice(v.bb_lower, a.cur)} – ${fmtPrice(v.bb_upper, a.cur)}` : null],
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

  // Same maths as the Python scanner (pandas ewm adjust=False), so lines match the signals.
  function ewm(arr, alpha, minPeriods) {
    const out = [];
    let y = null, count = 0;
    for (const x of arr) {
      if (x == null || isNaN(x)) { out.push(null); continue; }
      y = y == null ? x : (1 - alpha) * y + alpha * x;
      count++;
      out.push(count >= minPeriods ? y : null);
    }
    return out;
  }

  function rsiArr(close, n) {
    const gain = [null], loss = [null];
    for (let i = 1; i < close.length; i++) {
      const d = close[i] - close[i - 1];
      gain.push(Math.max(d, 0)); loss.push(Math.max(-d, 0));
    }
    const g = ewm(gain, 1 / n, n), l = ewm(loss, 1 / n, n);
    return g.map((gv, i) => {
      const lv = l[i];
      if (gv == null || lv == null) return null;
      if (lv === 0) return gv > 0 ? 100 : null;
      return 100 - 100 / (1 + gv / lv);
    });
  }

  function macdArr(close, f, s, sig) {
    const ef = ewm(close, 2 / (f + 1), f), es = ewm(close, 2 / (s + 1), s);
    const line = ef.map((v, i) => (v == null || es[i] == null ? null : v - es[i]));
    const signal = ewm(line, 2 / (sig + 1), sig);
    return { line, signal, hist: line.map((v, i) => (v == null || signal[i] == null ? null : v - signal[i])) };
  }

  function bbArr(close, n, k) {
    const mid = smaArr(close, n);
    const up = [], lo = [];
    for (let i = 0; i < close.length; i++) {
      if (mid[i] == null) { up.push(null); lo.push(null); continue; }
      let v = 0;
      for (let j = i - n + 1; j <= i; j++) v += (close[j] - mid[i]) ** 2;
      const sd = Math.sqrt(v / n);
      up.push(mid[i] + k * sd); lo.push(mid[i] - k * sd);
    }
    return { up, lo };
  }

  const toLine = (dates, vals) => dates.map((t, i) => (vals[i] == null ? null : { time: t, value: vals[i] })).filter(Boolean);

  // Build weekly (W) or monthly (M) candles from the daily ones.
  function aggregate(c, tf) {
    const out = { kind: c.kind, d: [], o: [], h: [], l: [], c: [], v: [] };
    let key = null;
    for (let i = 0; i < c.d.length; i++) {
      const dt = new Date(c.d[i] + 'T00:00:00Z');
      let k;
      if (tf === 'W') { const m = new Date(dt); m.setUTCDate(dt.getUTCDate() - ((dt.getUTCDay() + 6) % 7)); k = m.toISOString().slice(0, 10); }
      else k = c.d[i].slice(0, 7) + '-01';
      if (k !== key) {
        key = k;
        out.d.push(k); out.o.push(c.o[i]); out.h.push(c.h[i]); out.l.push(c.l[i]); out.c.push(c.c[i]); out.v.push(c.v[i] || 0);
      } else {
        const j = out.d.length - 1;
        out.h[j] = Math.max(out.h[j], c.h[i]); out.l[j] = Math.min(out.l[j], c.l[i]); out.c[j] = c.c[i]; out.v[j] += c.v[i] || 0;
      }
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
    document.querySelectorAll('#tfs button').forEach((b) => b.classList.toggle('active', b.dataset.tf === state.tf));
    $('ranges').hidden = state.tf !== 'D';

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
    cur.daily = c;
    const daily = state.tf === 'D';
    if (!daily) c = aggregate(c, state.tf);

    const css = getComputedStyle(document.documentElement);
    const col = (n) => css.getPropertyValue(n).trim();
    const LC = LightweightCharts;
    const chart = LC.createChart(el, {
      autoSize: true,
      layout: { background: { type: 'solid', color: 'transparent' }, textColor: col('--fg2'), fontSize: 11,
        panes: { separatorColor: col('--line'), enableResize: false } },
      grid: { vertLines: { color: col('--line') }, horzLines: { color: col('--line') } },
      rightPriceScale: { borderColor: col('--line') },
      timeScale: { borderColor: col('--line'), fixLeftEdge: true, rightOffset: 10 },
      crosshair: { mode: LC.CrosshairMode.Normal },
      handleScroll: { vertTouchDrag: false },
    });
    state.chart = chart;

    const last = c.c[c.c.length - 1] || 1;
    const precision = cur.a.cur === '₩' || cur.a.cur === '¥' ? 0 : last >= 1 ? 2 : last >= 0.01 ? 4 : 8;
    const priceFormat = { type: 'price', precision, minMove: Math.pow(10, -precision) };
    const up = col('--up'), down = col('--down'), accent = col('--accent');
    const quiet = { priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };
    const p = Object.assign({ rsi: 14, rsi_ob: 70, rsi_os: 30, macd: [12, 26, 9], bb: [20, 2] }, cur.params);
    const sigColor = (s) => (s.pts > 0 ? up : s.pts < 0 ? down : '#eab308');

    // ---- pane 0: price
    let main;
    if (c.kind === 'candle') {
      main = chart.addSeries(LC.CandlestickSeries, {
        upColor: up, downColor: down, borderUpColor: up, borderDownColor: down, wickUpColor: up, wickDownColor: down, priceFormat,
      });
      main.setData(c.d.map((t, i) => ({ time: t, open: c.o[i], high: c.h[i], low: c.l[i], close: c.c[i] })));
      $('chartNote').textContent = daily ? '' : 'Signal drawings (divergence lines, levels, markers) are on the Daily chart.';
    } else {
      main = chart.addSeries(LC.AreaSeries, {
        lineColor: accent, topColor: 'rgba(96,165,250,0.30)', bottomColor: 'rgba(96,165,250,0.0)', lineWidth: 2, priceFormat,
      });
      main.setData(c.d.map((t, i) => ({ time: t, value: c.c[i] })));
      $('chartNote').textContent = 'Line chart: no free exchange offers candles for this coin, so only daily closing prices are shown.';
    }
    [[p.sma_fast, '#f59e0b'], [p.sma_slow, '#a78bfa']].forEach(([n, color]) => {
      const data = toLine(c.d, smaArr(c.c, n));
      if (data.length) chart.addSeries(LC.LineSeries, Object.assign({ color, lineWidth: 1.5, priceFormat }, quiet)).setData(data);
    });
    if (c.v && c.v.some((x) => x)) {
      const vol = chart.addSeries(LC.HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: 'vol', lastValueVisible: false, priceLineVisible: false });
      vol.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
      vol.setData(c.d.map((t, i) => ({ time: t, value: c.v[i] || 0,
        color: c.c[i] >= (c.kind === 'candle' ? c.o[i] : (i ? c.c[i - 1] : c.c[i])) ? 'rgba(34,197,94,0.35)' : 'rgba(239,68,68,0.35)' })));
    }

    // ---- pane 1: RSI
    const rsi = chart.addSeries(LC.LineSeries, Object.assign({ color: accent, lineWidth: 1.5, priceFormat: { type: 'price', precision: 0, minMove: 1 } },
      { priceLineVisible: false, lastValueVisible: true }), 1);
    rsi.setData(toLine(c.d, rsiArr(c.c, p.rsi)));
    rsi.createPriceLine({ price: p.rsi_ob, color: down, lineWidth: 1, lineStyle: LC.LineStyle.Dashed, axisLabelVisible: false, title: '' });
    rsi.createPriceLine({ price: p.rsi_os, color: up, lineWidth: 1, lineStyle: LC.LineStyle.Dashed, axisLabelVisible: false, title: '' });

    // ---- pane 2: MACD
    const m = macdArr(c.c, p.macd[0], p.macd[1], p.macd[2]);
    const macdHist = chart.addSeries(LC.HistogramSeries, Object.assign({ priceFormat: { type: 'price', precision: Math.max(2, precision), minMove: Math.pow(10, -Math.max(2, precision)) } }, quiet), 2);
    macdHist.setData(c.d.map((t, i) => (m.hist[i] == null ? null : { time: t, value: m.hist[i], color: m.hist[i] >= 0 ? 'rgba(34,197,94,0.45)' : 'rgba(239,68,68,0.45)' })).filter(Boolean));
    const macdLine = chart.addSeries(LC.LineSeries, Object.assign({ color: accent, lineWidth: 1.5 }, quiet), 2);
    macdLine.setData(toLine(c.d, m.line));
    chart.addSeries(LC.LineSeries, Object.assign({ color: '#f59e0b', lineWidth: 1 }, quiet), 2).setData(toLine(c.d, m.signal));

    const panes = chart.panes();
    if (panes[0]) panes[0].setStretchFactor(3);
    if (panes[1]) panes[1].setStretchFactor(1);
    if (panes[2]) panes[2].setStretchFactor(1);

    // ---- draw the signals that fired
    const mainMarks = [], macdMarks = [], rsiMarks = [];
    let bandsDrawn = false;
    const dateOk = (d) => d && d >= c.d[0] && d <= c.d[c.d.length - 1];
    for (const s of (daily ? cur.a.sig : [])) {
      const g = s.draw;
      if (!g) continue;
      const color = sigColor(s);
      const bull = s.pts >= 0;
      if (g.t === 'mark' && dateOk(g.d)) {
        const mk = { time: g.d, position: bull ? 'belowBar' : 'aboveBar', color, shape: bull ? 'arrowUp' : 'arrowDown', text: g.label };
        if (g.pane === 'macd') macdMarks.push(Object.assign({}, mk, { position: bull ? 'belowBar' : 'aboveBar' }));
        else mainMarks.push(mk);
      } else if (g.t === 'level' && dateOk(g.to)) {
        const from = dateOk(g.from) ? g.from : c.d[0];
        chart.addSeries(LC.LineSeries, Object.assign({ color, lineWidth: 2, lineStyle: LC.LineStyle.Dashed, priceFormat, title: g.label }, quiet, { lastValueVisible: false }))
          .setData([{ time: from, value: g.v }, { time: g.to, value: g.v }]);
        mainMarks.push({ time: g.to, position: bull ? 'belowBar' : 'aboveBar', color, shape: bull ? 'arrowUp' : 'arrowDown', text: g.label });
      } else if (g.t === 'bb' && dateOk(g.d)) {
        if (!bandsDrawn) {
          const b = bbArr(c.c, p.bb[0], p.bb[1]);
          const bandOpt = Object.assign({ color: 'rgba(148,163,184,0.7)', lineWidth: 1, lineStyle: LC.LineStyle.Dotted, priceFormat }, quiet);
          chart.addSeries(LC.LineSeries, bandOpt).setData(toLine(c.d, b.up));
          chart.addSeries(LC.LineSeries, bandOpt).setData(toLine(c.d, b.lo));
          bandsDrawn = true;
        }
        mainMarks.push({ time: g.d, position: s.pts < 0 ? 'aboveBar' : 'belowBar', color, shape: s.pts > 0 ? 'arrowUp' : s.pts < 0 ? 'arrowDown' : 'circle', text: g.label });
      } else if (g.t === 'hs' && dateOk(g.pts[0][0])) {
        chart.addSeries(LC.LineSeries, Object.assign({ color, lineWidth: 2, priceFormat }, quiet)).setData(g.pts.map(([t, v]) => ({ time: t, value: v })));
        chart.addSeries(LC.LineSeries, Object.assign({ color, lineWidth: 2, lineStyle: LC.LineStyle.Dashed, priceFormat }, quiet))
          .setData(g.neck.map(([t, v]) => ({ time: t, value: v })));
        const top = !g.inverse;
        [['LS', 0], ['H', 2], ['RS', 4]].forEach(([txt, k]) => mainMarks.push({ time: g.pts[k][0], position: top ? 'aboveBar' : 'belowBar', color, shape: 'circle', text: txt }));
        if (g.target != null) {
          const from = c.d[Math.max(0, c.d.length - 15)];
          chart.addSeries(LC.LineSeries, Object.assign({ color, lineWidth: 1, lineStyle: LC.LineStyle.SparseDotted, priceFormat, title: 'Target' }, quiet))
            .setData([{ time: from, value: g.target }, { time: c.d[c.d.length - 1], value: g.target }]);
        }
      } else if (g.t === 'div' && dateOk(g.p[0][0])) {
        const lineOpt = Object.assign({ color, lineWidth: 3 }, quiet);
        chart.addSeries(LC.LineSeries, Object.assign({ priceFormat }, lineOpt)).setData(g.p.map(([t, v]) => ({ time: t, value: v })));
        chart.addSeries(LC.LineSeries, lineOpt, 1).setData(g.r.map(([t, v]) => ({ time: t, value: v })));
        const name = s.id.startsWith('hidden') ? 'Hidden div' : 'Div';
        const pos = g.side === 'low' ? 'belowBar' : 'aboveBar';
        mainMarks.push({ time: g.p[1][0], position: pos, color, shape: 'circle', text: name });
        rsiMarks.push({ time: g.r[1][0], position: pos, color, shape: 'circle', text: '' });
      }
    }
    const byTime = (a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0);
    if (mainMarks.length) LC.createSeriesMarkers(main, mainMarks.sort(byTime));
    if (macdMarks.length) LC.createSeriesMarkers(macdLine, macdMarks.sort(byTime));
    if (rsiMarks.length) LC.createSeriesMarkers(rsi, rsiMarks.sort(byTime));

    const n = c.d.length;
    if (!daily) {
      chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - (state.tf === 'W' ? 104 : 60)), to: n - 1 + 3 });
      return;
    }
    const from = new Date(c.d[n - 1]);
    from.setDate(from.getDate() - state.range);
    const fromStr = from.toISOString().slice(0, 10);
    let i0 = c.d.findIndex((t) => t >= fromStr);
    if (i0 < 0) i0 = 0;
    chart.timeScale().setVisibleLogicalRange({ from: i0, to: n - 1 + 10 });  // room on the right for labels
  }

  // ------------------------------------------------------------ Ask Claude
  function buildQuestion() {
    const cur = state.current;
    if (!cur) return '';
    const a = cur.a, v = a.val || {}, p = cur.params || {};
    const kind = cur.kind === 'crypto' ? 'cryptocurrency' : cur.kind === 'global' ? 'market' : 'stock';
    const lines = [];
    lines.push(`I'm looking at ${a.name} (${a.sym}), a ${kind}${a.sector ? ' in ' + a.sector : ''}, in my automated technical scanner (daily candles).`);
    lines.push(`Price: ${fmtPrice(a.price, a.cur)} (${fmtPct(a.chg)}). Scanner score: ${a.score > 0 ? '+' : ''}${a.score} on a -100..+100 scale = ${a.label}. Last candle: ${a.bar}.`);
    if (a.inverse) lines.push('Note: this normally rises when stocks fall, so a bullish reading here is a bearish sign for the stock market.');
    if (a.forming) lines.push('Its market is open now, so the last candle is not finished.');
    lines.push('');
    lines.push('Signals that fired (points added to the score):');
    for (const s of a.sig) lines.push(`- [${s.pts > 0 ? '+' : ''}${s.pts}] ${s.cat}: ${s.text}`);
    lines.push('');
    const k = [];
    if (v.rsi != null) k.push(`RSI(14) ${v.rsi}`);
    if (v.sma_fast != null) k.push(`${p.sma_fast || 50}-day SMA ${fmtPrice(v.sma_fast, a.cur)}`);
    if (v.sma_slow != null) k.push(`${p.sma_slow || 200}-day SMA ${fmtPrice(v.sma_slow, a.cur)}`);
    if (v.macd != null) k.push(`MACD ${v.macd} vs signal ${v.macd_signal}`);
    if (v.volume_ratio != null) k.push(`volume ${v.volume_ratio}x its 20-day average`);
    if (v.bb_lower != null) k.push(`Bollinger Bands ${fmtPrice(v.bb_lower, a.cur)} to ${fmtPrice(v.bb_upper, a.cur)}`);
    if (k.length) lines.push('Key numbers: ' + k.join('; ') + '.');
    const c = cur.daily;
    if (c && c.c && c.c.length) {
      const n = c.c.length, from = Math.max(0, n - 30);
      const closes = c.c.slice(from).map((x) => +x.toPrecision(5));
      lines.push(`Last ${closes.length} daily closes (${c.d[from]} to ${c.d[n - 1]}): ${closes.join(', ')}.`);
      const yr = c.c.slice(Math.max(0, n - 252));
      lines.push(`52-week range: ${fmtPrice(Math.min(...yr), a.cur)} to ${fmtPrice(Math.max(...yr), a.cur)}.`);
    }
    if (a.setup) {
      const t = (a.setup.targets || []).map((x) => `${x.label} ${fmtPrice(x.v, a.cur)} (${x.pct > 0 ? '+' : ''}${x.pct}%)`).join('; ');
      lines.push(`The scanner flags a ${a.setup.dir === 'bull' ? 'bullish' : 'bearish'} setup (${a.setup.ids.map(shortName).join(', ')})${a.setup.against_trend ? ' that goes against the main trend' : ''}.` + (t ? ` Levels: ${t}.` : ''));
    }
    lines.push('');
    lines.push(`In plain language, explain exactly why this chart looks ${a.score >= 0 ? 'bullish' : 'bearish'} (or not), which of these signals matter most and why, ` +
      'what would invalidate the setup, and which price levels to watch. Point out any conflicting signals. ' +
      'This is for my own education, not financial advice.');
    return lines.join('\n');
  }

  // ------------------------------------------------------------ routing
  function route() {
    const h = decodeURIComponent(location.hash.slice(1));
    const [kind, key] = h.split('/');
    if (KINDS.includes(kind)) {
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
    $('tfs').addEventListener('click', (e) => {
      const b = e.target.closest('button');
      if (!b) return;
      state.tf = b.dataset.tf;
      localStorage.setItem('tf', state.tf);
      renderChart();
    });
    $('askBtn').addEventListener('click', () => {
      const q = buildQuestion();
      if (!q) return;
      window.open('https://claude.ai/new?q=' + encodeURIComponent(q), '_blank', 'noopener');
      $('askNote').textContent = 'If the question is not filled in on Claude, tap "Copy question" and paste it.';
    });
    $('copyBtn').addEventListener('click', async () => {
      const q = buildQuestion();
      if (!q) return;
      try { await navigator.clipboard.writeText(q); $('askNote').textContent = 'Copied. Open the Claude app and paste it.'; }
      catch (e) { $('askNote').textContent = 'Could not copy on this device.'; }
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
        await Promise.all(KINDS.map(load));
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
    await Promise.all(KINDS.map(load));
    route();
    if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
  }

  init();
})();
