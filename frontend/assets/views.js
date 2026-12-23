/* AI_EDU 门户页面视图（零依赖，纯原生 DOM）：总览 → 账号/仓库/信号/事件/测评 全链路下钻 */
(() => {
  'use strict';

  const A = window.AIEDU;
  const esc = A.esc;
  const icon = A.icon;
  const charts = A.charts;
  const views = {};

  // ---------- 通用片段 ----------
  function cardHead({ title, desc = '', iconName = '', right = '' }) {
    return `<div class="card-head">
      <div class="card-head-main">
        ${iconName ? `<span class="card-icon">${icon(iconName)}</span>` : ''}
        <div>
          <h3 class="card-title">${esc(title)}</h3>
          ${desc ? `<p class="card-desc">${esc(desc)}</p>` : ''}
        </div>
      </div>
      ${right ? `<div class="card-head-right">${right}</div>` : ''}
    </div>`;
  }

  function emptyState(iconName, title, desc, actionHtml = '') {
    return `<div class="empty-state">
      <span class="empty-icon">${icon(iconName)}</span>
      <strong>${esc(title)}</strong>
      <p>${esc(desc)}</p>
      ${actionHtml}
    </div>`;
  }

  function errorCard(message) {
    return `<div class="error-box"><strong>加载失败：</strong>${esc(message)}</div>`;
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function metaGrid(rows) {
    return `<div class="meta-grid">${rows.map((r) => `<div class="${r.wide ? 'span-2' : ''}"><span class="meta-label">${esc(r.label)}</span>${r.html}</div>`).join('')}</div>`;
  }

  function miniStat(label, value, tone = 'blue', hint = '') {
    return `<div class="mini-stat tone-${tone}"><span class="mini-stat-label">${esc(label)}</span><strong class="mini-stat-value">${value}</strong>${hint ? `<span class="mini-stat-hint">${esc(hint)}</span>` : ''}</div>`;
  }

  // ---------- 下钻链接与实体片段 ----------
  const repoHash = (repo, suffix = '') => A.repoHash(repo, suffix);
  const accountHash = (account) => A.accountHash(account);

  function entityRepo(repo, { external = true } = {}) {
    if (!repo) return '—';
    const link = `<a class="entity-link mono" href="${esc(repoHash(repo))}" title="查看仓库 ${esc(repo)}">${esc(repo)}</a>`;
    const ext = external ? ` <a class="inline-ext" href="${esc(A.giteaUrl(repo))}" target="_blank" rel="noopener" title="在 Gitea 打开" aria-label="在 Gitea 打开">${icon('external')}</a>` : '';
    return link + ext;
  }

  function entityAccount(account, amap, { sub = true, link = true } = {}) {
    if (!account) return '—';
    const info = (amap && amap[account]) || {};
    const name = info.display_name || account;
    const nameHtml = link
      ? `<a class="entity-link" href="${esc(accountHash(account))}" title="查看账号 ${esc(account)}">${esc(name)}</a>`
      : `<strong>${esc(name)}</strong>`;
    const bits = [];
    if (info.display_name && info.display_name !== account) bits.push(account);
    if (info.student_no) bits.push(info.student_no);
    return `${nameHtml}${sub && bits.length ? `<div class="cell-sub">${esc(bits.join(' · '))}</div>` : ''}`;
  }

  function avatar(account, name, tone = 'blue') {
    const initial = String(name || account || '?').trim().slice(0, 1).toUpperCase() || '?';
    return `<span class="avatar tone-${tone}">${esc(initial)}</span>`;
  }

  function filterChip(label, value, clearKey, extra = '') {
    return `<span class="filter-chip">
      <span class="filter-chip-label">${esc(label)}</span>
      <span class="filter-chip-value">${esc(value)}</span>
      ${extra}
      <button type="button" class="chip-x" data-clear="${esc(clearKey)}" aria-label="清除筛选 ${esc(label)}">${icon('close')}</button>
    </span>`;
  }

  function bindChipClear(root, handler) {
    root.querySelectorAll('.chip-x').forEach((btn) => {
      btn.addEventListener('click', () => handler(btn.dataset.clear));
    });
  }

  function verdictTone(verdict) {
    return verdict === 'PASS' ? 'green' : verdict === 'FAIL' ? 'red' : verdict === 'UNDETERMINED' ? 'amber' : 'muted';
  }

  function verdictDonutItems(verdicts) {
    const map = {};
    (verdicts || []).forEach((v) => { map[v.verdict] = v.count; });
    return [
      { label: 'PASS 通过', value: map.PASS || 0, color: '--green' },
      { label: 'FAIL 失败', value: map.FAIL || 0, color: '--red' },
      { label: 'UNDETERMINED', value: map.UNDETERMINED || 0, color: '--amber' },
    ];
  }

  function runStatusTag(status) {
    const cls = status === 'passed' ? 'badge-pass' : status === 'failed' ? 'badge-fail' : 'badge-undetermined';
    return `<span class="badge ${cls}">${esc(status || 'unknown')}</span>`;
  }

  // ============================================================
  // 总览
  // ============================================================
  views.overview = {
    async render(root, ctx) {
      const [ovRes, healthRes, readyRes, vlabRes] = await Promise.allSettled([
        A.fetchOverview(true),
        A.api('/healthz'),
        A.api('/ai-edu/readyz'),
        A.api('/vlab/healthz'),
      ]);
      if (ovRes.status !== 'fulfilled') throw ovRes.reason;
      if (ctx.stale()) return;
      const ov = ovRes.value;
      const c = ov.counts;
      const accounts = ov.accounts || [];
      const amap = A.accountMap(accounts);
      const healthOk = healthRes.status === 'fulfilled' && healthRes.value && healthRes.value.status === 'ok';
      const readyOk = readyRes.status === 'fulfilled' && readyRes.value && readyRes.value.status === 'ready';
      const readyDb = readyOk ? String(readyRes.value.db || '').replace('postgres', 'PostgreSQL').replace('sqlite', 'SQLite') : '';
      const vlabVal = vlabRes.status === 'fulfilled' ? vlabRes.value : null;
      const vlabText = typeof vlabVal === 'string' ? vlabVal : JSON.stringify(vlabVal || '');
      const vlabOk = vlabRes.status === 'fulfilled' && /ok|running|healthy/i.test(vlabText);
      const personal = !!(ov.scope && ov.scope.personal);
      const me = A.state.user || {};
      const canOps = A.can('ops.read');
      const canAllAccounts = A.can('accounts.read.all');

      const activity = ov.daily_activity || [];
      const sum = (key) => activity.reduce((s, d) => s + (d[key] || 0), 0);
      const commitSum = sum('code_commit');
      const buildSum = sum('build_test');
      const verdictItems = verdictDonutItems(ov.verdicts).map((it) => ({
        ...it,
        href: `#/assessments?verdict=${encodeURIComponent(it.label.split(' ')[0])}`,
      }));

      const accountKpi = personal
        ? {
            label: '本人账号',
            value: c.identities,
            hint: me.student_no ? `学号 ${me.student_no}` : '实名身份映射',
            ico: 'users',
            tone: 'violet',
            href: me.account ? `#/account/${encodeURIComponent(me.account)}` : '#/overview',
            drill: '查看本人学习账号',
          }
        : {
            label: '实名账号',
            value: c.identities,
            hint: '邮箱 → 学号映射',
            ico: 'users',
            tone: 'violet',
            href: '#/accounts',
            drill: '查看学习账号',
          };
      const kpis = [
        { label: '事件总数', value: c.events, hint: '只追加 events 表', ico: 'stream', tone: 'blue', href: '#/events', drill: '查看事件流' },
        { label: '标准信号', value: c.signals, hint: '事件派生 · 幂等去重', ico: 'activity', tone: 'teal', href: '#/signals', drill: '查看学习信号' },
        accountKpi,
        { label: '自动测评', value: c.assessments, hint: 'PASS / FAIL / 未判定', ico: 'shield', tone: 'amber', href: '#/assessments', drill: '查看测评记录' },
        { label: '考试提交', value: c.exam_submissions, hint: `题库 ${c.exam_questions} 题`, ico: 'exam', tone: 'green', href: '#/exam', drill: '进入在线考试' },
      ];

      const recentSignals = ov.recent_signals || [];
      const feed = recentSignals.length
        ? `<div class="feed">${recentSignals.map((s, i) => `
            <button type="button" class="feed-item feed-btn" data-sig-open="${i}" title="查看信号详情">
              <span class="feed-mark ${s.signal_type === 'code_commit' ? 'is-blue' : 'is-teal'}"></span>
              <span class="feed-main">
                <span class="feed-title">${A.typeBadge(s.signal_type)} <strong>${esc(A.accountName(s.account, amap))}</strong> <span class="muted">·</span> <span class="mono">${esc(s.repo)}</span></span>
                <span class="feed-meta">${esc(A.signalSummary(s))}</span>
              </span>
              <span class="feed-time" title="${esc(A.fmtFull(s.occurred_at))}">${esc(A.relative(s.occurred_at))}</span>
            </button>`).join('')}</div>`
        : emptyState('activity', '暂无学习信号', '在 Gitea 推送代码或触发一次 CI，信号会在这里出现。', '<a class="btn btn-soft btn-sm" href="/" target="_blank" rel="noopener">打开 Gitea</a>');

      const recentAssess = ov.recent_assessments || [];
      const recentAssessHtml = recentAssess.length
        ? `<div class="feed">${recentAssess.map((a, i) => `
            <button type="button" class="feed-item feed-btn" data-as-open="${i}" title="查看测评详情">
              <span class="feed-time" title="${esc(A.fmtFull(a.created_at))}">${esc(A.relative(a.created_at))}</span>
              <span class="feed-main">
                <span class="feed-title">${A.verdictBadge(a.verdict)} <strong>${esc(A.accountName(a.account, amap))}</strong> <span class="muted">·</span> ${esc(a.assignment || '—')}</span>
                <span class="feed-meta mono">${esc(a.repo || a.assessment_id)}</span>
              </span>
            </button>`).join('')}</div>`
        : emptyState('shield', '暂无测评记录', personal ? '教师发布测评结论后会显示在这里。' : '到「自动测评」页运行一次三态判分演示，结论会实时落库。', personal ? '<a class="btn btn-soft btn-sm" href="#/assessments">查看测评记录</a>' : '<a class="btn btn-soft btn-sm" href="#/assessments">去测评演示</a>');

      const repoRows = (ov.repos || []).slice(0, 6).map((r) => {
        const total = r.commits + r.builds || 1;
        const commitPct = Math.round((r.commits / total) * 100);
        return `<tr>
          <td>${entityRepo(r.repo)}</td>
          <td><span class="num-pill blue">${r.commits}</span></td>
          <td><span class="num-pill teal">${r.builds}</span></td>
          <td><span class="num-pill muted">${r.signals}</span></td>
          <td class="repo-bar-cell">${charts.miniBar([{ label: '提交', value: r.commits, color: '--brand' }, { label: 'CI', value: r.builds, color: '--teal' }])}<div class="cell-sub">提交 ${commitPct}% · CI ${100 - commitPct}%</div></td>
          <td class="nowrap muted" title="${esc(A.fmtFull(r.last_at))}">${esc(A.relative(r.last_at))}</td>
          <td class="nowrap"><a class="link-arrow" href="${esc(repoHash(r.repo))}">下钻 ${icon('chevronRight')}</a></td>
        </tr>`;
      }).join('');

      const topAccounts = accounts.filter((a) => (a.signals || 0) + (a.assessments || 0) > 0).slice(0, 6);
      const accountList = topAccounts.length
        ? `<div class="people-list">${topAccounts.map((a) => `
            <a class="person-row" href="${esc(accountHash(a.account))}">
              ${avatar(a.account, a.display_name || a.account, 'violet')}
              <span class="person-main">
                <strong>${esc(a.display_name || a.account)}</strong>
                <small>${esc(a.account)}${a.student_no ? ` · ${esc(a.student_no)}` : ''}</small>
              </span>
              <span class="person-metrics">
                <span><b>${A.fmtNum(a.signals)}</b>信号</span>
                <span><b>${A.fmtNum(a.assessments || 0)}</b>测评</span>
              </span>
              <span class="person-go">${icon('chevronRight')}</span>
            </a>`).join('')}</div>`
        : emptyState('users', '暂无活跃账号', '学生推送代码并完成实名绑定后，会出现在这里。');

      root.innerHTML = `
        <section class="hero-card hero-compact">
          <div class="hero-main">
            <span class="hero-eyebrow"><span class="pulse-dot"></span>${personal ? `学生工作台 · ${esc(me.display_name || me.username || '')}` : 'AI_EDU · 学习工程平台'}</span>
            <h2>${personal ? '我的学习足迹：代码提交、CI 结果与测评结论一览' : '让每一次代码提交，都成为可追溯的学习信号'}</h2>
            <p>${personal ? '当前仅展示与本人学习账号（' + esc(me.account || me.username || '—') + '）关联的事件、信号、仓库与测评数据；其他同学的数据不可见。' : '事件溯源驱动 · 三态自动判分 · 可观测运维 —— 覆盖代码托管、持续集成、自动测评与在线考试的完整教学闭环。'}</p>
            <div class="status-row">
              ${A.statusChip('AI_EDU 服务', healthOk, healthOk ? '正常' : '异常')}
              ${A.statusChip('数据库', readyOk, readyOk ? readyDb : '不可用')}
              ${A.statusChip('optics-vlab', vlabOk, vlabOk ? '正常' : '异常')}
            </div>
          </div>
          <div class="hero-side">
            <div class="hero-actions">
              <a class="btn btn-white btn-primary-hero" href="#/signals">查看学习信号 ${icon('arrowRight')}</a>
              <a class="btn btn-glass" href="/" target="_blank" rel="noopener">${icon('git')} Gitea 代码托管</a>
              ${canOps ? `<a class="btn btn-glass" href="/monitor/" target="_blank" rel="noopener">${icon('server')} Grafana 大盘</a>` : ''}
            </div>
            <span class="hero-note">数据实时读取同源 API；下方卡片、图表均可点击下钻，最近更新 ${esc(A.fmtTime(new Date().toISOString()))}</span>
          </div>
        </section>

        <section class="kpi-grid">
          ${kpis.map((k) => `
            <a class="kpi kpi-link tone-${k.tone}" href="${k.href}" title="${esc(k.drill)}">
              <span class="kpi-top"><span class="kpi-icon">${icon(k.ico)}</span><span class="kpi-label">${esc(k.label)}</span><span class="kpi-arrow">${icon('arrowRight')}</span></span>
              <span class="kpi-value">${A.fmtNum(k.value)}</span>
              <span class="kpi-hint">${esc(k.hint)}</span>
            </a>`).join('')}
        </section>

        <section class="grid-charts">
          <div class="card">
            ${cardHead({
              title: '近 14 天学习活动',
              desc: `近 14 天代码提交 ${commitSum} 次 · 构建测试 ${buildSum} 次（按信号发生时间统计，点击柱形下钻当日信号）`,
              iconName: 'activity',
              right: '<div class="legend-inline"><span><i class="legend-swatch swatch-1"></i>code_commit</span><span><i class="legend-swatch swatch-2"></i>build_test</span></div><a class="btn btn-soft btn-sm" href="#/signals">全部信号</a>',
            })}
            <div class="chart-box">${charts.activity(activity, { drillHref: (date) => `#/signals?date=${encodeURIComponent(date)}` })}</div>
          </div>
          <div class="card">
            ${cardHead({
              title: '测评结论分布',
              desc: '三态判分：判不了 ≠ 判错；点击图例下钻对应结论',
              iconName: 'shield',
              right: '<a class="btn btn-soft btn-sm" href="#/assessments">测评页</a>',
            })}
            ${charts.donut(verdictItems, { centerLabel: '次测评', ariaLabel: '测评结论分布' })}
          </div>
        </section>

        <section class="grid-2">
          <div class="card">
            ${cardHead({ title: '最新动态', desc: '最近派生的学习信号，点击查看详情', iconName: 'zap', right: '<a class="btn btn-soft btn-sm" href="#/events">事件流</a>' })}
            ${feed}
          </div>
          <div class="card">
            ${cardHead({ title: '最近自动测评', desc: '三态结论与人工复核标记', iconName: 'check', right: '<a class="btn btn-soft btn-sm" href="#/assessments">全部测评</a>' })}
            ${recentAssessHtml}
          </div>
        </section>

        <section class="grid-repos">
          <div class="card">
            ${cardHead({
              title: personal ? '我参与的仓库' : '活跃仓库',
              desc: personal ? `共 ${ov.repos.length} 个本人参与过的仓库（仅统计本人数据），点击进入下钻详情` : `共 ${ov.repos.length} 个产生过学习信号的仓库，点击仓库名进入下钻详情`,
              iconName: 'repo',
              right: '<a class="btn btn-soft btn-sm" href="#/repos">代码与 CI</a>',
            })}
            ${(ov.repos || []).length ? `
              <div class="table-wrap">
                <table>
                  <thead><tr><th>仓库</th><th>提交</th><th>CI</th><th>信号</th><th>提交 / CI 占比</th><th>最近活动</th><th></th></tr></thead>
                  <tbody>${repoRows}</tbody>
                </table>
              </div>` : emptyState('repo', '暂无仓库活动', '在 Gitea 创建仓库并推送代码后，活动会汇总到这里。')}
          </div>
          <div class="card">
            ${cardHead({
              title: personal ? '我的账号' : '活跃账号',
              desc: personal ? '仅显示本人实名账号与学习统计' : '按最近活动排序，点击进入账号下钻',
              iconName: 'users',
              right: canAllAccounts ? '<a class="btn btn-soft btn-sm" href="#/accounts">全部账号</a>' : '',
            })}
            ${accountList}
          </div>
        </section>`;

      root.querySelectorAll('[data-sig-open]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const sig = recentSignals[Number(btn.dataset.sigOpen)];
          if (sig) openSignalDrawer(sig, amap);
        });
      });
      root.querySelectorAll('[data-as-open]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const item = recentAssess[Number(btn.dataset.asOpen)];
          if (item) openAssessmentDrawer(item);
        });
      });
    },
  };

  // ============================================================
  // 学习账号（列表）
  // ============================================================
  views.accounts = {
    async render(root, ctx) {
      const [data, ov] = await Promise.all([A.api('/api/v1/accounts'), A.fetchOverview()]);
      if (ctx.stale()) return;
      const items = data.items || [];
      const amap = A.accountMap(items);
      const activeCount = items.filter((a) => (a.signals || 0) + (a.assessments || 0) > 0).length;
      let query = '';
      let filtered = items.slice();

      const applyFilter = () => {
        const q = query.trim().toLowerCase();
        filtered = items.filter((a) => {
          if (!q) return true;
          return [a.account, a.display_name, a.student_no, a.email].filter(Boolean).join(' ').toLowerCase().includes(q);
        });
      };

      const renderRows = () => {
        const tbody = root.querySelector('#acc-tbody');
        const shown = root.querySelector('#acc-shown');
        if (shown) shown.textContent = `显示 ${filtered.length} / ${items.length} 个账号`;
        if (!filtered.length) {
          tbody.innerHTML = `<tr><td colspan="9">${emptyState('users', items.length ? '没有符合条件的账号' : '暂无学习账号', items.length ? '尝试更换学号、姓名或账号关键词。' : '学生完成实名绑定后，账号会出现在这里。', '<a class="btn btn-soft btn-sm" href="#/overview">返回总览</a>')}</td></tr>`;
          return;
        }
        tbody.innerHTML = filtered.map((a) => `
          <tr>
            <td>
              <span class="person-cell">
                ${avatar(a.account, a.display_name || a.account, 'violet')}
                <span class="person-main">
                  ${entityAccount(a.account, amap, { sub: true })}
                </span>
              </span>
            </td>
            <td class="mono">${a.student_no ? esc(a.student_no) : '<span class="muted">—</span>'}</td>
            <td class="mono muted">${a.email ? esc(a.email) : '—'}</td>
            <td><span class="num-pill muted">${A.fmtNum(a.repos)}</span></td>
            <td><span class="num-pill blue">${A.fmtNum(a.commits)}</span></td>
            <td><span class="num-pill teal">${A.fmtNum(a.builds)}</span></td>
            <td><span class="num-pill violet">${A.fmtNum(a.assessments || 0)}</span></td>
            <td class="nowrap muted" title="${esc(A.fmtFull(a.last_at))}">${a.last_at ? esc(A.relative(a.last_at)) : '—'}</td>
            <td class="nowrap"><a class="link-arrow" href="${esc(accountHash(a.account))}">下钻 ${icon('chevronRight')}</a></td>
          </tr>`).join('');
      };

      root.innerHTML = `
        <section class="stat-strip">
          ${miniStat('账号总数', A.fmtNum(items.length), 'violet', 'identities 实名映射')}
          ${miniStat('活跃账号', A.fmtNum(activeCount), 'blue', '有信号或测评记录')}
          ${miniStat('参与仓库', A.fmtNum((ov.repos || []).length), 'teal', '产生过学习信号')}
          ${miniStat('自动测评', A.fmtNum(ov.counts.assessments), 'amber', 'PASS / FAIL / 未判定')}
        </section>

        <div class="card">
          ${cardHead({
            title: '账号列表',
            desc: '实名信息来自 identities 表，统计随信号与测评实时聚合；点击账号进入下钻详情',
            iconName: 'users',
            right: '<span class="muted small" id="acc-shown"></span>',
          })}
          <div class="toolbar">
            <div class="search-box">
              ${icon('search')}
              <input id="acc-search" type="search" placeholder="搜索账号 / 姓名 / 学号 / 邮箱">
            </div>
            <span class="hint-inline">${icon('info')} 下钻后可查看该账号的 14 天趋势、参与仓库、最近信号与测评</span>
          </div>
          <div class="table-wrap" style="margin-top:14px">
            <table>
              <thead><tr><th>账号</th><th>学号</th><th>邮箱</th><th>仓库</th><th>提交</th><th>CI</th><th>测评</th><th>最近活动</th><th></th></tr></thead>
              <tbody id="acc-tbody"></tbody>
            </table>
          </div>
        </div>`;

      applyFilter();
      renderRows();
      root.querySelector('#acc-search').addEventListener('input', (e) => {
        query = e.target.value;
        applyFilter();
        renderRows();
      });
    },
  };

  // ============================================================
  // 账号详情（下钻页）
  // ============================================================
  views.account = {
    async render(root, ctx) {
      const account = ctx.rest[0] || '';
      const crumb = [{ label: '学习账号', href: '#/accounts' }, { label: account || '账号详情' }];
      if (!account) {
        A.go('accounts', { replace: true });
        return;
      }
      let data;
      try {
        data = await A.api(`/api/v1/accounts/${encodeURIComponent(account)}`);
      } catch (err) {
        if (ctx.stale()) return;
        if (/not found/i.test(err.message || '')) {
          A.setHeader({ title: '账号不存在', subtitle: `未找到账号 @${account} 的实名或学习记录`, crumb });
          root.innerHTML = `<div class="card">${emptyState('users', '未找到该账号', `账号「${account}」尚未实名绑定，也没有学习信号或测评记录。`, '<a class="btn btn-soft btn-sm" href="#/accounts">返回账号列表</a>')}</div>`;
          return;
        }
        throw err;
      }
      if (ctx.stale()) return;

      const id = data.identity || { account };
      const name = id.display_name || account;
      const counts = data.counts || {};
      const amap = { [account]: { account, display_name: id.display_name, student_no: id.student_no } };
      A.setHeader({
        title: name,
        subtitle: `账号 @${account} · 实名信息、活动趋势、参与仓库与测评记录`,
        crumb: [{ label: '学习账号', href: '#/accounts' }, { label: name }],
      });

      const verdictItems = verdictDonutItems(data.verdicts).map((it) => ({
        ...it,
        href: `#/assessments?account=${encodeURIComponent(account)}&verdict=${encodeURIComponent(it.label.split(' ')[0])}`,
      }));
      const verdictTotal = (data.verdicts || []).reduce((s, v) => s + v.count, 0);

      const repoRows = (data.repos || []).length
        ? data.repos.map((r) => `
            <tr>
              <td>${entityRepo(r.repo)}<div class="cell-sub">最近 ${esc(A.relative(r.last_at))}</div></td>
              <td><span class="num-pill blue">${r.commits}</span></td>
              <td><span class="num-pill teal">${r.builds}</span></td>
              <td><span class="num-pill muted">${r.signals}</span></td>
              <td class="nowrap"><a class="link-arrow" href="${esc(repoHash(r.repo))}">下钻 ${icon('chevronRight')}</a></td>
            </tr>`).join('')
        : `<tr><td colspan="5">${emptyState('repo', '暂无参与仓库', '该账号还没有产生学习信号的仓库。')}</td></tr>`;

      const recentSignals = data.recent_signals || [];
      const signalRows = recentSignals.length
        ? recentSignals.map((s, i) => `
            <tr>
              <td class="nowrap mono muted" title="${esc(A.fmtFull(s.occurred_at))}">${esc(A.fmtTime(s.occurred_at))}</td>
              <td>${A.typeBadge(s.signal_type)}</td>
              <td>${entityRepo(s.repo)}</td>
              <td class="cell-ellipsis" title="${esc(A.signalSummary(s))}">${esc(A.signalSummary(s))}</td>
              <td class="nowrap"><button class="btn btn-soft btn-sm" data-sig-open="${i}" type="button">查看</button></td>
            </tr>`).join('')
        : `<tr><td colspan="5">${emptyState('activity', '暂无学习信号', '推送代码或触发 CI 后，信号会出现在这里。')}</td></tr>`;

      const recentAssess = data.recent_assessments || [];
      const assessRows = recentAssess.length
        ? recentAssess.map((a, i) => `
            <tr>
              <td class="nowrap mono muted" title="${esc(A.fmtFull(a.created_at))}">${esc(A.fmtTime(a.created_at))}</td>
              <td>${A.verdictBadge(a.verdict)}</td>
              <td>${esc(a.assignment || '—')}<div class="cell-sub mono">${esc(a.repo || '—')}</div></td>
              <td class="nowrap"><button class="btn btn-soft btn-sm" data-as-open="${i}" type="button">查看</button></td>
            </tr>`).join('')
        : `<tr><td colspan="4">${emptyState('shield', '暂无测评记录', '该账号还没有自动测评结论。', `<a class="btn btn-soft btn-sm" href="#/assessments?account=${encodeURIComponent(account)}">查看测评页</a>`)}</td></tr>`;

      root.innerHTML = `
        <section class="card detail-head">
          <div class="detail-head-main">
            <span class="detail-mark tone-violet">${avatar(account, name, 'violet').replace(/^<span class="avatar[^"]*">|<\/span>$/g, '')}</span>
            <div class="detail-title">
              <div class="detail-tags">
                <span class="tag tag-muted">学习账号</span>
                ${id.student_no ? `<span class="tag tag-green">学号 ${esc(id.student_no)}</span>` : '<span class="tag tag-amber">未绑定学号</span>'}
                ${data.last_at ? `<span class="tag tag-muted">最近活动 ${esc(A.relative(data.last_at))}</span>` : ''}
              </div>
              <h2>${esc(name)} <span class="detail-handle mono">@${esc(account)}</span></h2>
              <p class="detail-sub">${id.email ? `实名邮箱 ${esc(id.email)}` : '未查询到实名邮箱'} · 事件 ${A.fmtNum(counts.events || 0)} 条 · 仓库 ${A.fmtNum(counts.repos || 0)} 个</p>
            </div>
          </div>
          <div class="detail-actions">
            <a class="btn btn-primary btn-sm" href="#/signals?account=${encodeURIComponent(account)}">${icon('activity')}查看全部信号</a>
            <a class="btn btn-soft btn-sm" href="#/assessments?account=${encodeURIComponent(account)}">${icon('shield')}查看测评</a>
            <a class="btn btn-ghost btn-sm" href="#/accounts">${icon('arrowLeft')}返回列表</a>
          </div>
        </section>

        <section class="stat-strip cols-5">
          ${miniStat('代码提交', A.fmtNum(counts.commits || 0), 'blue', 'code_commit 信号')}
          ${miniStat('构建测试', A.fmtNum(counts.builds || 0), 'teal', 'build_test 信号')}
          ${miniStat('自动测评', A.fmtNum(counts.assessments || 0), 'amber', 'PASS / FAIL / 未判定')}
          ${miniStat('参与仓库', A.fmtNum(counts.repos || 0), 'violet', '产生过学习信号')}
          ${miniStat('平台事件', A.fmtNum(counts.events || 0), 'green', 'events 操作记录')}
        </section>

        <section class="grid-charts">
          <div class="card">
            ${cardHead({
              title: '近 14 天学习活动',
              desc: `账号 ${name} 每日代码提交与构建测试信号（点击柱形下钻当日信号）`,
              iconName: 'activity',
              right: '<div class="legend-inline"><span><i class="legend-swatch swatch-1"></i>code_commit</span><span><i class="legend-swatch swatch-2"></i>build_test</span></div>',
            })}
            <div class="chart-box">${charts.activity(data.daily_activity || [], { drillHref: (date) => `#/signals?account=${encodeURIComponent(account)}&date=${encodeURIComponent(date)}` })}</div>
          </div>
          <div class="card">
            ${cardHead({
              title: '测评结论分布',
              desc: verdictTotal ? '点击图例下钻该账号对应结论的测评记录' : '该账号尚无自动测评结论',
              iconName: 'shield',
              right: verdictTotal ? `<a class="btn btn-soft btn-sm" href="#/assessments?account=${encodeURIComponent(account)}">测评页</a>` : '',
            })}
            ${verdictTotal ? charts.donut(verdictItems, { centerLabel: '次测评', ariaLabel: '账号测评结论分布' }) : emptyState('shield', '暂无测评记录', '运行一次判分演示或提交测评后可见结论分布。', `<a class="btn btn-soft btn-sm" href="#/assessments">去测评页</a>`)}
          </div>
        </section>

        <section class="grid-2">
          <div class="card">
            ${cardHead({ title: '参与仓库', desc: `共 ${(data.repos || []).length} 个仓库，点击进入仓库下钻`, iconName: 'repo', right: `<a class="btn btn-soft btn-sm" href="#/signals?account=${encodeURIComponent(account)}">全部信号</a>` })}
            <div class="table-wrap">
              <table>
                <thead><tr><th>仓库</th><th>提交</th><th>CI</th><th>信号</th><th></th></tr></thead>
                <tbody>${repoRows}</tbody>
              </table>
            </div>
          </div>
          <div class="card">
            ${cardHead({ title: '最近测评', desc: '该账号最近 10 条自动测评结论', iconName: 'shield', right: `<a class="btn btn-soft btn-sm" href="#/assessments?account=${encodeURIComponent(account)}">全部</a>` })}
            <div class="table-wrap">
              <table>
                <thead><tr><th>时间</th><th>结论</th><th>作业 / 仓库</th><th></th></tr></thead>
                <tbody>${assessRows}</tbody>
              </table>
            </div>
          </div>
        </section>

        <section class="card">
          ${cardHead({ title: '最近学习信号', desc: '最近 15 条由事件派生的信号，点击查看载荷与来源事件', iconName: 'stream' })}
          <div class="table-wrap">
            <table>
              <thead><tr><th>发生时间</th><th>类型</th><th>仓库</th><th>摘要</th><th></th></tr></thead>
              <tbody>${signalRows}</tbody>
            </table>
          </div>
        </section>`;

      root.querySelectorAll('[data-sig-open]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const sig = recentSignals[Number(btn.dataset.sigOpen)];
          if (sig) openSignalDrawer(sig, amap);
        });
      });
      root.querySelectorAll('[data-as-open]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const item = recentAssess[Number(btn.dataset.asOpen)];
          if (item) openAssessmentDrawer(item);
        });
      });
    },
  };

  // ============================================================
  // 学习信号
  // ============================================================
  function openSignalDrawer(sig, amap) {
    const meta = metaGrid([
      { label: '类型', html: A.typeBadge(sig.signal_type) },
      { label: '账号', html: entityAccount(sig.account, amap, { sub: true }) },
      { label: '仓库', html: entityRepo(sig.repo) },
      { label: '发生时间', html: esc(A.fmtFull(sig.occurred_at)) },
      { label: 'signal_id', html: `<code>${esc(sig.signal_id)}</code>`, wide: true },
      { label: 'source_event_id', html: `<code>${esc(sig.source_event_id)}</code>`, wide: true },
    ]);
    const actions = `<div class="drawer-actions">
      <a class="btn btn-soft btn-sm" href="${esc(accountHash(sig.account))}">${icon('user')}账号下钻</a>
      <a class="btn btn-soft btn-sm" href="${esc(repoHash(sig.repo))}">${icon('repo')}仓库下钻</a>
      <a class="btn btn-ghost btn-sm" href="#/events?event=${encodeURIComponent(sig.source_event_id)}">${icon('stream')}查看来源事件</a>
      <a class="btn btn-ghost btn-sm" href="#/signals?event=${encodeURIComponent(sig.source_event_id)}">${icon('activity')}同事件派生信号</a>
    </div>`;
    const summary = `<h4 class="drawer-h4">信号摘要</h4><p class="drawer-text">${esc(A.signalSummary(sig))}</p>`;
    A.drawer.open({ eyebrow: '学习信号', title: sig.signal_id, metaHtml: meta, bodyHtml: actions + summary, raw: sig.payload });
  }

  function csvCell(value) {
    const text = String(value ?? '');
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  }

  function downloadCsv(filename, header, rows) {
    const content = '\uFEFF' + [header, ...rows].map((r) => r.map(csvCell).join(',')).join('\r\n');
    const blob = new Blob([content], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  views.signals = {
    async render(root, ctx) {
      const params = ctx.params || {};
      const f = {
        account: params.account || '',
        type: params.type || '',
        repo: params.repo || '',
        date: params.date || '',
        event: params.event || '',
        q: params.q || '',
      };
      const qs = new URLSearchParams({ limit: '300' });
      if (f.account) qs.set('account', f.account);
      if (f.type) qs.set('type', f.type);
      if (f.repo) qs.set('repo', f.repo);
      if (f.event) qs.set('event', f.event);
      const [ov, data] = await Promise.all([A.fetchOverview(), A.api('/api/v1/signals?' + qs.toString())]);
      if (ctx.stale()) return;

      const amap = A.accountMap(ov.accounts);
      const accounts = ov.accounts || [];
      const items = data.items || [];
      let query = f.q;
      let filtered = [];

      const applyFilter = () => {
        const q = query.trim().toLowerCase();
        filtered = items.filter((s) => {
          if (f.date && String(s.occurred_at || '').slice(0, 10) !== f.date) return false;
          if (!q) return true;
          const hay = [s.signal_id, s.signal_type, s.account, s.repo, s.source_event_id, A.accountName(s.account, amap), A.signalSummary(s), JSON.stringify(s.payload || {})].join(' ').toLowerCase();
          return hay.includes(q);
        });
      };

      const paintStats = () => {
        const commits = filtered.filter((s) => s.signal_type === 'code_commit').length;
        const builds = filtered.filter((s) => s.signal_type === 'build_test').length;
        const repoCount = new Set(filtered.map((s) => s.repo)).size;
        const box = root.querySelector('#sig-stats');
        if (!box) return;
        box.innerHTML = `
          ${miniStat('匹配信号', A.fmtNum(filtered.length), 'blue', `当前拉取 ${items.length} 条`)}
          ${miniStat('代码提交', A.fmtNum(commits), 'teal', 'code_commit')}
          ${miniStat('构建测试', A.fmtNum(builds), 'violet', 'build_test')}
          ${miniStat('涉及仓库', A.fmtNum(repoCount), 'green', '按仓库去重')}`;
      };

      const renderRows = () => {
        const tbody = root.querySelector('#sig-tbody');
        const shown = root.querySelector('#sig-shown');
        paintStats();
        if (shown) shown.textContent = `显示 ${filtered.length} / ${items.length} 条`;
        if (!filtered.length) {
          tbody.innerHTML = `<tr><td colspan="6">${emptyState('search', '没有符合条件的信号', '尝试更换账号、类型、仓库、日期，或清空关键词。', '<a class="btn btn-soft btn-sm" href="#/signals">清空全部条件</a>')}</td></tr>`;
          return;
        }
        tbody.innerHTML = filtered.map((s) => `
          <tr>
            <td class="nowrap mono muted" title="${esc(A.fmtFull(s.occurred_at))}">${esc(A.fmtTime(s.occurred_at))}</td>
            <td>${A.typeBadge(s.signal_type)}</td>
            <td>${entityAccount(s.account, amap)}</td>
            <td>${entityRepo(s.repo)}</td>
            <td class="cell-ellipsis" title="${esc(A.signalSummary(s))}">${esc(A.signalSummary(s))}</td>
            <td class="nowrap"><button class="btn btn-soft btn-sm" data-sig="${esc(s.signal_id)}" type="button">查看</button></td>
          </tr>`).join('');
      };

      const segments = [['', '全部'], ['code_commit', '代码提交'], ['build_test', '构建测试']];
      const hasFilter = !!(f.account || f.type || f.repo || f.date || f.event);
      const chips = [];
      if (f.account) chips.push(filterChip('账号', A.accountName(f.account, amap), 'account'));
      if (f.repo) chips.push(filterChip('仓库', f.repo, 'repo'));
      if (f.date) chips.push(filterChip('日期', f.date, 'date'));
      if (f.event) chips.push(filterChip('来源事件', f.event, 'event', `<a class="filter-chip-link" href="#/events?event=${encodeURIComponent(f.event)}">查看事件</a>`));

      root.innerHTML = `
        ${f.event ? `<div class="drill-banner tone-blue">
          ${icon('stream')}
          <span>当前为「来源事件 <code>${esc(f.event)}</code>」的派生信号下钻视图，共 ${items.length} 条。</span>
          <a class="btn btn-soft btn-sm" href="#/events?event=${encodeURIComponent(f.event)}">查看事件详情</a>
          <button class="btn btn-ghost btn-sm" data-clear="event" type="button">清除此条件</button>
        </div>` : ''}

        <section class="stat-strip" id="sig-stats"></section>

        <div class="card">
          ${cardHead({
            title: '信号检索',
            desc: '事件派生 · 幂等去重 · 当前拉取最近 300 条；账号 / 仓库 / 日期 / 事件均已同步到地址栏，可直接分享或后退',
            iconName: 'filter',
            right: `<span class="muted small" id="sig-shown"></span><button class="btn btn-ghost btn-sm" id="sig-export" type="button">${icon('download')}导出 CSV</button>`,
          })}
          ${chips.length ? `<div class="filter-chips" id="sig-chips">
            ${chips.join('')}
            <button class="btn btn-ghost btn-sm" id="sig-reset" type="button">清空全部</button>
          </div>` : ''}
          <div class="toolbar" style="margin-top:12px">
            <div class="search-box">
              ${icon('search')}
              <input id="sig-search" type="search" placeholder="搜索提交信息 / SHA / 账号 / 仓库" value="${esc(query)}">
            </div>
            <label class="field-inline"><span>账号</span>
              <select id="sig-account">
                <option value="">全部账号</option>
                ${accounts.map((a) => `<option value="${esc(a.account)}" ${f.account === a.account ? 'selected' : ''}>${esc(A.accountName(a.account, amap))}</option>`).join('')}
              </select>
            </label>
            <div class="segmented" id="sig-type" role="group" aria-label="信号类型">
              ${segments.map(([val, label]) => `<button type="button" class="${f.type === val ? 'active' : ''}" data-type="${esc(val)}">${esc(label)}</button>`).join('')}
            </div>
          </div>
          <div class="table-wrap" style="margin-top:14px">
            <table>
              <thead><tr><th>发生时间</th><th>类型</th><th>账号</th><th>仓库</th><th>摘要</th><th></th></tr></thead>
              <tbody id="sig-tbody"></tbody>
            </table>
          </div>
        </div>
        <div class="note">${icon('key')}<span><strong>幂等保证：</strong>Webhook 事件带内容指纹幂等键，重复投递只入库一次；信号表由事件重放派生，随时可用 <code>make replay</code> 校验一致，原始事实可在「事件流」查看。</span></div>`;

      applyFilter();
      renderRows();

      const reloadWith = (patch) => {
        A.updateQuery(patch);
        A.reload();
      };
      const clearKey = (key) => reloadWith({ [key]: '' });

      root.querySelectorAll('[data-clear]').forEach((btn) => {
        btn.addEventListener('click', () => clearKey(btn.dataset.clear));
      });
      root.querySelector('#sig-search').addEventListener('input', (e) => {
        query = e.target.value;
        A.updateQuery({ q: query });
        applyFilter();
        renderRows();
      });
      root.querySelector('#sig-account').addEventListener('change', (e) => reloadWith({ account: e.target.value }));
      root.querySelectorAll('#sig-type button').forEach((btn) => {
        btn.addEventListener('click', () => reloadWith({ type: btn.dataset.type }));
      });
      const resetBtn = root.querySelector('#sig-reset');
      if (resetBtn) {
        resetBtn.addEventListener('click', () => {
          A.updateQuery({ account: '', type: '', repo: '', date: '', event: '', q: '' });
          A.reload();
        });
      }
      root.querySelector('#sig-tbody').addEventListener('click', (e) => {
        const btn = e.target.closest('[data-sig]');
        if (!btn) return;
        const sig = items.find((s) => s.signal_id === btn.dataset.sig);
        if (sig) openSignalDrawer(sig, amap);
      });
      root.querySelector('#sig-export').addEventListener('click', () => {
        if (!filtered.length) { A.toast('当前没有可导出的信号', 'info'); return; }
        const rows = filtered.map((s) => [s.occurred_at, s.signal_type, s.account, s.repo, s.signal_id, s.source_event_id, A.signalSummary(s)]);
        downloadCsv(`ai-edu-signals-${A.fmtDay(new Date().toISOString()).replace(/-/g, '')}.csv`, ['occurred_at', 'signal_type', 'account', 'repo', 'signal_id', 'source_event_id', 'summary'], rows);
        A.toast(`已导出 ${filtered.length} 条信号`);
      });
    },
  };

  // ============================================================
  // 代码与 CI
  // ============================================================
  views.repos = {
    async render(root, ctx) {
      const [repoData, signalData] = await Promise.all([A.api('/api/v1/repos'), A.api('/api/v1/signals?limit=200')]);
      if (ctx.stale()) return;
      const repos = repoData.items || [];
      const signals = signalData.items || [];
      const ciList = signals.filter((s) => s.signal_type === 'build_test').slice(0, 8);
      const commitList = signals.filter((s) => s.signal_type === 'code_commit').slice(0, 8);

      const steps = [
        { no: '01', ico: 'git', title: '代码提交', desc: '学生 push 到 Gitea 仓库，Webhook 经 HMAC 验签写入事件表' },
        { no: '02', ico: 'play', title: 'Gitea Actions', desc: '模板流水线依次执行 lint、test、build、assess' },
        { no: '03', ico: 'shield', title: 'HMAC 上报', desc: 'report-ci-result 作业汇总结果并签名上报 CI 结论' },
        { no: '04', ico: 'activity', title: '信号派生', desc: '即时物化 code_commit / build_test 信号，供测评与看板使用' },
      ];

      const repoCards = repos.map((r) => {
        const total = r.commits + r.builds || 1;
        const commitPct = Math.round((r.commits / total) * 100);
        return `<article class="repo-card">
          <div class="repo-card-head">
            <span class="repo-ico">${icon('repo')}</span>
            <div class="repo-title-wrap">
              <a class="repo-name mono" href="${esc(repoHash(r.repo))}" title="进入仓库下钻详情">${esc(r.repo)}</a>
              <span class="muted small">最近活动 ${esc(A.relative(r.last_at))}</span>
            </div>
            <a class="icon-btn icon-btn-sm" href="${esc(A.giteaUrl(r.repo))}" target="_blank" rel="noopener" aria-label="在 Gitea 打开" title="在 Gitea 打开">${icon('external')}</a>
          </div>
          <div class="repo-stats">
            <div><strong>${r.commits}</strong><span>提交信号</span></div>
            <div><strong>${r.builds}</strong><span>CI 信号</span></div>
            <div><strong>${r.signals}</strong><span>信号总量</span></div>
          </div>
          <div class="repo-ratio" title="提交信号 ${r.commits} · CI 信号 ${r.builds}">
            ${charts.miniBar([{ label: '提交', value: r.commits, color: '--brand' }, { label: 'CI', value: r.builds, color: '--teal' }])}
            <div class="repo-ratio-labels"><span><i class="legend-swatch swatch-1"></i>提交 ${commitPct}%</span><span><i class="legend-swatch swatch-2"></i>CI ${100 - commitPct}%</span></div>
          </div>
          <div class="repo-links">
            <a class="btn btn-primary btn-sm" href="${esc(repoHash(r.repo))}">${icon('activity')}仓库下钻</a>
            <a class="btn btn-soft btn-sm" href="${esc(A.giteaUrl(r.repo))}" target="_blank" rel="noopener">打开仓库</a>
            <a class="btn btn-ghost btn-sm" href="${esc(A.giteaUrl(r.repo, '/actions'))}" target="_blank" rel="noopener">Actions</a>
          </div>
        </article>`;
      }).join('');

      const ciRows = ciList.length
        ? ciList.map((s) => {
            const p = s.payload || {};
            return `<tr>
              <td class="nowrap mono muted">${esc(A.fmtTime(s.occurred_at))}</td>
              <td>${entityRepo(s.repo, { external: false })}</td>
              <td>${A.conclusionBadge(p.conclusion)}</td>
              <td class="mono">#${esc(p.run_id ?? '—')}</td>
              <td class="mono muted">${esc(String(p.sha || '').slice(0, 8) || '—')}</td>
              <td class="nowrap"><a class="link-arrow" href="${esc(A.giteaUrl(s.repo, '/actions'))}" target="_blank" rel="noopener">Actions ${icon('external')}</a></td>
            </tr>`;
          }).join('')
        : `<tr><td colspan="6">${emptyState('play', '暂无 CI 信号', '在仓库中推送一次提交或手动运行 Actions 工作流。')}</td></tr>`;

      const commitRows = commitList.length
        ? commitList.map((s) => {
            const p = s.payload || {};
            const sha = String(p.sha || '').slice(0, 8);
            return `<tr>
              <td class="nowrap mono muted">${esc(A.fmtTime(s.occurred_at))}</td>
              <td><a class="entity-link mono" href="${esc(A.giteaUrl(s.repo, '/commit/' + (p.sha || '')))}" target="_blank" rel="noopener" title="在 Gitea 查看提交">${esc(sha || '—')}</a></td>
              <td>${entityRepo(s.repo)}</td>
              <td><a class="entity-link" href="${esc(accountHash(s.account))}" title="查看账号">${esc(s.account)}</a></td>
              <td class="cell-ellipsis" title="${esc(p.message || '')}">${esc(p.message || '—')}</td>
            </tr>`;
          }).join('')
        : `<tr><td colspan="5">${emptyState('git', '暂无代码提交信号', '在 Gitea 中提交代码后会出现。')}</td></tr>`;

      root.innerHTML = `
        <section class="card">
          ${cardHead({ title: '流水线闭环', desc: '从一次 git push 到学习信号入库的完整链路', iconName: 'zap', right: '<a class="btn btn-soft btn-sm" href="/" target="_blank" rel="noopener">打开 Gitea</a>' })}
          <div class="pipeline">
            ${steps.map((st, i) => `
              <div class="pipeline-step">
                <div class="step-top"><span class="step-ico">${icon(st.ico)}</span><span class="step-no">STEP ${st.no}</span></div>
                <h4>${esc(st.title)}</h4>
                <p>${esc(st.desc)}</p>
                ${i < steps.length - 1 ? `<span class="step-arrow">${icon('arrowRight')}</span>` : ''}
              </div>`).join('')}
          </div>
        </section>

        <section class="card">
          ${cardHead({ title: '代码仓库', desc: `共 ${repoData.count || repos.length} 个产生过学习信号的仓库；点击「仓库下钻」查看 CI 结论、贡献者与提交明细`, iconName: 'repo' })}
          ${repos.length ? `<div class="repo-grid">${repoCards}</div>` : emptyState('repo', '暂无仓库活动', '先在 Gitea 提交代码，仓库学习活动会汇总到这里。', '<a class="btn btn-soft btn-sm" href="/" target="_blank" rel="noopener">前往 Gitea</a>')}
        </section>

        <section class="grid-2">
          <div class="card">
            ${cardHead({ title: '最近 CI 结果', desc: 'report-ci-result 签名上报的构建结论', iconName: 'play' })}
            <div class="table-wrap"><table>
              <thead><tr><th>时间</th><th>仓库</th><th>结论</th><th>运行</th><th>提交</th><th></th></tr></thead>
              <tbody>${ciRows}</tbody>
            </table></div>
          </div>
          <div class="card">
            ${cardHead({ title: '最近代码提交', desc: 'Webhook 入库后派生的 code_commit 信号', iconName: 'git' })}
            <div class="table-wrap"><table>
              <thead><tr><th>时间</th><th>提交</th><th>仓库</th><th>账号</th><th>提交信息</th></tr></thead>
              <tbody>${commitRows}</tbody>
            </table></div>
          </div>
        </section>`;
    },
  };

  // ============================================================
  // 仓库详情（下钻页）
  // ============================================================
  views.repo = {
    async render(root, ctx) {
      const owner = ctx.rest[0] || '';
      const name = ctx.rest[1] || '';
      const repo = `${owner}/${name}`;
      const crumb = [{ label: '代码与 CI', href: '#/repos' }, { label: repo || '仓库详情' }];
      if (!owner || !name) {
        A.go('repos', { replace: true });
        return;
      }
      let data;
      try {
        data = await A.api(`/api/v1/repos/${encodeURIComponent(owner)}/${encodeURIComponent(name)}`);
      } catch (err) {
        if (ctx.stale()) return;
        if (/not found/i.test(err.message || '')) {
          A.setHeader({ title: '仓库未找到', subtitle: `仓库「${repo}」暂无学习信号或测评记录`, crumb });
          root.innerHTML = `<div class="card">${emptyState('repo', '未找到该仓库', `仓库「${repo}」还没有产生过学习信号或测评记录。`, '<a class="btn btn-soft btn-sm" href="#/repos">返回代码与 CI</a>')}</div>`;
          return;
        }
        throw err;
      }
      if (ctx.stale()) return;

      const counts = data.counts || {};
      const ci = data.ci || {};
      const successRate = ci.success_rate;
      A.setHeader({
        title: repo,
        subtitle: `仓库下钻 · 提交 ${counts.commits || 0} · 构建 ${counts.builds || 0} · CI 成功率 ${successRate === null || successRate === undefined ? '—' : successRate + '%'}`,
        crumb,
      });

      const conclusions = ci.conclusions || [];
      const ciTotal = conclusions.reduce((s, c) => s + c.count, 0) || 1;
      const ciColor = (c) => (c === 'success' ? '--green' : c === 'failure' || c === 'failed' ? '--red' : c === 'cancelled' ? '--amber' : '--muted');
      const ciRowsHtml = conclusions.length
        ? conclusions.map((c) => `
            <div class="ci-row">
              <span class="ci-name mono">${esc(c.conclusion)}</span>
              <span class="ci-track"><span style="width:${Math.max(4, Math.round((c.count / ciTotal) * 100))}%;background:var(${ciColor(c.conclusion)})"></span></span>
              <span class="ci-num">${A.fmtNum(c.count)}</span>
            </div>`).join('')
        : emptyState('play', '暂无构建结果', '该仓库还没有 build_test 信号。');

      const latest = ci.latest;
      const latestPayload = latest && latest.payload ? latest.payload : null;
      const ciLatestHtml = latestPayload
        ? `<div class="ci-latest">
            <div class="ci-latest-head">
              <span class="muted small">最近一次构建</span>
              ${A.conclusionBadge(latestPayload.conclusion)}
              <span class="mono small">#${esc(latestPayload.run_id ?? '—')}</span>
            </div>
            <div class="ci-latest-grid">
              <div><span>覆盖率</span><strong>${latestPayload.coverage !== undefined && latestPayload.coverage !== null ? esc(latestPayload.coverage) + '%' : '—'}</strong></div>
              <div><span>测试数</span><strong>${esc(latestPayload.tests_total ?? '—')}</strong></div>
              <div><span>耗时</span><strong>${latestPayload.duration_ms ? esc(Math.round(Number(latestPayload.duration_ms) / 100) / 10) + 's' : '—'}</strong></div>
              <div><span>提交</span><strong class="mono">${esc(String(latestPayload.sha || '').slice(0, 8) || '—')}</strong></div>
            </div>
            <a class="link-arrow" href="#/signals?repo=${encodeURIComponent(repo)}&type=build_test">查看全部构建信号 ${icon('chevronRight')}</a>
          </div>`
        : '';

      const contributors = data.contributors || [];
      const contributorList = contributors.length
        ? `<div class="people-list">${contributors.map((p) => `
            <a class="person-row" href="${esc(accountHash(p.account))}">
              ${avatar(p.account, p.display_name || p.account, 'blue')}
              <span class="person-main">
                <strong>${esc(p.display_name || p.account)}</strong>
                <small>${esc(p.account)}${p.student_no ? ` · ${esc(p.student_no)}` : ''}</small>
              </span>
              <span class="person-metrics">
                <span><b>${p.commits}</b>提交</span>
                <span><b>${p.builds}</b>CI</span>
              </span>
              <span class="person-go">${icon('chevronRight')}</span>
            </a>`).join('')}</div>`
        : emptyState('users', '暂无贡献者', '该仓库还没有关联到实名账号的信号。');

      const commits = data.recent_commits || [];
      const commitRows = commits.length
        ? commits.map((s) => {
            const p = s.payload || {};
            const sha = String(p.sha || '').slice(0, 8);
            return `<tr>
              <td class="nowrap mono muted" title="${esc(A.fmtFull(s.occurred_at))}">${esc(A.fmtTime(s.occurred_at))}</td>
              <td><a class="entity-link mono" href="${esc(A.giteaUrl(repo, '/commit/' + (p.sha || '')))}" target="_blank" rel="noopener">${esc(sha || '—')}</a></td>
              <td class="cell-ellipsis" title="${esc(p.message || '')}">${esc(p.message || '—')}</td>
              <td><a class="entity-link" href="${esc(accountHash(s.account))}">${esc(s.account)}</a></td>
            </tr>`;
          }).join('')
        : `<tr><td colspan="4">${emptyState('git', '暂无提交信号', '该仓库还没有 code_commit 信号。')}</td></tr>`;

      const builds = data.recent_builds || [];
      const buildRows = builds.length
        ? builds.map((s) => {
            const p = s.payload || {};
            return `<tr>
              <td class="nowrap mono muted" title="${esc(A.fmtFull(s.occurred_at))}">${esc(A.fmtTime(s.occurred_at))}</td>
              <td class="mono">#${esc(p.run_id ?? '—')}</td>
              <td>${A.conclusionBadge(p.conclusion)}</td>
              <td class="mono muted">${esc(String(p.sha || '').slice(0, 8) || '—')}</td>
              <td class="mono">${p.coverage !== undefined && p.coverage !== null ? esc(p.coverage) + '%' : '—'}</td>
            </tr>`;
          }).join('')
        : `<tr><td colspan="5">${emptyState('play', '暂无构建信号', '该仓库还没有 build_test 信号。')}</td></tr>`;

      const assessments = data.recent_assessments || [];
      const assessRows = assessments.length
        ? `<div class="feed">${assessments.map((a, i) => `
            <button type="button" class="feed-item feed-btn" data-as-open="${i}" title="查看测评详情">
              <span class="feed-mark is-${verdictTone(a.verdict)}"></span>
              <span class="feed-main">
                <span class="feed-title">${A.verdictBadge(a.verdict)} <strong>${esc(a.account || '—')}</strong> <span class="muted">·</span> ${esc(a.assignment || '—')}</span>
                <span class="feed-meta mono">${esc(a.assessment_id)}</span>
              </span>
              <span class="feed-time" title="${esc(A.fmtFull(a.created_at))}">${esc(A.relative(a.created_at))}</span>
            </button>`).join('')}</div>`
        : emptyState('shield', '暂无测评记录', '该仓库还没有自动测评结论。', `<a class="btn btn-soft btn-sm" href="#/assessments?repo=${encodeURIComponent(repo)}">查看测评页</a>`);

      root.innerHTML = `
        <section class="card detail-head">
          <div class="detail-head-main">
            <span class="detail-mark tone-blue">${icon('repo')}</span>
            <div class="detail-title">
              <div class="detail-tags">
                <span class="tag tag-muted">代码仓库</span>
                ${successRate !== null && successRate !== undefined ? `<span class="tag ${successRate >= 80 ? 'tag-green' : successRate >= 50 ? 'tag-amber' : 'tag-red'}">CI 成功率 ${esc(successRate)}%</span>` : ''}
                ${data.last_at ? `<span class="tag tag-muted">最近活动 ${esc(A.relative(data.last_at))}</span>` : ''}
              </div>
              <h2 class="mono">${esc(repo)}</h2>
              <p class="detail-sub">贡献者 ${A.fmtNum(counts.contributors || 0)} 人 · 提交信号 ${A.fmtNum(counts.commits || 0)} 条 · 构建测试 ${A.fmtNum(counts.builds || 0)} 次 · 测评 ${A.fmtNum(counts.assessments || 0)} 条</p>
            </div>
          </div>
          <div class="detail-actions">
            <a class="btn btn-ghost btn-sm" href="${esc(A.giteaUrl(repo))}" target="_blank" rel="noopener">${icon('external')}Gitea 仓库</a>
            <a class="btn btn-ghost btn-sm" href="${esc(A.giteaUrl(repo, '/actions'))}" target="_blank" rel="noopener">${icon('play')}Actions</a>
            <a class="btn btn-primary btn-sm" href="#/signals?repo=${encodeURIComponent(repo)}">${icon('activity')}该仓库信号</a>
            <a class="btn btn-soft btn-sm" href="#/assessments?repo=${encodeURIComponent(repo)}">${icon('shield')}该仓库测评</a>
            <a class="btn btn-ghost btn-sm" href="#/repos">${icon('arrowLeft')}返回列表</a>
          </div>
        </section>

        <section class="stat-strip cols-5">
          ${miniStat('提交信号', A.fmtNum(counts.commits || 0), 'blue', 'code_commit')}
          ${miniStat('构建测试', A.fmtNum(counts.builds || 0), 'teal', 'build_test')}
          ${miniStat('CI 成功率', successRate === null || successRate === undefined ? '—' : `${successRate}%`, 'green', `共 ${ci.total || 0} 次构建`)}
          ${miniStat('贡献者', A.fmtNum(counts.contributors || 0), 'violet', '去重实名账号')}
          ${miniStat('测评记录', A.fmtNum(counts.assessments || 0), 'amber', 'PASS / FAIL / 未判定')}
        </section>

        <section class="grid-charts">
          <div class="card">
            ${cardHead({
              title: '近 14 天活动趋势',
              desc: '该仓库每日代码提交与构建测试信号（点击柱形下钻当日信号）',
              iconName: 'activity',
              right: '<div class="legend-inline"><span><i class="legend-swatch swatch-1"></i>code_commit</span><span><i class="legend-swatch swatch-2"></i>build_test</span></div>',
            })}
            <div class="chart-box">${charts.activity(data.daily_activity || [], { drillHref: (date) => `#/signals?repo=${encodeURIComponent(repo)}&date=${encodeURIComponent(date)}` })}</div>
          </div>
          <div class="card">
            ${cardHead({ title: 'CI 结论分布', desc: '按 build_test 信号的 conclusion 统计', iconName: 'play' })}
            <div class="ci-bars">${ciRowsHtml}</div>
            ${ciLatestHtml}
          </div>
        </section>

        <section class="grid-2">
          <div class="card">
            ${cardHead({ title: '最近代码提交', desc: '最近 12 条 code_commit 信号', iconName: 'git', right: '<a class="btn btn-soft btn-sm" href="#/signals?repo=' + encodeURIComponent(repo) + '&type=code_commit">全部提交</a>' })}
            <div class="table-wrap"><table>
              <thead><tr><th>时间</th><th>提交</th><th>提交信息</th><th>作者</th></tr></thead>
              <tbody>${commitRows}</tbody>
            </table></div>
          </div>
          <div class="card">
            ${cardHead({ title: '最近 CI 构建', desc: '最近 12 条 build_test 信号', iconName: 'play', right: '<a class="btn btn-soft btn-sm" href="#/signals?repo=' + encodeURIComponent(repo) + '&type=build_test">全部构建</a>' })}
            <div class="table-wrap"><table>
              <thead><tr><th>时间</th><th>运行</th><th>结论</th><th>提交</th><th>覆盖率</th></tr></thead>
              <tbody>${buildRows}</tbody>
            </table></div>
          </div>
        </section>

        <section class="grid-2">
          <div class="card">
            ${cardHead({ title: '贡献者', desc: '在该仓库产生过学习信号的账号，点击进入账号下钻', iconName: 'users' })}
            ${contributorList}
          </div>
          <div class="card">
            ${cardHead({ title: '最近测评', desc: '该仓库最近 10 条自动测评结论，点击查看判定明细', iconName: 'shield', right: `<a class="btn btn-soft btn-sm" href="#/assessments?repo=${encodeURIComponent(repo)}">全部测评</a>` })}
            ${assessRows}
          </div>
        </section>`;

      root.querySelectorAll('[data-as-open]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const item = assessments[Number(btn.dataset.asOpen)];
          if (item) openAssessmentDrawer(item);
        });
      });
    },
  };

  // ============================================================
  // 自动测评
  // ============================================================
  const SCENARIOS = [
    { id: 'pass', label: '已知正确样例', expect: 'PASS', tone: 'green', ico: 'check', desc: '两次运行均通过且环境正常 → 自动通过' },
    { id: 'fail', label: '已知错误样例', expect: 'FAIL', tone: 'red', ico: 'cross', desc: '两次运行失败且失败签名一致 → 可复现失败' },
    { id: 'timeout', label: '超时样例', expect: 'UNDETERMINED', tone: 'amber', ico: 'clock', desc: '两次运行均超时 → 不计学生失败，转人工' },
    { id: 'env', label: '环境故障注入', expect: 'UNDETERMINED', tone: 'amber', ico: 'alert', desc: 'Docker 守护进程不可用 → 基础设施故障，转人工' },
  ];

  function demoPayload(scenario) {
    const base = {
      assessment_id: `ui-demo-${Date.now()}`,
      account: 'alice',
      assignment: 'ui-demo',
      repo: 'alice/project-a',
      commit_sha: 'demo',
    };
    if (scenario === 'pass') {
      return { ...base, runs: [{ status: 'passed', exit_code: 0, duration_ms: 620 }, { status: 'passed', exit_code: 0, duration_ms: 640 }] };
    }
    if (scenario === 'fail') {
      return { ...base, runs: [
        { status: 'failed', exit_code: 1, duration_ms: 510, failure_signature: 'FAIL: test_add', output_tail: 'FAIL: test_add' },
        { status: 'failed', exit_code: 1, duration_ms: 520, failure_signature: 'FAIL: test_add', output_tail: 'FAIL: test_add' },
      ] };
    }
    if (scenario === 'timeout') {
      return { ...base, runs: [
        { status: 'timeout', exit_code: null, duration_ms: 1000, output_tail: 'timed out' },
        { status: 'timeout', exit_code: null, duration_ms: 1000, output_tail: 'timed out' },
      ] };
    }
    return { ...base, env_ok: false, env_reason: 'injected infra fault', runs: [
      { status: 'infra_error', exit_code: null, duration_ms: 0, output_tail: 'Cannot connect to the Docker daemon' },
      { status: 'infra_error', exit_code: null, duration_ms: 0, output_tail: 'Cannot connect to the Docker daemon' },
    ] };
  }

  function openAssessmentDrawer(a) {
    const detail = a.detail || {};
    const inner = detail.detail || {};
    const runs = Array.isArray(inner.runs) ? inner.runs : [];
    const meta = metaGrid([
      { label: '结论', html: A.verdictBadge(a.verdict) },
      { label: '人工复核', html: detail.manual_review ? '<span class="tag tag-amber">需要人工复核</span>' : '<span class="tag tag-green">无需复核</span>' },
      { label: '账号', html: a.account ? entityAccount(a.account, null, { sub: false }) : '—' },
      { label: '仓库', html: a.repo ? entityRepo(a.repo, { external: false }) : '—' },
      { label: '作业', html: esc(a.assignment || '—') },
      { label: '提交', html: `<code>${esc(String(a.commit_sha || '—').slice(0, 12))}</code>` },
      { label: '测评 ID', html: `<code>${esc(a.assessment_id)}</code>` },
      { label: '时间', html: esc(A.fmtFull(a.created_at)) },
    ]);
    const actions = `<div class="drawer-actions">
      ${a.account ? `<a class="btn btn-soft btn-sm" href="${esc(accountHash(a.account))}">${icon('user')}账号下钻</a>` : ''}
      ${a.repo ? `<a class="btn btn-soft btn-sm" href="${esc(repoHash(a.repo))}">${icon('repo')}仓库下钻</a>` : ''}
      <a class="btn btn-ghost btn-sm" href="#/assessments?verdict=${encodeURIComponent(a.verdict)}">${icon('shield')}同结论测评</a>
    </div>`;
    const reasons = (a.reasons || []).length
      ? `<h4 class="drawer-h4">判定依据</h4><ul class="reason-list">${a.reasons.map((r) => `<li>${esc(r)}</li>`).join('')}</ul>`
      : '';
    const runsHtml = runs.length
      ? `<h4 class="drawer-h4">重复运行明细</h4><div class="table-wrap"><table class="mini-table">
          <thead><tr><th>#</th><th>状态</th><th>退出码</th><th>耗时</th></tr></thead>
          <tbody>${runs.map((r, i) => `<tr><td class="mono muted">${i + 1}</td><td>${runStatusTag(r.status)}</td><td class="mono">${esc(r.exit_code ?? '—')}</td><td class="mono">${r.duration_ms ? esc(r.duration_ms) + ' ms' : '—'}</td></tr>`).join('')}</tbody>
        </table></div>`
      : '';
    const env = `<p class="drawer-text muted" style="margin-top:12px">环境状态 <code>${esc(inner.env || 'ok')}</code> · 判定核心 <code>judge(runs, env_ok)</code></p>`;
    A.drawer.open({ eyebrow: '自动测评结论', title: a.assessment_id, metaHtml: meta, bodyHtml: actions + reasons + runsHtml + env, raw: a.detail || a });
  }

  views.assessments = {
    async render(root, ctx) {
      const params = ctx.params || {};
      const filter = { verdict: params.verdict || '', account: params.account || '', repo: params.repo || '' };
      const [fresh, ov] = await Promise.all([A.api('/api/v1/assessments?limit=200'), A.fetchOverview()]);
      if (ctx.stale()) return;
      let items = fresh.items || [];
      const amap = A.accountMap(ov.accounts);
      const canWrite = A.can('assessments.write');

      const ruleCards = [
        { verdict: 'PASS', tone: 'green', ico: 'check', title: '自动通过', desc: '两次独立运行均通过且环境正常，判定为可复现通过。' },
        { verdict: 'FAIL', tone: 'red', ico: 'cross', title: '可复现失败', desc: '两次运行均失败且失败签名一致，判定为断言失败。' },
        { verdict: 'UNDETERMINED', tone: 'amber', ico: 'alert', title: '转人工复核', desc: '超时、环境故障、结果抖动或签名不一致：不计学生失败。' },
      ];

      root.innerHTML = `
        <section class="rule-grid">
          ${ruleCards.map((r) => `<a class="rule-card tone-${r.tone}" href="#/assessments?verdict=${encodeURIComponent(r.verdict)}" title="筛选 ${esc(r.verdict)} 结论">
            <span class="rule-top"><span class="rule-ico">${icon(r.ico)}</span>${A.verdictBadge(r.verdict)}</span>
            <h4>${esc(r.title)}</h4>
            <p>${esc(r.desc)}</p>
          </a>`).join('')}
        </section>

        ${canWrite ? `<section class="card demo-card">
          ${cardHead({ title: '三态判分演示', desc: '选择样例场景并提交到判分服务，结论由服务端判分核心实时计算并落库', iconName: 'shield' })}
          <div class="demo-layout">
            <div class="demo-left">
              <div class="scenario-list" id="scenario-list" role="radiogroup" aria-label="判分场景">
                ${SCENARIOS.map((s) => `
                  <button type="button" class="scenario-option tone-${s.tone} ${A.state.demoScenario === s.id ? 'selected' : ''}" data-scenario="${s.id}" role="radio" aria-checked="${A.state.demoScenario === s.id}">
                    <span class="scenario-ico">${icon(s.ico)}</span>
                    <span class="scenario-text"><strong>${esc(s.label)}</strong><small>${esc(s.desc)}</small></span>
                    <span class="scenario-expect">${A.verdictBadge(s.expect)}</span>
                  </button>`).join('')}
              </div>
              <button class="btn btn-primary btn-block" id="demo-run" type="button">${icon('play')}运行判分演示</button>
              <p class="hint-small">每次点击生成新的 <code>ui-demo-*</code> 编号并写入数据库，可在下方记录表中查看。</p>
            </div>
            <div class="demo-right">
              <div class="demo-console-head"><span class="console-dots"><i></i><i></i><i></i></span><span>判分核心流水线</span></div>
              <div class="demo-steps" id="demo-steps">
                <div class="demo-placeholder">${icon('shield')}<span>选择左侧场景并点击「运行判分演示」<br>观察请求提交、核心判分与结论落库过程</span></div>
              </div>
              <div id="demo-result"></div>
            </div>
          </div>
        </section>` : `<section class="card demo-readonly">
          <div class="readonly-note">
            <span class="readonly-ico">${icon('lock')}</span>
            <div>
              <strong>只读视图</strong>
              <p>当前角色（${esc(A.roleLabel((A.state.user || {}).role))}）可查看本人测评记录，写入或重跑测评结论需教师或管理员权限；所有越权请求都会在服务端被拒绝并记录审计。</p>
            </div>
          </div>
        </section>`}

        <section class="card">
          <div class="card-head">
            <div class="card-head-main">
              <span class="card-icon">${icon('stream')}</span>
              <div><h3 class="card-title">测评记录</h3><p class="card-desc">最近 200 条测评结论；当前筛选同步到地址栏，点击「查看」浏览完整 JSON 与重复运行明细</p></div>
            </div>
            <div class="card-head-right">
              <div class="segmented" id="as-filter" role="group" aria-label="按结论筛选"></div>
            </div>
          </div>
          <div class="filter-chips" id="as-chips"></div>
          <div class="table-wrap" style="margin-top:12px">
            <table>
              <thead><tr><th>时间</th><th>测评 ID</th><th>账号</th><th>作业 / 仓库</th><th>结论</th><th>复核</th><th>原因</th><th></th></tr></thead>
              <tbody id="as-tbody"></tbody>
            </table>
          </div>
        </section>`;

      const demoBox = root.querySelector('#demo-result');
      const stepsBox = root.querySelector('#demo-steps');
      const tbody = root.querySelector('#as-tbody');
      const filterBox = root.querySelector('#as-filter');
      const chipsBox = root.querySelector('#as-chips');

      const match = (a, ignoreVerdict = false) => {
        if (!ignoreVerdict && filter.verdict && a.verdict !== filter.verdict) return false;
        if (filter.account && a.account !== filter.account) return false;
        if (filter.repo && a.repo !== filter.repo) return false;
        return true;
      };

      const countBy = (verdict) => items.filter((a) => (!verdict || a.verdict === verdict) && match(a, true)).length;

      const paintChips = () => {
        const chips = [];
        if (filter.account) chips.push(filterChip('账号', A.accountName(filter.account, amap), 'account'));
        if (filter.repo) chips.push(filterChip('仓库', filter.repo, 'repo'));
        chipsBox.innerHTML = chips.length ? `${chips.join('')}<button class="btn btn-ghost btn-sm" id="as-clear-all" type="button">清空筛选</button>` : '';
        chipsBox.style.display = chips.length ? '' : 'none';
        chipsBox.querySelectorAll('.chip-x').forEach((btn) => {
          btn.addEventListener('click', () => {
            const key = btn.dataset.clear;
            filter[key] = '';
            A.updateQuery({ [key]: '' });
            paintChips();
            paintFilter();
            paintHistory();
          });
        });
        const clearAll = chipsBox.querySelector('#as-clear-all');
        if (clearAll) {
          clearAll.addEventListener('click', () => {
            filter.verdict = '';
            filter.account = '';
            filter.repo = '';
            A.updateQuery({ verdict: '', account: '', repo: '' });
            paintChips();
            paintFilter();
            paintHistory();
          });
        }
      };

      const paintFilter = () => {
        const opts = [['', '全部'], ['PASS', 'PASS'], ['FAIL', 'FAIL'], ['UNDETERMINED', 'UNDETERMINED']];
        filterBox.innerHTML = opts.map(([val, label]) => `<button type="button" class="${filter.verdict === val ? 'active' : ''}" data-verdict="${val}">${esc(label)}<span class="seg-count">${countBy(val)}</span></button>`).join('');
        filterBox.querySelectorAll('button').forEach((btn) => {
          btn.addEventListener('click', () => {
            filter.verdict = btn.dataset.verdict;
            A.updateQuery({ verdict: filter.verdict });
            paintFilter();
            paintHistory();
          });
        });
      };

      const paintHistory = () => {
        const list = items.filter((a) => match(a));
        if (!list.length) {
          const hasFilter = !!(filter.verdict || filter.account || filter.repo);
          const emptyDesc = hasFilter
            ? (canWrite ? '可清除筛选查看全部，或选择上方场景运行一次判分演示。' : '可清除筛选查看全部记录。')
            : (canWrite ? '可选择上方场景运行一次判分演示，结论会实时落库。' : '暂无测评记录。');
          tbody.innerHTML = `<tr><td colspan="8">${emptyState('shield', hasFilter ? '该筛选条件下暂无测评记录' : '暂无测评记录', emptyDesc)}</td></tr>`;
          return;
        }
        tbody.innerHTML = list.map((a) => `
          <tr>
            <td class="nowrap mono muted" title="${esc(A.fmtFull(a.created_at))}">${esc(A.fmtTime(a.created_at))}</td>
            <td class="mono">${esc(a.assessment_id)}</td>
            <td>${a.account ? entityAccount(a.account, amap, { sub: false }) : '—'}</td>
            <td>${esc(a.assignment || '—')}<div class="cell-sub">${a.repo ? entityRepo(a.repo) : '—'}</div></td>
            <td>${A.verdictBadge(a.verdict)}</td>
            <td>${a.detail && a.detail.manual_review ? '<span class="tag tag-amber">人工复核</span>' : '<span class="tag tag-muted">自动</span>'}</td>
            <td class="cell-ellipsis muted" title="${esc((a.reasons || []).join(', '))}">${esc((a.reasons || []).join(', ') || '—')}</td>
            <td class="nowrap"><button class="btn btn-soft btn-sm" data-as="${esc(a.assessment_id)}" type="button">查看</button></td>
          </tr>`).join('');
      };

      const paintDemoResult = (created) => {
        const manual = created.detail && created.detail.manual_review;
        const runs = created.detail && created.detail.detail && Array.isArray(created.detail.detail.runs) ? created.detail.detail.runs : [];
        demoBox.innerHTML = `<div class="demo-result verdict-${esc(created.verdict.toLowerCase())}">
          <div class="dr-head"><span class="dr-label">判分结论</span>${A.verdictBadge(created.verdict)}</div>
          <div class="dr-id mono">${esc(created.assessment_id)}</div>
          <ul class="reason-list">${(created.reasons || []).map((r) => `<li>${esc(r)}</li>`).join('')}</ul>
          <div class="dr-flags">
            ${manual ? '<span class="tag tag-amber">manual_review=true</span>' : '<span class="tag tag-green">manual_review=false</span>'}
            <span class="tag tag-muted">${runs.length || '—'} 次运行</span>
          </div>
          <button class="btn btn-ghost btn-sm btn-block" id="demo-detail" type="button">查看完整结论 JSON</button>
        </div>`;
        const detailBtn = demoBox.querySelector('#demo-detail');
        if (detailBtn) detailBtn.addEventListener('click', () => openAssessmentDrawer(created));
      };

      paintChips();
      paintFilter();
      paintHistory();
      if (canWrite && A.state.demoResult) paintDemoResult(A.state.demoResult);

      root.querySelectorAll('.scenario-option').forEach((btn) => {
        btn.addEventListener('click', () => {
          A.state.demoScenario = btn.dataset.scenario;
          root.querySelectorAll('.scenario-option').forEach((el) => {
            const active = el.dataset.scenario === A.state.demoScenario;
            el.classList.toggle('selected', active);
            el.setAttribute('aria-checked', String(active));
          });
        });
      });

      const reloadItems = async () => {
        const refreshed = await A.api('/api/v1/assessments?limit=200');
        if (ctx.stale()) return;
        items = refreshed.items || [];
        paintFilter();
        paintHistory();
      };

      const runBtn = root.querySelector('#demo-run');
      if (runBtn) runBtn.addEventListener('click', async () => {
        if (runBtn.disabled) return;
        const scenarioId = A.state.demoScenario;
        const sc = SCENARIOS.find((s) => s.id === scenarioId) || SCENARIOS[0];
        runBtn.disabled = true;
        runBtn.innerHTML = '<span class="spinner"></span>判分中…';
        demoBox.innerHTML = '';
        const detailText = scenarioId === 'pass' ? 'runs=[passed×2], env_ok=true'
          : scenarioId === 'fail' ? 'runs=[failed×2], failure_signature=FAIL: test_add'
          : scenarioId === 'timeout' ? 'runs=[timeout×2]'
          : 'runs=[infra_error×2], env_ok=false';
        const stepDefs = [
          { label: '构造两次独立运行结果', detail: detailText },
          { label: '提交 POST /api/v1/assessments', detail: '服务端调用判分核心 judge(runs, env_ok)' },
          { label: '计算三态结论并落库', detail: 'grade_results 幂等写入 · 指标 ai_edu_assessments_total' },
        ];
        stepsBox.innerHTML = stepDefs.map((st, i) => `<div class="demo-step" data-step="${i}"><span class="step-dot"></span><div><strong>${esc(st.label)}</strong><span>${esc(st.detail)}</span></div></div>`).join('');
        for (let i = 0; i < stepDefs.length; i += 1) {
          await sleep(280);
          if (ctx.stale()) return;
          const el = stepsBox.querySelector(`[data-step="${i}"]`);
          if (el) el.classList.add('active');
        }
        try {
          const created = await A.api('/api/v1/assessments', { method: 'POST', body: demoPayload(scenarioId) });
          if (ctx.stale()) return;
          stepsBox.querySelectorAll('.demo-step').forEach((el) => { el.classList.remove('active'); el.classList.add('done'); });
          A.state.demoResult = created;
          paintDemoResult(created);
          A.toast(`判分完成：${created.verdict}（期望 ${sc.expect}）`);
          A.state.overview = null;
          // 新记录与当前筛选可能不匹配：清空筛选以展示最新结果
          if (filter.verdict || filter.account || filter.repo) {
            filter.verdict = '';
            filter.account = '';
            filter.repo = '';
            A.updateQuery({ verdict: '', account: '', repo: '' });
            paintChips();
            paintFilter();
          }
          await reloadItems();
        } catch (err) {
          if (!ctx.stale()) {
            demoBox.innerHTML = errorCard(err.message || String(err));
            A.toast(`判分演示失败：${err.message}`, 'error');
          }
        } finally {
          if (!ctx.stale()) {
            runBtn.disabled = false;
            runBtn.innerHTML = `${icon('play')}运行判分演示`;
          }
        }
      });

      tbody.addEventListener('click', (e) => {
        const btn = e.target.closest('[data-as]');
        if (!btn) return;
        const found = items.find((a) => a.assessment_id === btn.dataset.as);
        if (found) openAssessmentDrawer(found);
      });
    },
  };

  // ============================================================
  // 事件流
  // ============================================================
  function eventSummary(ev) {
    const p = ev.payload || {};
    if (ev.event_type === 'commit.pushed') {
      const commits = Array.isArray(p.commits) ? p.commits : [];
      const msg = commits[0] && commits[0].message ? commits[0].message : '';
      return `${p.branch || 'main'} · ${commits.length || 0} 个提交${msg ? ' · ' + msg : ''}`;
    }
    if (ev.event_type === 'ci.completed') {
      return `conclusion=${p.conclusion || 'unknown'} · run #${p.run_id ?? '-'} · ${p.repo || ''}`;
    }
    return A.compactJson(p, 110);
  }

  function openEventDrawer(ev) {
    const p = ev.payload || {};
    const meta = metaGrid([
      { label: '序号', html: `#${esc(ev.seq)}` },
      { label: '事件类型', html: A.eventBadge(ev.event_type) },
      { label: '来源', html: esc(ev.source || '—') },
      { label: '操作人', html: esc(ev.actor_email || '—') },
      { label: '发生时间', html: esc(A.fmtFull(ev.occurred_at)) },
      { label: '入库时间', html: esc(A.fmtFull(ev.ingested_at)) },
      { label: 'event_id', html: `<code>${esc(ev.event_id)}</code>`, wide: true },
    ]);
    const actions = `<div class="drawer-actions">
      <a class="btn btn-primary btn-sm" href="#/signals?event=${encodeURIComponent(ev.event_id)}">${icon('activity')}查看派生信号</a>
      ${p.repo ? `<a class="btn btn-soft btn-sm" href="#/repo/${String(p.repo).split('/').map(encodeURIComponent).join('/')}">${icon('repo')}仓库下钻</a>` : ''}
      ${p.repo ? `<a class="btn btn-ghost btn-sm" href="#/events?repo=${encodeURIComponent(p.repo)}">${icon('stream')}该仓库事件</a>` : ''}
    </div>`;
    A.drawer.open({ eyebrow: '只追加事件', title: `${ev.event_type} · #${ev.seq}`, metaHtml: meta, bodyHtml: actions, raw: ev.payload });
  }

  views.events = {
    async render(root, ctx) {
      const params = ctx.params || {};
      const f = { type: params.type || '', repo: params.repo || '', event: params.event || '', q: params.q || '' };
      const qs = new URLSearchParams({ limit: '300' });
      if (f.type) qs.set('type', f.type);
      if (f.repo) qs.set('repo', f.repo);
      if (f.event) qs.set('event', f.event);
      const [ov, data] = await Promise.all([A.fetchOverview(), A.api('/api/v1/events?' + qs.toString())]);
      if (ctx.stale()) return;
      const items = data.items || [];
      const types = Array.from(new Set(items.map((e) => e.event_type)));
      let query = f.q;
      let current = [];
      let autoOpened = false;

      const chips = [];
      if (f.repo) chips.push(filterChip('仓库', f.repo, 'repo'));
      if (f.event) chips.push(filterChip('事件', f.event, 'event'));

      root.innerHTML = `
        ${f.event ? `<div class="drill-banner tone-blue">
          ${icon('stream')}
          <span>当前为单条事件下钻视图 <code>${esc(f.event)}</code>，共 ${items.length} 条。</span>
          <a class="btn btn-soft btn-sm" href="#/signals?event=${encodeURIComponent(f.event)}">查看派生信号</a>
          <button class="btn btn-ghost btn-sm" data-clear="event" type="button">清除此条件</button>
        </div>` : ''}

        <section class="stat-strip">
          ${miniStat('事件总数', A.fmtNum(ov.counts.events), 'blue', '只追加 · 不修改')}
          ${miniStat('当前拉取', A.fmtNum(items.length), 'teal', '最多最近 300 条')}
          ${miniStat('事件类型', String(types.length || 0), 'violet', types.join(' / ') || '—')}
          ${miniStat('来源', 'gitea', 'green', 'HMAC 验签接入')}
        </section>
        <div class="card">
          ${cardHead({
            title: '事件时间线',
            desc: '平台所有学习事实的不可变记录，按入库顺序倒序排列；每条事件可下钻到其派生的信号',
            iconName: 'stream',
            right: `<div class="segmented" id="event-type" role="group" aria-label="事件类型"></div>`,
          })}
          <div class="toolbar" style="margin-bottom:6px">
            <div class="search-box">
              ${icon('search')}
              <input id="event-search" type="search" placeholder="搜索事件类型 / 操作人 / 提交信息 / 仓库" value="${esc(query)}">
            </div>
            <span class="muted small" id="event-shown"></span>
          </div>
          ${chips.length ? `<div class="filter-chips" id="ev-chips">${chips.join('')}<button class="btn btn-ghost btn-sm" id="ev-reset" type="button">清空全部</button></div>` : ''}
          <div class="event-list" id="event-list"></div>
        </div>
        <div class="note">${icon('database')}<span><strong>事件溯源：</strong>事件表只追加不修改，每条事件带内容指纹幂等键；信号由事件重放派生，可随时重建并与基线比对。事件载荷保留原始事实，便于审计与追溯。</span></div>`;

      const typeBox = root.querySelector('#event-type');
      const paintType = () => {
        const opts = [['', '全部'], ...types.map((t) => [t, t])];
        typeBox.innerHTML = opts.map(([val, label]) => `<button type="button" class="${f.type === val ? 'active' : ''}" data-type="${esc(val)}">${esc(label)}</button>`).join('');
        typeBox.querySelectorAll('button').forEach((btn) => {
          btn.addEventListener('click', () => {
            A.updateQuery({ type: btn.dataset.type });
            A.reload();
          });
        });
      };

      const paintList = () => {
        const q = query.trim().toLowerCase();
        current = items.filter((ev) => {
          if (!q) return true;
          const hay = [ev.event_type, ev.actor_email, ev.source, eventSummary(ev), JSON.stringify(ev.payload || {})].join(' ').toLowerCase();
          return hay.includes(q);
        });
        const shown = root.querySelector('#event-shown');
        if (shown) shown.textContent = `显示 ${current.length} / ${items.length} 条`;
        const list = root.querySelector('#event-list');
        if (!current.length) {
          list.innerHTML = emptyState('stream', '没有符合条件的事件', '尝试切换事件类型或清空搜索关键词。');
          return;
        }
        const groups = [];
        current.forEach((ev, idx) => {
          const day = A.fmtDay(ev.occurred_at);
          const last = groups[groups.length - 1];
          if (last && last.day === day) last.rows.push({ ev, idx });
          else groups.push({ day, rows: [{ ev, idx }] });
        });
        list.innerHTML = groups.map((g) => `
          <div class="event-day"><span class="event-day-label">${esc(g.day)}</span><span class="event-day-line"></span><span class="event-day-count">${g.rows.length} 条</span></div>
          <div class="event-rows">
            ${g.rows.map(({ ev, idx }) => `
              <div class="event-row${f.event && ev.event_id === f.event ? ' is-focus' : ''}">
                <span class="event-seq mono">#${esc(ev.seq)}</span>
                <span class="event-mark ${ev.event_type === 'commit.pushed' ? 'is-blue' : ev.event_type === 'ci.completed' ? 'is-teal' : 'is-violet'}"></span>
                <div class="event-main">
                  <div class="event-line">${A.eventBadge(ev.event_type)}<span class="event-time mono" title="${esc(A.fmtFull(ev.occurred_at))}">${esc(A.fmtTime(ev.occurred_at, false))}</span></div>
                  <div class="event-summary">${esc(eventSummary(ev))}</div>
                  <div class="event-actor">${esc(ev.actor_email || '—')} · 来源 ${esc(ev.source || '—')}</div>
                </div>
                <div class="row-actions">
                  <button class="btn btn-soft btn-sm" data-ev="${idx}" type="button">载荷</button>
                  <a class="btn btn-ghost btn-sm" href="#/signals?event=${encodeURIComponent(ev.event_id)}">派生信号 ${icon('chevronRight')}</a>
                </div>
              </div>`).join('')}
          </div>`).join('');
      };

      paintType();
      paintList();

      root.querySelectorAll('[data-clear]').forEach((btn) => {
        btn.addEventListener('click', () => {
          A.updateQuery({ [btn.dataset.clear]: '' });
          A.reload();
        });
      });
      const resetBtn = root.querySelector('#ev-reset');
      if (resetBtn) {
        resetBtn.addEventListener('click', () => {
          A.updateQuery({ type: '', repo: '', event: '', q: '' });
          A.reload();
        });
      }
      root.querySelector('#event-search').addEventListener('input', (e) => {
        query = e.target.value;
        A.updateQuery({ q: query });
        paintList();
      });
      root.querySelector('#event-list').addEventListener('click', (e) => {
        const btn = e.target.closest('[data-ev]');
        if (!btn) return;
        const ev = current[Number(btn.dataset.ev)];
        if (ev) openEventDrawer(ev);
      });
      if (f.event && items.length === 1 && !autoOpened) {
        autoOpened = true;
        openEventDrawer(items[0]);
      }
    },
  };

  // ============================================================
  // 在线考试
  // ============================================================
  views.exam = {
    async render(root, ctx) {
      const examId = 'midterm-2026';
      const data = await A.api(`/api/v1/exams/${examId}/questions`);
      if (ctx.stale()) return;
      const questions = data.questions || [];
      const maxScore = questions.reduce((s, q) => s + Number(q.points || 0), 0);
      const viewer = A.state.user || {};
      const isStudent = viewer.role === 'student';
      const boundStudentNo = isStudent ? String(viewer.student_no || '') : '';
      const draftKey = `ai_edu_exam_draft_${examId}`;
      let draft = { student_no: '', answers: {} };
      try {
        const raw = localStorage.getItem(draftKey);
        if (raw) {
          const parsed = JSON.parse(raw);
          if (parsed && typeof parsed === 'object') draft = { student_no: parsed.student_no || '', answers: parsed.answers || {} };
        }
      } catch (e) { /* 忽略损坏草稿 */ }

      let state = {
        studentNo: isStudent ? boundStudentNo : draft.student_no,
        answers: { ...draft.answers },
        submitted: false,
        locked: false,
        startedAt: Date.now(),
      };
      let saveTimer = null;

      root.innerHTML = `
        <div class="exam-layout">
          <div class="exam-main">
            <section class="card">
              ${cardHead({
                title: `期中测验 · ${examId}`,
                desc: `共 ${questions.length} 题 · 满分 ${maxScore} 分 · 提交后服务端即时评分`,
                iconName: 'exam',
                right: `<span class="timer-chip">${icon('clock')}<span id="exam-timer">00:00</span></span>`,
              })}
              <div class="progress-line"><div class="progress-fill" id="exam-progress" style="width:0%"></div></div>
              <div class="exam-meta-line"><span id="exam-answered">已作答 0 / ${questions.length}</span><span>答题草稿自动保存到本机浏览器</span></div>
            </section>

            <form id="exam-form" class="exam-questions" autocomplete="off" novalidate>
              ${questions.length ? questions.map((q, idx) => `
                <div class="question-card" data-qid="${esc(q.question_id)}">
                  <div class="question-head">
                    <span class="q-no">${idx + 1}</span>
                    <span class="question-title">${esc(q.prompt)}</span>
                    <span class="points-tag">${esc(q.points)} 分</span>
                  </div>
                  <input type="text" class="answer-input" data-qid="${esc(q.question_id)}" placeholder="输入答案后按 Enter 进入下一题" value="${esc(state.answers[q.question_id] || '')}" autocomplete="off" spellcheck="false">
                  <div class="q-review"></div>
                </div>`).join('') : emptyState('exam', '该考试暂无题目', '请先通过种子脚本初始化题库。')}
            </form>
          </div>

          <aside class="exam-side">
            <section class="card side-card">
              ${cardHead({ title: '答卷信息', desc: isStudent ? '学号已绑定当前登录身份' : '提交前请确认学号', iconName: 'users' })}
              <div class="form-field">
                <label for="student-no">学号</label>
                <input type="text" id="student-no" maxlength="32" placeholder="例如 2328921001" value="${esc(state.studentNo)}" ${isStudent ? 'readonly' : ''} aria-readonly="${isStudent ? 'true' : 'false'}">
                ${isStudent ? `<span class="field-hint">${icon('lock')}<span>${boundStudentNo ? `已按登录身份绑定学号 <code>${esc(boundStudentNo)}</code>，服务端会拒绝代填他人学号` : '当前账号尚未绑定学号，请联系管理员补充后再提交'}</span></span>` : ''}
              </div>
              <div class="side-block">
                <div class="side-block-head"><span>答题卡</span><span class="muted small" id="dots-summary">0 / ${questions.length}</span></div>
                <div class="answer-dots" id="answer-dots">
                  ${questions.map((q, idx) => `<button type="button" class="answer-dot" data-target="${esc(q.question_id)}" title="第 ${idx + 1} 题">${idx + 1}</button>`).join('')}
                </div>
              </div>
              <button class="btn btn-primary btn-block" id="exam-submit" type="button" ${questions.length ? '' : 'disabled'}>提交答卷</button>
              <div id="exam-result"></div>
              <p class="hint-small">提交将写入 <code>exam_submissions</code>，计入考试提交指标，并作为性能压测之外的正式提交记录。</p>
            </section>
          </aside>
        </div>`;

      const form = root.querySelector('#exam-form');
      const submitBtn = root.querySelector('#exam-submit');
      const studentInput = root.querySelector('#student-no');
      const timerEl = root.querySelector('#exam-timer');
      const resultBox = root.querySelector('#exam-result');
      const inputs = Array.from(root.querySelectorAll('.answer-input'));

      const answeredCount = () => questions.filter((q) => (state.answers[q.question_id] || '').trim() !== '').length;

      const fmtClock = (seconds) => {
        const m = Math.floor(seconds / 60);
        const s = seconds % 60;
        return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
      };

      const timer = setInterval(() => {
        if (state.submitted) return;
        if (!ctx.stale() && timerEl) {
          timerEl.textContent = fmtClock(Math.floor((Date.now() - state.startedAt) / 1000));
        }
      }, 1000);

      const saveDraft = () => {
        if (state.submitted) return;
        try {
          localStorage.setItem(draftKey, JSON.stringify({ student_no: state.studentNo, answers: state.answers }));
        } catch (e) { /* 存储不可用时忽略 */ }
      };
      const scheduleSave = () => {
        clearTimeout(saveTimer);
        saveTimer = setTimeout(saveDraft, 250);
      };

      const updateProgress = () => {
        const answered = answeredCount();
        const pct = questions.length ? Math.round((answered / questions.length) * 100) : 0;
        root.querySelector('#exam-progress').style.width = `${pct}%`;
        root.querySelector('#exam-answered').textContent = `已作答 ${answered} / ${questions.length}`;
        root.querySelector('#dots-summary').textContent = `${answered} / ${questions.length}`;
        root.querySelectorAll('.answer-dot').forEach((btn) => {
          btn.classList.toggle('answered', (state.answers[btn.dataset.target] || '').trim() !== '');
        });
        if (!state.submitted) {
          submitBtn.disabled = !questions.length;
          submitBtn.textContent = answered ? `提交答卷（已答 ${answered}/${questions.length}）` : '提交答卷';
        }
      };

      const paintResult = (res) => {
        const results = res.results || [];
        const byQ = {};
        results.forEach((r) => { byQ[r.question_id] = r; });
        resultBox.innerHTML = `
          <div class="exam-result-card">
            <div class="exam-result-top">
              ${charts.scoreRing(res.score, res.max_score)}
              <div class="exam-result-info">
                <h4>提交成功</h4>
                <p class="muted small">学号 ${esc(res.student_no)}</p>
                <p class="mono small">${esc(res.submission_id)}</p>
                <p class="muted small">${esc(A.fmtFull(res.submitted_at))}</p>
              </div>
            </div>
            <ul class="review-list">
              ${questions.map((q, i) => {
                const r = byQ[q.question_id] || { correct: false, earned: 0, points: q.points };
                return `<li class="${r.correct ? 'ok' : 'bad'}"><span class="rv-icon">${icon(r.correct ? 'check' : 'cross')}</span><span>第 ${i + 1} 题</span><span class="rv-score">${r.earned}/${r.points} 分</span><span class="rv-tag">${r.correct ? '正确' : '未得分'}</span></li>`;
              }).join('')}
            </ul>
            <div class="result-actions">
              <a class="btn btn-soft btn-block" href="#/overview">${icon('overview')}返回总览查看提交计数</a>
              <button class="btn btn-ghost btn-block" id="exam-retry" type="button">重新作答</button>
            </div>
          </div>`;
        root.querySelectorAll('.question-card').forEach((card) => {
          const r = byQ[card.dataset.qid];
          if (!r) return;
          card.classList.add(r.correct ? 'is-correct' : 'is-wrong');
          const rev = card.querySelector('.q-review');
          if (rev) rev.innerHTML = `<span class="tag ${r.correct ? 'tag-green' : 'tag-red'}">${r.correct ? '回答正确' : '未得分'} · ${r.earned}/${r.points} 分</span>`;
        });
        const retry = resultBox.querySelector('#exam-retry');
        if (retry) retry.addEventListener('click', resetExam);
      };

      const submitExam = async () => {
        if (state.submitted || state.locked) return;
        const studentNo = isStudent ? boundStudentNo : studentInput.value.trim();
        if (!studentNo) {
          A.toast(isStudent ? '当前账号未绑定学号，请联系管理员' : '请先填写学号', 'error');
          if (!isStudent) studentInput.focus();
          return;
        }
        const unanswered = questions.length - answeredCount();
        if (unanswered > 0) {
          const ok = await A.confirm({
            title: '还有题目未作答',
            message: `还有 ${unanswered} 道题未填写，确定现在提交吗？`,
            okText: '仍然提交',
            cancelText: '继续作答',
          });
          if (!ok) return;
        }
        state.locked = true;
        submitBtn.disabled = true;
        submitBtn.innerHTML = '<span class="spinner"></span>正在评分…';
        try {
          const res = await A.api(`/api/v1/exams/${examId}/submit`, {
            method: 'POST',
            body: { student_no: studentNo, answers: state.answers },
          });
          if (ctx.stale()) return;
          state.submitted = true;
          state.locked = false;
          state.studentNo = studentNo;
          try { localStorage.removeItem(draftKey); } catch (e) { /* ignore */ }
          inputs.forEach((el) => { el.disabled = true; });
          studentInput.disabled = true;
          submitBtn.disabled = true;
          submitBtn.textContent = '已提交';
          paintResult(res);
          A.toast(`提交成功，得分 ${res.score} / ${res.max_score}`);
          A.state.overview = null;
        } catch (err) {
          if (!ctx.stale()) {
            state.locked = false;
            updateProgress();
            A.toast(`提交失败：${err.message}`, 'error');
          }
        }
      };

      const resetExam = () => {
        state = { studentNo: state.studentNo, answers: {}, submitted: false, locked: false, startedAt: Date.now() };
        resultBox.innerHTML = '';
        inputs.forEach((el) => { el.value = ''; el.disabled = false; });
        studentInput.disabled = isStudent;
        studentInput.value = isStudent ? boundStudentNo : studentInput.value;
        root.querySelectorAll('.question-card').forEach((card) => {
          card.classList.remove('is-correct', 'is-wrong');
          const rev = card.querySelector('.q-review');
          if (rev) rev.innerHTML = '';
        });
        try { localStorage.removeItem(draftKey); } catch (e) { /* ignore */ }
        updateProgress();
        saveDraft();
        root.querySelector('.exam-layout').scrollIntoView({ behavior: 'smooth', block: 'start' });
        A.toast('已重置，可重新作答', 'info');
      };

      inputs.forEach((input, idx) => {
        input.addEventListener('input', () => {
          state.answers[input.dataset.qid] = input.value;
          updateProgress();
          scheduleSave();
        });
        input.addEventListener('keydown', (e) => {
          if (e.key !== 'Enter') return;
          e.preventDefault();
          if (idx < inputs.length - 1) inputs[idx + 1].focus();
          else submitExam();
        });
      });
      studentInput.addEventListener('input', () => {
        state.studentNo = studentInput.value;
        scheduleSave();
      });
      studentInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') { e.preventDefault(); inputs[0] && inputs[0].focus(); }
      });
      form.addEventListener('submit', (e) => { e.preventDefault(); submitExam(); });
      submitBtn.addEventListener('click', submitExam);
      root.querySelectorAll('.answer-dot').forEach((btn) => {
        btn.addEventListener('click', () => {
          const card = root.querySelector(`.question-card[data-qid="${btn.dataset.target}"]`);
          if (!card) return;
          card.scrollIntoView({ behavior: 'smooth', block: 'center' });
          const input = card.querySelector('.answer-input');
          if (input && !state.submitted) setTimeout(() => input.focus({ preventScroll: true }), 220);
        });
      });

      updateProgress();

      return () => {
        clearInterval(timer);
        clearTimeout(saveTimer);
        saveDraft();
      };
    },
  };

  // ============================================================
  // 运维与监控
  // ============================================================
  async function probe(url, check) {
    const t0 = performance.now();
    try {
      const data = await A.api(url);
      const ms = performance.now() - t0;
      return { ok: !!check(data), ms, data, error: '' };
    } catch (err) {
      return { ok: false, ms: performance.now() - t0, data: null, error: err.message || String(err) };
    }
  }

  const isVlabOk = (data) => {
    const text = typeof data === 'string' ? data : JSON.stringify(data || '');
    return /"status"\s*:\s*"(ok|running|healthy)"/i.test(text) || /\bok\b/i.test(text);
  };

  views.ops = {
    async render(root, ctx) {
      const [health, ready, vlab, opsRes, ovRes] = await Promise.allSettled([
        probe('/healthz', (d) => d && d.status === 'ok'),
        probe('/ai-edu/readyz', (d) => d && d.status === 'ready'),
        probe('/vlab/healthz', isVlabOk),
        A.api('/api/v1/ops'),
        A.fetchOverview(),
      ]);
      if (ctx.stale()) return;
      const healthP = health.status === 'fulfilled' ? health.value : { ok: false, ms: 0, error: '请求失败' };
      const readyP = ready.status === 'fulfilled' ? ready.value : { ok: false, ms: 0, error: '请求失败' };
      const vlabP = vlab.status === 'fulfilled' ? vlab.value : { ok: false, ms: 0, error: '请求失败' };
      const ops = opsRes.status === 'fulfilled' ? opsRes.value : null;
      const ov = ovRes.status === 'fulfilled' ? ovRes.value : null;
      const dbName = readyP.ok && readyP.data ? String(readyP.data.db || '').replace('postgres', 'PostgreSQL').replace('sqlite', 'SQLite') : '不可用';

      const probes = [
        { name: 'AI_EDU 服务', path: '/healthz', p: healthP, detail: healthP.ok ? '存活探针通过' : healthP.error || '探活失败', ico: 'server' },
        { name: '数据库就绪', path: '/ai-edu/readyz', p: readyP, detail: readyP.ok ? `后端：${dbName}` : readyP.error || '探活失败', ico: 'database' },
        { name: 'optics-vlab', path: '/vlab/healthz', p: vlabP, detail: vlabP.ok ? '业务依赖正常' : vlabP.error || '探活失败', ico: 'zap' },
      ];

      const host = location.hostname || 'localhost';
      const proto = location.protocol;
      const links = [
        { title: 'Gitea 代码托管', desc: '仓库、Webhook、Actions 流水线', url: '/', code: `${proto}//${location.host}/`, ico: 'git' },
        { title: 'Grafana 监控大盘', desc: 'AI_EDU 总览、日志与延迟面板', url: '/monitor/', code: `${proto}//${location.host}/monitor/`, ico: 'activity' },
        { title: 'Prometheus 抓取目标', desc: '指标查询、目标健康与告警规则', url: `http://${host}:9090/targets`, code: `http://${host}:9090`, ico: 'search' },
        { title: 'Alertmanager 告警', desc: '告警分组、静默与通知记录', url: `http://${host}:9093`, code: `http://${host}:9093`, ico: 'alert' },
        { title: 'optics-vlab 实验服务', desc: '被探活与告警演练的业务依赖', url: '/vlab/', code: `${proto}//${location.host}/vlab/`, ico: 'zap' },
        { title: '总览聚合 API', desc: '门户首页使用的只读 JSON 接口', url: '/api/v1/overview', code: '/api/v1/overview', ico: 'key' },
      ];

      const metrics = [
        ['备份恢复 RTO', '7s / 7s', '目标 ≤30 分钟 · 演练 2 次'],
        ['备份 RPO', '7~8s', '目标 ≤24 小时'],
        ['滚动更新耗时', '12.37s', '129 次探活 0 失败'],
        ['回滚耗时', '15.32s', '156 次探活 0 失败'],
        ['压测 P95（200 并发）', '24.82ms', '目标 ≤500ms'],
        ['压测错误率', '0.00%', '目标 <0.1%'],
        ['判分一致率', '100%', 'local 5/5 · docker 4/4'],
        ['CI 排队 P95', '37.3s', '目标 ≤120s'],
      ];

      const eventBars = ops && (ops.event_types || []).length
        ? (() => {
            const max = Math.max(...ops.event_types.map((e) => e.count), 1);
            return ops.event_types.map((e) => `<a class="bar-row bar-link" href="#/events?type=${encodeURIComponent(e.event_type)}" title="下钻该类型事件">
              <span class="bar-label mono">${esc(e.event_type)}</span>
              <span class="bar-track"><span class="bar-fill" style="width:${Math.max(4, Math.round((e.count / max) * 100))}%;display:block;height:100%"></span></span>
              <span class="bar-count">${A.fmtNum(e.count)}</span>
            </a>`).join('');
          })()
        : '<div class="empty-state compact"><p>暂无事件数据</p></div>';

      root.innerHTML = `
        <section class="probe-grid">
          ${probes.map((item) => `
            <div class="probe-card ${item.p.ok ? 'is-ok' : 'is-bad'}">
              <div class="probe-head">
                <span class="probe-ico">${icon(item.ico)}</span>
                <div><strong>${esc(item.name)}</strong><code>${esc(item.path)}</code></div>
                <span class="probe-pill"><span class="dot"></span>${item.p.ok ? '正常' : '异常'}</span>
              </div>
              <div class="probe-body">
                <span class="probe-latency">${item.p.ms.toFixed(1)}<small>ms</small></span>
                <span class="probe-detail">${esc(item.detail)}</span>
              </div>
            </div>`).join('')}
        </section>

        <section class="grid-2">
          <div class="card">
            ${cardHead({
              title: '实时运行摘要',
              desc: '来自 GET /api/v1/ops 的轻量运维指标（不暴露原始指标文本）',
              iconName: 'server',
              right: `<button class="btn btn-soft btn-sm" id="ops-refresh" type="button">${icon('refresh')}重新探活</button>`,
            })}
            ${ops ? `
              <div class="ops-stat-grid">
                <div class="ops-stat"><span>服务运行时长</span><strong>${ops.uptime_seconds !== null && ops.uptime_seconds !== undefined ? esc(A.fmtDuration(ops.uptime_seconds)) : '—'}</strong></div>
                <div class="ops-stat"><span>数据库引擎</span><strong>${esc(ops.db_backend === 'postgres' ? 'PostgreSQL' : ops.db_backend === 'sqlite' ? 'SQLite' : ops.db_backend || '—')}</strong></div>
                <div class="ops-stat"><span>入库延迟均值</span><strong>${esc(A.fmtSeconds(ops.ingest_lag && ops.ingest_lag.avg_seconds))}</strong></div>
                <div class="ops-stat"><span>入库延迟最大</span><strong>${esc(A.fmtSeconds(ops.ingest_lag && ops.ingest_lag.max_seconds))}</strong></div>
                <div class="ops-stat"><span>最近事件入库</span><strong class="sm">${esc(ops.latest_event_at ? A.fmtTime(ops.latest_event_at) : '—')}</strong></div>
                <div class="ops-stat"><span>最近考试提交</span><strong class="sm">${esc(ops.latest_submission_at ? A.fmtTime(ops.latest_submission_at) : '—')}</strong></div>
              </div>
              <h4 class="sub-title">事件类型分布（点击下钻事件流）</h4>
              <div class="bars">${eventBars}</div>
            ` : errorCard('运维摘要接口暂不可用')}
          </div>
          <div class="card">
            ${cardHead({ title: '监控告警链路', desc: '指标采集 → 规则评估 → 告警路由 → 通知送达', iconName: 'alert' })}
            <div class="flow-chips">
              <span class="flow-chip">${icon('activity')}Prometheus 抓取</span><span class="flow-arrow">${icon('arrowRight')}</span>
              <span class="flow-chip">${icon('filter')}告警规则评估</span><span class="flow-arrow">${icon('arrowRight')}</span>
              <span class="flow-chip">${icon('alert')}Alertmanager 分组</span><span class="flow-arrow">${icon('arrowRight')}</span>
              <span class="flow-chip">${icon('external')}alert-relay 送达</span>
            </div>
            <div class="ops-round">平台共 ${ov ? A.fmtNum(ov.counts.signals) : '—'} 条信号、${ov ? A.fmtNum(ov.counts.assessments) : '—'} 条测评记录在监控范围内；Grafana 大盘与本页使用同一数据源。</div>
            <h4 class="sub-title">监控与运维入口</h4>
            <div class="link-grid compact">
              ${links.map((l) => `<a class="link-card" href="${esc(l.url)}" target="_blank" rel="noopener">
                <span class="link-ico">${icon(l.ico)}</span>
                <span class="link-text"><strong>${esc(l.title)}</strong><span>${esc(l.desc)}</span><code title="${esc(l.code)}">${esc(l.code)}</code></span>
                <span class="link-go">${icon('external')}</span>
              </a>`).join('')}
            </div>
          </div>
        </section>

        <section class="card">
          ${cardHead({ title: '运维实测摘要', desc: '2026-12-18 实测结果；原始数据位于 reports/generated/ 与 docs/verification.md', iconName: 'shield' })}
          <div class="metric-grid">
            ${metrics.map(([label, value, hint]) => `<div class="metric-card"><span class="metric-label">${esc(label)}</span><strong class="metric-value">${esc(value)}</strong><span class="metric-hint">${esc(hint)}</span></div>`).join('')}
          </div>
        </section>`;

      root.querySelector('#ops-refresh').addEventListener('click', () => A.reload({ preserveScroll: true }));
    },
  };

  // ============================================================
  // 架构与验收
  // ============================================================
  views.architecture = {
    async render(root, ctx) {
      let authCfg = { roles: [], permission_catalog: {} };
      try {
        const cfg = await A.api('/api/v1/auth/config');
        if (ctx.stale()) return;
        if (cfg && typeof cfg === 'object') authCfg = cfg;
      } catch (e) { /* 权限矩阵加载失败时降级隐藏，不影响架构页其余内容 */ }

      const layers = [
        {
          name: '接入层', tone: 'blue', desc: 'HTTPS 入口、代码托管与门户',
          nodes: [
            { name: 'Nginx 反向代理', sub: 'HTTPS · 限流 · 路由', ico: 'shield' },
            { name: 'Gitea 代码托管', sub: '仓库 · Webhook · Actions', ico: 'git' },
            { name: '学习工程门户', sub: '零依赖 SPA · /portal/', ico: 'overview' },
            { name: 'act_runner', sub: 'CI 作业执行器', ico: 'play' },
          ],
        },
        {
          name: '事件核心', tone: 'teal', desc: 'packages/ai_edu：只追加事实，纯函数派生',
          nodes: [
            { name: 'Webhook 适配器', sub: 'HMAC 验签 · 幂等入库', ico: 'key' },
            { name: 'events 事件表', sub: '不可变 · 内容指纹去重', ico: 'database' },
            { name: 'signals 信号派生', sub: 'code_commit · build_test', ico: 'activity' },
            { name: 'replay 重放校验', sub: 'SQLite ↔ PostgreSQL 比对', ico: 'refresh' },
          ],
        },
        {
          name: '教学服务', tone: 'violet', desc: '判分与考试的业务闭环',
          nodes: [
            { name: '判分沙箱', sub: 'Docker / local 双后端', ico: 'shield' },
            { name: '三态判分核心', sub: 'PASS / FAIL / UNDETERMINED', ico: 'check' },
            { name: '自动测评记录', sub: 'grade_results · 可追溯', ico: 'stream' },
            { name: '在线考试', sub: '题库 · 即时评分', ico: 'exam' },
          ],
        },
        {
          name: '平台保障', tone: 'amber', desc: '可观测、可恢复、可弹性',
          nodes: [
            { name: 'SQLite / PostgreSQL', sub: '开发基线 · 生产后端', ico: 'database' },
            { name: 'Prometheus + Grafana', sub: '指标 · 大盘 · Loki 日志', ico: 'activity' },
            { name: '备份与恢复演练', sub: 'RPO 7s · RTO 7s', ico: 'refresh' },
            { name: 'k3s + Helm + k6', sub: '滚动更新 · 回滚 · 压测', ico: 'zap' },
          ],
        },
      ];

      const flow = [
        ['git push', '学生向 Gitea 仓库推送代码'],
        ['HMAC 验签', 'Webhook 适配器校验签名与载荷'],
        ['事件入库', '内容指纹幂等，只追加写入 events'],
        ['信号派生', '纯函数物化 code_commit / build_test'],
        ['判分与看板', '三态判分落库 · Prometheus 指标 · 门户下钻展示'],
      ];

      const stack = [
        ['前端', ['原生 JavaScript', 'CSS 变量深浅主题', 'SVG 图表', '零外部依赖', 'Hash 路由下钻']],
        ['核心服务', ['Python 标准库 HTTP', 'SQLite / PostgreSQL', '事件溯源', 'prometheus_client']],
        ['CI / 判分', ['Gitea Actions', 'act_runner', 'Docker 沙箱', '三态判分']],
        ['运维保障', ['Docker Compose', 'k3s + Helm', 'Prometheus / Grafana / Loki', 'Alertmanager']],
        ['安全合规', ['自签 HTTPS', 'HMAC-SHA256', '等保二级自查', 'Pod Security Restricted']],
        ['测试验证', ['pytest 自动化测试', 'k6 200 VU 压测', '备份恢复演练', '滚动更新演练']],
      ];

      const acceptance = [
        ['1', '试点规模：≥5 仓库、≥50 实名账号', 'pending', '待补', '平台下钻（账号 / 仓库）与脚本就绪；可用演练数据批量生成并如实标注'],
        ['2', 'CI 覆盖率 100%，排队 P95 ≤2 分钟', 'done', '已实测', '3/3 仓库接入；覆盖率 100%；排队 2.2~37.3s（P95 37.3s）'],
        ['3', '判分一致率 100%，环境故障判未判定', 'done', '已实测', 'local 5/5、docker 沙箱 4/4 均一致；故障注入 → UNDETERMINED'],
        ['4', 'Webhook 到信号入库延迟 ≤1 分钟', 'done', '已实测', 'alice 实名 push 到信号可见用时 2.9s'],
        ['5', '重复投递不产生重复信号', 'done', '已实测', '内容指纹幂等键 + 唯一约束，重复投递被去重'],
        ['6', '核心代码 0 改动，只改适配器；make check 通过', 'done', '已实测', '适配器独立目录；ruff + compileall 全部通过'],
        ['7', 'SQLite → PostgreSQL 重放结果一致', 'done', '已实测', '临时 PG 库跨库比对 ok=true，摘要完全一致'],
        ['8', '学期内服务可用率 ≥99.5%', 'doing', '持续观测', '双副本 / HPA / PDB / 健康探针已就绪，待长期运行统计'],
        ['9', 'RPO ≤24h、RTO ≤30 分钟，演练 ≥2 次', 'done', '已实测', '两次演练：RTO 7s/7s、RPO 7~8s，恢复行数一致'],
        ['10', '滚动更新零停机，回滚 ≤5 分钟', 'done', '已实测', '更新 12.37s（129 次探活 0 失败），回滚 15.32s（156 次 0 失败）'],
        ['11', '200 并发考试 P95 ≤500ms、错误率 <0.1%', 'done', '已实测', 'P95 24.82ms、错误率 0.00%、checks 100%（47009/47009）'],
        ['12', '等保二级技术自查清单与整改闭环', 'pending', '待补证据', '清单与整改台账 R1–R8 已建立，逐条证据截图待补齐'],
        ['13', '论文、Runbook、代码、演示视频、2 篇博客', 'doing', '部分交付', 'Runbook / 代码 / 2 篇技术博客已就绪；论文与演示视频进行中'],
      ];

      const statusChip = (type, label) => {
        const cls = type === 'done' ? 'tag-green' : type === 'doing' ? 'tag-amber' : 'tag-muted';
        return `<span class="tag ${cls}">${esc(label)}</span>`;
      };

      root.innerHTML = `
        <section class="card">
          ${cardHead({
            title: '总体架构',
            desc: '四层结构：接入层 → 事件核心 → 教学服务 → 平台保障；核心域通过适配器解耦外部代码托管平台',
            iconName: 'architecture',
          })}
          <div class="arch">
            ${layers.map((layer) => `
              <div class="arch-layer tone-${layer.tone}">
                <div class="arch-label"><strong>${esc(layer.name)}</strong><span>${esc(layer.desc)}</span></div>
                <div class="arch-nodes">
                  ${layer.nodes.map((n, i) => `
                    <div class="arch-node">
                      <span class="arch-node-ico">${icon(n.ico)}</span>
                      <div><strong>${esc(n.name)}</strong><span>${esc(n.sub)}</span></div>
                    </div>
                    ${i < layer.nodes.length - 1 ? `<span class="arch-arrow">${icon('arrowRight')}</span>` : ''}`).join('')}
                </div>
              </div>`).join('')}
          </div>
          <div class="note" style="margin-top:16px">${icon('info')}<span>核心链路：<code>packages/ai_edu</code> 只依赖「事件 → 信号 → 判分」模型；接入 Gitea 的验签、载荷转换与 API 回补全部放在 <code>packages/adapters/gitea.py</code>，满足「核心零改动」约束。</span></div>
        </section>

        <section class="card">
          ${cardHead({ title: '数据流：一次提交的完整旅程', desc: '从 git push 到学习信号与判分结论，再到门户逐层下钻', iconName: 'stream' })}
          <div class="flow-steps">
            ${flow.map(([title, desc], i) => `<div class="flow-step"><span class="flow-no">${i + 1}</span><strong>${esc(title)}</strong><p>${esc(desc)}</p></div>`).join('')}
          </div>
        </section>

        <section class="card">
          ${cardHead({ title: '门户下钻路径', desc: '总览 → 列表 → 详情 → 证据，每一层都带面包屑与返回入口', iconName: 'filter' })}
          <div class="drill-map">
            ${[
              ['总览', '#/overview', 'KPI / 趋势 / 环图入口'],
              ['学习账号', '#/accounts', '实名账号列表与检索'],
              ['账号下钻', '#/account/alice', '趋势 · 仓库 · 信号 · 测评'],
              ['仓库下钻', '#/repo/alice/project-a', 'CI 结论 · 贡献者 · 提交'],
              ['学习信号 / 事件流', '#/signals', '按账号 / 仓库 / 日期 / 事件过滤'],
              ['自动测评', '#/assessments', '按结论 / 账号 / 仓库筛选'],
            ].map(([label, href, desc], i) => `
              <div class="drill-node">
                <span class="drill-no">${i + 1}</span>
                <div><a class="entity-link" href="${href}">${esc(label)}</a><p>${esc(desc)}</p></div>
              </div>
              ${i < 5 ? `<span class="drill-arrow">${icon('arrowRight')}</span>` : ''}`).join('')}
          </div>
        </section>

        <section class="card">
          ${cardHead({ title: '技术栈', desc: '全部组件均可在本机 WSL2 与单节点 k3s 上复现', iconName: 'server' })}
          <div class="stack-grid">
            ${stack.map(([group, chips]) => `<div class="stack-group"><h4>${esc(group)}</h4><div class="chip-wrap">${chips.map((c) => `<span class="chip">${esc(c)}</span>`).join('')}</div></div>`).join('')}
          </div>
        </section>

        ${(authCfg.roles || []).length ? `<section class="card">
          ${cardHead({ title: '角色与权限矩阵（RBAC）', desc: '认证 → CSRF → 角色权限在服务端 HTTP 层依次强制校验；前端仅按 permissions 控制显示，不作为安全边界', iconName: 'lock' })}
          <div class="table-wrap">
            <table class="data-table matrix-table">
              <thead><tr><th>权限</th><th>说明</th>${authCfg.roles.map((r) => `<th class="center">${roleBadge(r.role)}</th>`).join('')}</tr></thead>
              <tbody>
                ${Object.entries(authCfg.permission_catalog || {}).map(([perm, label]) => `<tr>
                  <td><code>${esc(perm)}</code></td>
                  <td class="muted">${esc(label)}</td>
                  ${authCfg.roles.map((r) => `<td class="center">${(r.permissions || []).includes(perm) ? `<span class="perm-yes" title="${esc(r.label)} 拥有该权限">${icon('check')}</span>` : '<span class="perm-no">—</span>'}</td>`).join('')}
                </tr>`).join('')}
              </tbody>
            </table>
          </div>
          <div class="note" style="margin-top:14px">${icon('shield')}<span><strong>数据范围隔离：</strong>学生仅能读取本人学习账号的信号、事件、测评、仓库与账号详情，越权查询返回 <code>403</code>；在线考试与测评写入由服务端强制绑定登录身份，无法通过前端参数伪造他人。管理员停用或变更用户角色后旧会话立即失效。</span></div>
        </section>` : ''}

        <section class="card">
          ${cardHead({ title: '任务书 13 项指标对照', desc: '实测数据截至 2026-12-18；未完成项如实标注，不把「待办」写成「已完成」', iconName: 'check' })}
          <div class="table-wrap">
            <table>
              <thead><tr><th>#</th><th>任务书指标</th><th>状态</th><th>实测结果 / 当前说明</th></tr></thead>
              <tbody>
                ${acceptance.map(([no, item, type, label, result]) => `<tr>
                  <td class="mono muted">${esc(no)}</td>
                  <td>${esc(item)}</td>
                  <td class="nowrap">${statusChip(type, label)}</td>
                  <td class="muted">${esc(result)}</td>
                </tr>`).join('')}
              </tbody>
            </table>
          </div>
          <p class="hint-small" style="margin-top:12px">原始证据：<code>reports/generated/</code>（JSON / 演练报告）与 <code>docs/verification.md</code>；过程记录见 <code>docs/change-log.md</code>。</p>
        </section>`;
    },
  };

  // ============================================================
  // 用户与权限（管理员）
  // ============================================================
  const ROLE_META = {
    admin: { cls: 'role-admin', ico: 'shield' },
    teacher: { cls: 'role-teacher', ico: 'users' },
    student: { cls: 'role-student', ico: 'user' },
    system: { cls: 'role-muted', ico: 'settings' },
  };

  function roleBadge(role) {
    const meta = ROLE_META[role] || { cls: 'role-muted', ico: 'user' };
    return `<span class="role-badge ${meta.cls}">${icon(meta.ico)}${esc(A.roleLabel(role) || role)}</span>`;
  }

  const PASSWORD_RULE = '至少 10 位，且包含大写字母、小写字母、数字、符号中的至少三类';

  function openUserCreateModal(roles, onDone) {
    A.modal.open(`
      <form id="user-create-form" class="modal-form" autocomplete="off" novalidate>
        <div class="modal-form-head">
          <span class="card-icon">${icon('userCheck')}</span>
          <div><h3>新建用户</h3><p class="muted small">创建后即可使用用户名与初始密码登录；口令以 PBKDF2-SHA256 加盐存储</p></div>
        </div>
        <div class="form-grid-2">
          <div class="form-field">
            <label for="nu-username">用户名 *</label>
            <input id="nu-username" type="text" autocomplete="off" placeholder="2~32 位小写字母 / 数字 / . _ -" required>
          </div>
          <div class="form-field">
            <label for="nu-role">角色 *</label>
            <select id="nu-role">${roles.map((r) => `<option value="${esc(r.role)}" ${r.role === 'student' ? 'selected' : ''}>${esc(r.label)}（${esc(r.role)}）</option>`).join('')}</select>
          </div>
        </div>
        <div class="form-grid-2">
          <div class="form-field"><label for="nu-display">显示姓名</label><input id="nu-display" type="text" placeholder="例如 张三"></div>
          <div class="form-field"><label for="nu-email">邮箱</label><input id="nu-email" type="email" placeholder="name@example.edu.cn"></div>
        </div>
        <div class="form-grid-2">
          <div class="form-field"><label for="nu-account">关联学习账号</label><input id="nu-account" type="text" placeholder="学生默认与用户名一致"></div>
          <div class="form-field"><label for="nu-student-no">学号</label><input id="nu-student-no" type="text" placeholder="例如 2328921001"></div>
        </div>
        <div class="form-grid-2">
          <div class="form-field"><label for="nu-password">初始密码 *</label><input id="nu-password" type="password" autocomplete="new-password" placeholder="输入初始密码"></div>
          <div class="form-field"><label for="nu-password2">确认密码 *</label><input id="nu-password2" type="password" autocomplete="new-password" placeholder="再次输入"></div>
        </div>
        <p class="form-hint">${icon('info')}<span>${esc(PASSWORD_RULE)}</span></p>
        <div id="nu-error" class="auth-error" role="alert" hidden></div>
        <div class="confirm-actions">
          <button class="btn btn-ghost" type="button" data-modal-close>取消</button>
          <button class="btn btn-primary" id="nu-submit" type="submit">创建用户</button>
        </div>
      </form>`, { className: 'modal-md' });
    const form = document.getElementById('user-create-form');
    const errBox = document.getElementById('nu-error');
    const submit = document.getElementById('nu-submit');
    const fail = (msg) => { errBox.hidden = false; errBox.textContent = msg; };
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const value = (id) => (document.getElementById(id).value || '').trim();
      const username = value('nu-username').toLowerCase();
      const password = document.getElementById('nu-password').value || '';
      const password2 = document.getElementById('nu-password2').value || '';
      if (!username) return fail('请填写用户名');
      if (!password) return fail('请填写初始密码');
      if (password !== password2) return fail('两次输入的密码不一致');
      errBox.hidden = true;
      submit.disabled = true;
      submit.textContent = '正在创建…';
      try {
        await A.api('/api/v1/users', {
          method: 'POST',
          body: {
            username,
            password,
            role: document.getElementById('nu-role').value,
            display_name: value('nu-display') || undefined,
            email: value('nu-email') || undefined,
            account: value('nu-account') || undefined,
            student_no: value('nu-student-no') || undefined,
          },
        });
        A.modal.close();
        A.toast(`用户 ${username} 已创建`);
        if (onDone) onDone();
      } catch (err) {
        fail(err && err.message ? err.message : '创建失败');
        submit.disabled = false;
        submit.textContent = '创建用户';
      }
    });
    setTimeout(() => { const el = document.getElementById('nu-username'); if (el) el.focus(); }, 30);
  }

  function openUserEditModal(user, roles, selfName, onDone) {
    const isSelf = user.username === selfName;
    A.modal.open(`
      <form id="user-edit-form" class="modal-form" autocomplete="off" novalidate>
        <div class="modal-form-head">
          <span class="card-icon">${icon('edit')}</span>
          <div><h3>编辑用户 · ${esc(user.username)}</h3><p class="muted small">变更角色会立即吊销该用户的全部会话${isSelf ? '（当前登录账号不可修改自己的角色）' : ''}</p></div>
        </div>
        <div class="form-grid-2">
          <div class="form-field"><label for="eu-display">显示姓名</label><input id="eu-display" type="text" value="${esc(user.display_name || '')}"></div>
          <div class="form-field">
            <label for="eu-role">角色</label>
            <select id="eu-role" ${isSelf ? 'disabled' : ''}>
              ${roles.map((r) => `<option value="${esc(r.role)}" ${r.role === user.role ? 'selected' : ''}>${esc(r.label)}（${esc(r.role)}）</option>`).join('')}
            </select>
          </div>
        </div>
        <div class="form-grid-2">
          <div class="form-field"><label for="eu-email">邮箱</label><input id="eu-email" type="email" value="${esc(user.email || '')}" placeholder="name@example.edu.cn"></div>
          <div class="form-field"><label for="eu-student-no">学号</label><input id="eu-student-no" type="text" value="${esc(user.student_no || '')}" placeholder="例如 2328921001"></div>
        </div>
        <div class="form-field">
          <label for="eu-account">关联学习账号</label>
          <input id="eu-account" type="text" value="${esc(user.account || '')}" placeholder="学生账号对应 identities.account">
          <span class="field-hint">${icon('info')}<span>学生只能查看该学习账号名下的信号、仓库与测评；留空时学生将默认使用用户名。</span></span>
        </div>
        <div id="eu-error" class="auth-error" role="alert" hidden></div>
        <div class="confirm-actions">
          <button class="btn btn-ghost" type="button" data-modal-close>取消</button>
          <button class="btn btn-primary" id="eu-submit" type="submit">保存修改</button>
        </div>
      </form>`, { className: 'modal-md' });
    const form = document.getElementById('user-edit-form');
    const errBox = document.getElementById('eu-error');
    const submit = document.getElementById('eu-submit');
    const fail = (msg) => { errBox.hidden = false; errBox.textContent = msg; };
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const value = (id) => (document.getElementById(id).value || '').trim();
      const patch = {
        display_name: value('eu-display') || null,
        email: value('eu-email') || null,
        student_no: value('eu-student-no') || null,
        account: value('eu-account') || null,
      };
      if (!isSelf) {
        const nextRole = document.getElementById('eu-role').value;
        if (nextRole !== user.role) patch.role = nextRole;
      }
      errBox.hidden = true;
      submit.disabled = true;
      submit.textContent = '正在保存…';
      try {
        await A.api(`/api/v1/users/${encodeURIComponent(user.username)}`, { method: 'PATCH', body: patch });
        A.modal.close();
        A.toast('用户信息已更新');
        if (onDone) onDone();
      } catch (err) {
        fail(err && err.message ? err.message : '保存失败');
        submit.disabled = false;
        submit.textContent = '保存修改';
      }
    });
  }

  function openUserResetModal(user, selfName, onDone) {
    const isSelf = user.username === selfName;
    A.modal.open(`
      <form id="user-reset-form" class="modal-form" autocomplete="off" novalidate>
        <div class="modal-form-head">
          <span class="card-icon">${icon('key')}</span>
          <div><h3>重置密码 · ${esc(user.username)}</h3><p class="muted small">重置后该用户的所有会话立即失效，需使用新密码重新登录${isSelf ? '（这正是当前登录账号，重置后需要重新登录）' : ''}</p></div>
        </div>
        <div class="form-field"><label for="ru-password">新密码 *</label><input id="ru-password" type="password" autocomplete="new-password" placeholder="输入新密码"></div>
        <div class="form-field"><label for="ru-password2">确认新密码 *</label><input id="ru-password2" type="password" autocomplete="new-password" placeholder="再次输入新密码"></div>
        <p class="form-hint">${icon('info')}<span>${esc(PASSWORD_RULE)}</span></p>
        <div id="ru-error" class="auth-error" role="alert" hidden></div>
        <div class="confirm-actions">
          <button class="btn btn-ghost" type="button" data-modal-close>取消</button>
          <button class="btn btn-danger" id="ru-submit" type="submit">重置密码</button>
        </div>
      </form>`, { className: 'modal-sm' });
    const form = document.getElementById('user-reset-form');
    const errBox = document.getElementById('ru-error');
    const submit = document.getElementById('ru-submit');
    const fail = (msg) => { errBox.hidden = false; errBox.textContent = msg; };
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const pwd = document.getElementById('ru-password').value || '';
      const pwd2 = document.getElementById('ru-password2').value || '';
      if (!pwd) return fail('请输入新密码');
      if (pwd !== pwd2) return fail('两次输入的新密码不一致');
      errBox.hidden = true;
      submit.disabled = true;
      submit.textContent = '正在重置…';
      try {
        await A.api(`/api/v1/users/${encodeURIComponent(user.username)}/password`, { method: 'POST', body: { new_password: pwd } });
        A.modal.close();
        if (isSelf) {
          A.toast('密码已重置，请重新登录');
          setTimeout(() => location.reload(), 400);
          return;
        }
        A.toast(`已重置 ${user.username} 的密码，其会话已失效`);
        if (onDone) onDone();
      } catch (err) {
        fail(err && err.message ? err.message : '重置失败');
        submit.disabled = false;
        submit.textContent = '重置密码';
      }
    });
    setTimeout(() => { const el = document.getElementById('ru-password'); if (el) el.focus(); }, 30);
  }

  function permissionMatrixTable(roles, catalog) {
    return `<div class="table-wrap">
      <table class="data-table matrix-table">
        <thead><tr><th>权限</th><th>说明</th>${roles.map((r) => `<th class="center">${roleBadge(r.role)}</th>`).join('')}</tr></thead>
        <tbody>
          ${Object.entries(catalog).map(([perm, label]) => `<tr>
            <td><code>${esc(perm)}</code></td>
            <td class="muted">${esc(label)}</td>
            ${roles.map((r) => `<td class="center">${(r.permissions || []).includes(perm) ? `<span class="perm-yes" title="${esc(r.label)} 拥有该权限">${icon('check')}</span>` : '<span class="perm-no">—</span>'}</td>`).join('')}
          </tr>`).join('')}
        </tbody>
      </table>
    </div>`;
  }

  views.users = {
    async render(root, ctx) {
      const params = ctx.params || {};
      const f = { role: params.role || '', status: params.status || '' };
      let query = params.q || '';
      let data = await A.api('/api/v1/users');
      if (ctx.stale()) return;
      let items = data.items || [];
      const roles = data.roles || [];
      const catalog = data.permission_catalog || {};
      const selfName = (A.state.user && A.state.user.username) || '';

      const counts = {
        total: items.length,
        active: items.filter((u) => u.active).length,
        admin: items.filter((u) => u.role === 'admin').length,
        teacher: items.filter((u) => u.role === 'teacher').length,
        student: items.filter((u) => u.role === 'student').length,
      };

      root.innerHTML = `
        <section class="stat-strip">
          ${miniStat('用户总数', A.fmtNum(counts.total), 'blue', `管理员 ${counts.admin} · 教师 ${counts.teacher} · 学生 ${counts.student}`)}
          ${miniStat('已启用账号', A.fmtNum(counts.active), 'green', `停用 ${counts.total - counts.active} 个`)}
          ${miniStat('教师账号', A.fmtNum(counts.teacher), 'violet', '可查看全班并写入测评')}
          ${miniStat('学生账号', A.fmtNum(counts.student), 'teal', '仅可访问本人数据')}
        </section>

        <section class="card">
          ${cardHead({
            title: '用户与角色',
            desc: '角色与数据范围由服务端强制校验；停用或变更角色后该用户已有会话立即失效，全部管理操作写入审计日志',
            iconName: 'settings',
            right: `<button class="btn btn-primary btn-sm" id="user-new" type="button">${icon('plus')}新建用户</button>`,
          })}
          <div class="toolbar user-toolbar">
            <div class="search-box">
              ${icon('search')}
              <input id="user-search" type="search" placeholder="搜索用户名 / 姓名 / 学号 / 学习账号 / 邮箱" value="${esc(query)}">
            </div>
            <div class="segmented" id="user-role" role="group" aria-label="按角色筛选">
              ${[['', '全部角色'], ['admin', '管理员'], ['teacher', '教师'], ['student', '学生']].map(([val, label]) => `<button type="button" class="${f.role === val ? 'active' : ''}" data-role="${val}">${label}</button>`).join('')}
            </div>
            <select id="user-status" class="select-input" aria-label="按状态筛选">
              <option value="">全部状态</option>
              <option value="active" ${f.status === 'active' ? 'selected' : ''}>已启用</option>
              <option value="disabled" ${f.status === 'disabled' ? 'selected' : ''}>已停用</option>
            </select>
            <span class="muted small" id="user-shown"></span>
          </div>
          <div class="table-wrap">
            <table class="data-table user-table">
              <thead><tr><th>用户</th><th>角色</th><th>学习账号 / 学号</th><th>联系方式</th><th>状态</th><th>最近登录</th><th class="col-actions">操作</th></tr></thead>
              <tbody id="user-rows"></tbody>
            </table>
          </div>
        </section>

        <section class="card">
          ${cardHead({ title: '角色与权限矩阵', desc: '权限在 HTTP 层统一强制校验；前端仅按当前账号的 permissions 控制显示，不作为安全边界', iconName: 'shield' })}
          ${permissionMatrixTable(roles, catalog)}
          <p class="hint-small" style="margin-top:12px">${icon('info')} 当前登录：<strong>${esc(A.state.user ? (A.state.user.display_name || A.state.user.username) : '')}</strong>（${esc(A.roleLabel(A.state.user && A.state.user.role))}）。系统至少保留一个启用的管理员，且不能停用或降级当前登录账号。</p>
        </section>`;

      const rowsEl = root.querySelector('#user-rows');
      const shownEl = root.querySelector('#user-shown');
      const reload = () => A.reload({ preserveScroll: true });

      const filtered = () => {
        const q = query.trim().toLowerCase();
        return items.filter((u) => {
          if (f.role && u.role !== f.role) return false;
          if (f.status === 'active' && !u.active) return false;
          if (f.status === 'disabled' && u.active) return false;
          if (!q) return true;
          return [u.username, u.display_name, u.student_no, u.account, u.email, u.role_label].join(' ').toLowerCase().includes(q);
        });
      };

      const paint = () => {
        const list = filtered();
        if (shownEl) shownEl.textContent = `显示 ${list.length} / ${items.length} 个用户`;
        if (!list.length) {
          rowsEl.innerHTML = `<tr><td colspan="7">${emptyState('users', '没有符合条件的用户', '调整搜索关键词或筛选条件，或点击右上角新建用户。')}</td></tr>`;
          return;
        }
        rowsEl.innerHTML = list.map((u) => {
          const name = u.display_name || u.username;
          const isSelf = u.username === selfName;
          const initial = String(name || '?').trim().slice(0, 1).toUpperCase() || '?';
          const source = u.auth_source === 'gitea'
            ? `<span class="tag tag-muted" title="Gitea 统一认证${u.gitea_login ? `：${esc(u.gitea_login)}` : ''}">Gitea 登录</span>`
            : '';
          return `<tr class="${u.active ? '' : 'is-disabled'}">
            <td>
              <div class="user-cell">
                <span class="avatar user-avatar role-${esc(u.role)}">${esc(initial)}</span>
                <div>
                  <strong>${esc(name)}</strong>${isSelf ? ' <span class="tag tag-blue">当前登录</span>' : ''}
                  <div class="cell-sub"><span class="mono">${esc(u.username)}</span> ${source}</div>
                </div>
              </div>
            </td>
            <td>${roleBadge(u.role)}</td>
            <td>${u.account ? `<span class="mono">${esc(u.account)}</span>` : '<span class="muted">—</span>'}${u.student_no ? `<div class="cell-sub">学号 ${esc(u.student_no)}</div>` : ''}</td>
            <td class="small">${u.email ? esc(u.email) : '<span class="muted">未填写</span>'}<div class="cell-sub">信号 ${A.fmtNum(u.signals)} · 测评 ${A.fmtNum(u.assessments)}</div></td>
            <td>${u.active ? '<span class="status-dot is-on"><i></i>已启用</span>' : '<span class="status-dot is-off"><i></i>已停用</span>'}</td>
            <td class="small muted">${u.last_login_at ? esc(A.fmtFull(u.last_login_at)) : '从未登录'}</td>
            <td class="col-actions">
              <div class="row-actions">
                <button class="btn btn-soft btn-sm" data-act="edit" data-user="${esc(u.username)}" type="button" title="编辑资料与角色">${icon('edit')}编辑</button>
                ${u.auth_source === 'local' ? `<button class="btn btn-ghost btn-sm" data-act="reset" data-user="${esc(u.username)}" type="button" title="重置密码">${icon('key')}重置</button>` : ''}
                <button class="btn btn-ghost btn-sm ${u.active ? 'btn-quiet-danger' : ''}" data-act="toggle" data-user="${esc(u.username)}" type="button" ${isSelf ? 'disabled title="不能停用当前登录账号"' : ''}>${u.active ? '停用' : '启用'}</button>
              </div>
            </td>
          </tr>`;
        }).join('');
      };

      paint();

      root.querySelector('#user-new').addEventListener('click', () => openUserCreateModal(roles, reload));
      root.querySelector('#user-search').addEventListener('input', (e) => {
        query = e.target.value;
        A.updateQuery({ q: query.trim() });
        paint();
      });
      root.querySelector('#user-role').addEventListener('click', (e) => {
        const btn = e.target.closest('button[data-role]');
        if (!btn) return;
        f.role = btn.dataset.role;
        root.querySelectorAll('#user-role button').forEach((b) => b.classList.toggle('active', b === btn));
        A.updateQuery({ role: f.role });
        paint();
      });
      root.querySelector('#user-status').addEventListener('change', (e) => {
        f.status = e.target.value;
        A.updateQuery({ status: f.status });
        paint();
      });
      rowsEl.addEventListener('click', async (e) => {
        const btn = e.target.closest('button[data-act]');
        if (!btn) return;
        const user = items.find((u) => u.username === btn.dataset.user);
        if (!user) return;
        const act = btn.dataset.act;
        if (act === 'edit') {
          openUserEditModal(user, roles, selfName, reload);
          return;
        }
        if (act === 'reset') {
          openUserResetModal(user, selfName, reload);
          return;
        }
        if (act === 'toggle') {
          const next = !user.active;
          const ok = await A.confirm({
            title: next ? `启用用户 ${user.username}` : `停用用户 ${user.username}`,
            message: next
              ? `启用后 ${user.username} 可再次登录并立即获得角色「${A.roleLabel(user.role)}」对应的权限。`
              : `停用后 ${user.username} 的全部会话立即失效且无法登录，其历史学习数据保留不变。`,
            okText: next ? '启用' : '停用',
            danger: !next,
          });
          if (!ok) return;
          try {
            await A.api(`/api/v1/users/${encodeURIComponent(user.username)}`, { method: 'PATCH', body: { active: next } });
            A.toast(next ? `已启用 ${user.username}` : `已停用 ${user.username}，其会话已失效`);
            reload();
          } catch (err) {
            A.toast(err && err.message ? err.message : '操作失败', 'error');
          }
        }
      });
    },
  };

  // ============================================================
  // 审计日志（管理员 / 具备 audit.read 权限）
  // ============================================================
  const AUDIT_RESULTS = {
    ok: { label: '成功', cls: 'is-ok' },
    denied: { label: '拒绝', cls: 'is-fail' },
    locked: { label: '已锁定', cls: 'is-warn' },
    reset_by_admin: { label: '管理员重置', cls: 'is-info' },
  };
  const AUDIT_GROUPS = [
    ['auth', '认证与会话'],
    ['user', '用户与权限'],
    ['assessment', '自动测评'],
    ['exam', '在线考试'],
    ['audit', '审计访问'],
  ];

  function auditResultBadge(result) {
    const meta = AUDIT_RESULTS[result] || { label: result || '—', cls: 'is-muted' };
    return `<span class="audit-result ${meta.cls}">${esc(meta.label)}</span>`;
  }

  views.audit = {
    async render(root, ctx) {
      const params = ctx.params || {};
      const f = {
        action: params.action || '',
        actor: params.actor || '',
        result: params.result || '',
        limit: params.limit || '200',
      };
      const qs = new URLSearchParams({ limit: f.limit });
      if (f.action) qs.set('action', f.action);
      if (f.actor) qs.set('actor', f.actor);
      if (f.result) qs.set('result', f.result);
      let data;
      try {
        data = await A.api('/api/v1/audit?' + qs.toString());
      } catch (err) {
        if (ctx.stale()) return;
        root.innerHTML = `<section class="card">${errorCard(err && err.message ? err.message : '审计日志加载失败')}</section>`;
        return;
      }
      if (ctx.stale()) return;
      const items = data.items || [];
      const actions = data.actions || {};
      const okCount = items.filter((it) => it.result === 'ok').length;
      const badCount = items.length - okCount;
      const actors = new Set(items.map((it) => it.actor).filter(Boolean)).size;
      const latest = items.length ? items[0].occurred_at : null;
      const hasFilter = !!(f.action || f.actor || f.result);

      const groups = AUDIT_GROUPS.filter(([g]) => Object.keys(actions).some((code) => code.startsWith(g + '.')));
      const actionOptions = `<option value="">全部动作</option>
        <optgroup label="按分组">${groups.map(([g, label]) => `<option value="${esc(g)}" ${f.action === g ? 'selected' : ''}>${esc(label)}（全部）</option>`).join('')}</optgroup>
        <optgroup label="具体动作">${Object.entries(actions).map(([code, label]) => `<option value="${esc(code)}" ${f.action === code ? 'selected' : ''}>${esc(label)}（${esc(code)}）</option>`).join('')}</optgroup>`;

      const chips = [];
      if (f.action) chips.push(filterChip('动作', actions[f.action] || f.action, 'action'));
      if (f.actor) chips.push(filterChip('操作者', f.actor, 'actor'));
      if (f.result) chips.push(filterChip('结果', (AUDIT_RESULTS[f.result] || { label: f.result }).label, 'result'));

      root.innerHTML = `
        <section class="stat-strip">
          ${miniStat('当前记录', A.fmtNum(items.length), 'blue', hasFilter ? '已按条件过滤' : `最近 ${esc(f.limit)} 条`)}
          ${miniStat('成功操作', A.fmtNum(okCount), 'green', 'result = ok')}
          ${miniStat('拒绝 / 锁定', A.fmtNum(badCount), badCount ? 'red' : 'teal', '登录失败与越权尝试')}
          ${miniStat('涉及操作者', A.fmtNum(actors), 'violet', latest ? `最近 ${A.fmtTime(latest)}` : '暂无记录')}
        </section>

        <section class="card">
          ${cardHead({
            title: '安全审计日志',
            desc: '只追加记录登录成功 / 失败 / 锁定、退出、改密、用户增改与重置、测评写入、考试提交与审计查询等关键操作',
            iconName: 'fileText',
            right: `<button class="btn btn-soft btn-sm" id="audit-refresh" type="button">${icon('refresh')}刷新</button>`,
          })}
          <form id="audit-filter" class="toolbar audit-toolbar" autocomplete="off">
            <select id="af-action" class="select-input" aria-label="按动作筛选">${actionOptions}</select>
            <select id="af-result" class="select-input" aria-label="按结果筛选">
              <option value="">全部结果</option>
              ${Object.entries(AUDIT_RESULTS).map(([val, meta]) => `<option value="${val}" ${f.result === val ? 'selected' : ''}>${esc(meta.label)}（${val}）</option>`).join('')}
            </select>
            <div class="search-box">
              ${icon('user')}
              <input id="af-actor" type="search" placeholder="操作者用户名，如 alice" value="${esc(f.actor)}">
            </div>
            <select id="af-limit" class="select-input" aria-label="拉取条数">
              ${['100', '200', '300', '500'].map((n) => `<option value="${n}" ${String(f.limit) === n ? 'selected' : ''}>最近 ${n} 条</option>`).join('')}
            </select>
            <button class="btn btn-primary btn-sm" id="af-submit" type="submit">${icon('search')}查询</button>
            ${hasFilter ? `<button class="btn btn-ghost btn-sm" id="af-reset" type="button">清空条件</button>` : ''}
          </form>
          ${chips.length ? `<div class="filter-chips">${chips.join('')}</div>` : ''}
          ${items.length ? `<div class="table-wrap">
            <table class="data-table audit-table">
              <thead><tr><th>#</th><th>时间</th><th>操作者</th><th>动作</th><th>目标</th><th>结果</th><th>IP</th><th>详情</th></tr></thead>
              <tbody id="audit-rows">
                ${items.map((it, idx) => `<tr>
                  <td class="mono muted">${esc(it.seq)}</td>
                  <td class="mono small nowrap" title="${esc(A.fmtFull(it.occurred_at))}">${esc(A.fmtFull(it.occurred_at))}</td>
                  <td><strong>${esc(it.actor || '匿名')}</strong>${it.role ? `<div class="cell-sub">${roleBadge(it.role)}</div>` : ''}</td>
                  <td><strong>${esc(it.action_label || it.action)}</strong><div class="cell-sub mono">${esc(it.action)}</div></td>
                  <td class="mono small">${esc(it.target || '—')}</td>
                  <td>${auditResultBadge(it.result)}</td>
                  <td class="mono small muted">${esc(it.ip || '—')}</td>
                  <td class="small">
                    <div class="audit-detail-cell">
                      <span class="mono ellipsis" title="${esc(it.detail ? A.compactJson(it.detail, 200) : '')}">${esc(it.detail ? A.compactJson(it.detail, 56) : '—')}</span>
                      ${it.detail ? `<button class="btn btn-ghost btn-sm" data-audit="${idx}" type="button">查看</button>` : ''}
                    </div>
                  </td>
                </tr>`).join('')}
              </tbody>
            </table>
          </div>` : emptyState('fileText', '没有符合条件的审计记录', hasFilter ? '尝试清空筛选条件或调整动作 / 结果 / 操作者。' : '当前审计日志为空，登录或管理操作后会自动记录。')}
          <p class="hint-small" style="margin-top:12px">${icon('shield')} 审计日志仅追加、不提供修改或删除接口；时间均为 UTC 存储并在前端按本地时区展示。管理员的操作同样被审计。</p>
        </section>`;

      const applyFilters = (next) => {
        A.updateQuery({ action: next.action || '', actor: next.actor || '', result: next.result || '', limit: next.limit && next.limit !== '200' ? next.limit : '' });
        A.reload({ preserveScroll: true });
      };
      root.querySelector('#audit-refresh').addEventListener('click', () => A.reload({ preserveScroll: true }));
      const form = root.querySelector('#audit-filter');
      form.addEventListener('submit', (e) => {
        e.preventDefault();
        applyFilters({
          action: root.querySelector('#af-action').value,
          result: root.querySelector('#af-result').value,
          actor: root.querySelector('#af-actor').value.trim().toLowerCase(),
          limit: root.querySelector('#af-limit').value,
        });
      });
      ['#af-action', '#af-result', '#af-limit'].forEach((sel) => {
        root.querySelector(sel).addEventListener('change', () => {
          if (typeof form.requestSubmit === 'function') form.requestSubmit();
          else form.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
        });
      });
      const resetBtn = root.querySelector('#af-reset');
      if (resetBtn) resetBtn.addEventListener('click', () => applyFilters({ action: '', actor: '', result: '', limit: '' }));
      root.querySelectorAll('.chip-x').forEach((btn) => {
        btn.addEventListener('click', () => {
          const cur = { action: f.action, result: f.result, actor: f.actor, limit: f.limit };
          cur[btn.dataset.clear] = '';
          applyFilters(cur);
        });
      });
      const rows = root.querySelector('#audit-rows');
      if (rows) {
        rows.addEventListener('click', (e) => {
          const btn = e.target.closest('[data-audit]');
          if (!btn) return;
          const it = items[Number(btn.dataset.audit)];
          if (!it) return;
          A.drawer.open({
            eyebrow: `审计记录 #${it.seq}`,
            title: `${it.action_label || it.action} · ${it.actor || '匿名'}`,
            metaHtml: `<div class="audit-drawer-meta">
              <div><span class="meta-label">发生时间</span><strong>${esc(A.fmtFull(it.occurred_at))}</strong></div>
              <div><span class="meta-label">操作者</span><strong>${esc(it.actor || '匿名')}</strong> ${it.role ? roleBadge(it.role) : ''}</div>
              <div><span class="meta-label">动作</span><strong>${esc(it.action_label || it.action)}</strong> <code>${esc(it.action)}</code></div>
              <div><span class="meta-label">结果</span>${auditResultBadge(it.result)}</div>
              <div><span class="meta-label">目标</span><strong class="mono">${esc(it.target || '—')}</strong></div>
              <div><span class="meta-label">来源 IP</span><strong class="mono">${esc(it.ip || '—')}</strong></div>
            </div>`,
            bodyHtml: it.detail ? `<h4 class="sub-title">操作详情</h4><pre class="json-view">${A.highlightJson({ detail: it.detail })}</pre>` : '',
            raw: it,
          });
        });
      }
    },
  };

  A.views = views;
})();
