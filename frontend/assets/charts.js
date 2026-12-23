/* AI_EDU 门户图表：纯 SVG 生成，随主题变量自动适配深浅色 */
(() => {
  'use strict';

  const A = window.AIEDU;
  const esc = A.esc;
  const charts = {};

  function niceStep(raw) {
    if (!(raw > 0)) return 1;
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const norm = raw / mag;
    const nice = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10;
    return nice * mag;
  }

  /** 近 N 天学习活动堆叠柱状图；opts.drillHref(date) 返回下钻链接时柱形可点击 */
  charts.activity = (series, opts = {}) => {
    const data = Array.isArray(series) ? series : [];
    const W = 680;
    const H = 232;
    const padL = 38;
    const padR = 14;
    const padT = 16;
    const padB = 30;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const totals = data.map((d) => (d.code_commit || 0) + (d.build_test || 0));
    const peak = Math.max(0, ...totals);
    const ticks = 4;
    const step = niceStep(peak / ticks);
    const top = step * ticks;
    const n = data.length || 1;
    const groupW = plotW / n;
    const barW = Math.max(6, Math.min(24, groupW * 0.5));
    const baseY = padT + plotH;

    let out = `<svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="近 14 天学习信号趋势">`;
    for (let i = 0; i <= ticks; i += 1) {
      const y = padT + plotH * (1 - i / ticks);
      const val = Math.round(step * i);
      out += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" class="chart-grid"/>`;
      out += `<text x="${padL - 8}" y="${y + 3.5}" text-anchor="end" class="chart-axis">${val}</text>`;
    }

    const labelEvery = n <= 7 ? 1 : Math.ceil(n / 5);
    data.forEach((d, i) => {
      const total = totals[i];
      const cx = padL + groupW * (i + 0.5);
      const x = cx - barW / 2;
      const commits = d.code_commit || 0;
      const builds = d.build_test || 0;
      const dateLabel = String(d.date || '').slice(5);
      if (total > 0) {
        const commitH = (commits / top) * plotH;
        const buildH = (builds / top) * plotH;
        const gap = commits > 0 && builds > 0 && commitH > 3 && buildH > 3 ? 2 : 0;
        const href = typeof opts.drillHref === 'function' ? opts.drillHref(d.date) : '';
        const tip = `${d.date}：代码提交 ${commits} · 构建测试 ${builds}${href ? '（点击下钻当日信号）' : ''}`;
        const inner = `<title>${esc(tip)}</title>` +
          (builds > 0 ? `<rect x="${x}" y="${baseY - commitH - buildH}" width="${barW}" height="${Math.max(2, buildH - gap)}" rx="3" class="chart-bar-2"/>` : '') +
          (commits > 0 ? `<rect x="${x}" y="${baseY - commitH}" width="${barW}" height="${Math.max(2, commitH)}" rx="3" class="chart-bar-1"/>` : '');
        out += href
          ? `<a class="chart-drill" href="${esc(href)}" aria-label="${esc(tip)}"><g class="chart-bar-group">${inner}</g></a>`
          : `<g class="chart-bar-group">${inner}</g>`;
      }
      if (i % labelEvery === 0) {
        out += `<text x="${cx}" y="${H - 9}" text-anchor="middle" class="chart-axis">${esc(dateLabel)}</text>`;
      }
    });

    if (peak === 0) {
      out += `<text x="${padL + plotW / 2}" y="${padT + plotH / 2}" text-anchor="middle" class="chart-empty">最近 14 天暂无派生信号</text>`;
    }
    out += '</svg>';
    return out;
  };

  /** 环形占比图（带图例）；条目提供 href 时可点击下钻 */
  charts.donut = (items, opts = {}) => {
    const list = (items || []).map((it) => ({
      value: Number(it.value) || 0,
      label: it.label,
      color: it.color || '--brand',
      href: it.href || '',
    }));
    const total = list.reduce((sum, it) => sum + it.value, 0);
    const r = 52;
    const C = 2 * Math.PI * r;
    let segs = '';
    let acc = 0;
    list.forEach((it) => {
      if (!it.value || total <= 0) return;
      const len = (it.value / total) * C;
      const pct = Math.round((it.value / total) * 100);
      const tip = `${it.label}：${it.value}（${pct}%）${it.href ? ' · 点击下钻' : ''}`;
      const circle = `<circle cx="70" cy="70" r="${r}" fill="none" stroke="var(${it.color})" stroke-width="17" stroke-dasharray="${len} ${Math.max(0, C - len)}" stroke-dashoffset="${-acc}" transform="rotate(-90 70 70)"><title>${esc(tip)}</title></circle>`;
      segs += it.href
        ? `<a class="donut-seg" href="${esc(it.href)}" aria-label="${esc(tip)}">${circle}</a>`
        : circle;
      acc += len;
    });
    if (!segs) {
      segs = `<circle cx="70" cy="70" r="${r}" fill="none" stroke="var(--surface-3)" stroke-width="17"/>`;
    }
    const legend = list.map((it) => {
      const pct = total > 0 ? Math.round((it.value / total) * 100) : 0;
      const tag = it.href ? 'a' : 'div';
      const attrs = it.href ? ` href="${esc(it.href)}"` : '';
      return `<${tag} class="donut-legend-row${it.href ? ' is-link' : ''}"${attrs} title="${esc(it.label)}：${it.value}（${pct}%）${it.href ? ' · 点击下钻' : ''}">
        <span class="legend-dot" style="background:var(${it.color})"></span>
        <span class="legend-label">${esc(it.label)}</span>
        <span class="legend-val">${A.fmtNum(it.value)}</span>
        <span class="legend-pct">${total > 0 ? pct + '%' : '—'}</span>
        ${it.href ? `<span class="donut-go">${A.icon('chevronRight')}</span>` : ''}
      </${tag}>`;
    }).join('');
    return `
      <div class="donut-wrap">
        <svg viewBox="0 0 140 140" class="donut-svg" role="img" aria-label="${esc(opts.ariaLabel || '分布占比')}">
          ${segs}
          <text x="70" y="67" text-anchor="middle" class="donut-total">${A.fmtNum(total)}</text>
          <text x="70" y="84" text-anchor="middle" class="donut-cap">${esc(opts.centerLabel || '总计')}</text>
        </svg>
        <div class="donut-legend">${legend}</div>
      </div>`;
  };

  /** 得分环（考试结果） */
  charts.scoreRing = (score, max) => {
    const pct = max > 0 ? Math.max(0, Math.min(1, score / max)) : 0;
    const r = 46;
    const C = 2 * Math.PI * r;
    const dash = pct * C;
    const color = pct >= 0.6 ? '--green' : pct >= 0.3 ? '--amber' : '--red';
    return `
      <svg viewBox="0 0 120 120" class="score-ring" role="img" aria-label="得分 ${score} / ${max}">
        <circle cx="60" cy="60" r="${r}" fill="none" stroke="var(--surface-3)" stroke-width="11"/>
        <circle cx="60" cy="60" r="${r}" fill="none" stroke="var(${color})" stroke-width="11" stroke-linecap="round"
          stroke-dasharray="${dash} ${C - dash}" transform="rotate(-90 60 60)"/>
        <text x="60" y="62" text-anchor="middle" class="ring-score">${esc(score)}</text>
        <text x="60" y="80" text-anchor="middle" class="ring-max">/ ${esc(max)} 分</text>
      </svg>`;
  };

  /** 水平占比条（单行） */
  charts.miniBar = (segments) => {
    const total = segments.reduce((s, x) => s + (Number(x.value) || 0), 0) || 1;
    return `<div class="mini-bar">${segments.map((s) => `<span style="width:${((Number(s.value) || 0) / total) * 100}%;background:var(${s.color || '--brand'})" title="${esc(s.label)}：${s.value}"></span>`).join('')}</div>`;
  };

  A.charts = charts;
})();
