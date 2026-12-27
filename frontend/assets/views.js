/* AI_EDU 门户页面视图（按学生 / 教师 / 管理员角色提供客户化页面） */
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

  // ---------- 查看详情链接与实体片段 ----------
  const repoHash = (repo, suffix = '') => A.repoHash(repo, suffix);
  const accountHash = (account) => A.accountHash(account);

  function entityRepo(repo, { external = true } = {}) {
    if (!repo) return '—';
    const link = `<a class="entity-link mono" href="${esc(repoHash(repo))}" title="查看仓库 ${esc(repo)}">${esc(repo)}</a>`;
    const ext = external ? ` <a class="inline-ext" href="${esc(A.giteaUrl(repo))}" target="_blank" rel="noopener" title="在代码托管平台打开" aria-label="在代码托管平台打开">${icon('external')}</a>` : '';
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
      { verdict: 'PASS', label: '通过', value: map.PASS || 0, color: '--green' },
      { verdict: 'FAIL', label: '未通过', value: map.FAIL || 0, color: '--red' },
      { verdict: 'UNDETERMINED', label: '待确认', value: map.UNDETERMINED || 0, color: '--amber' },
    ];
  }

  function runStatusTag(status) {
    const cls = status === 'passed' ? 'badge-pass' : status === 'failed' ? 'badge-fail' : 'badge-undetermined';
    const label = { passed: '通过', failed: '未通过', timeout: '超时', infra_error: '环境异常', error: '异常' }[status] || '未完成';
    return `<span class="badge ${cls}">${esc(label)}</span>`;
  }

  // ============================================================
  // 总览
  // ============================================================
  views.overview = {
    async render(root, ctx) {
      const me = A.state.user || {};
      const role = me.role || 'student';
      const isAdmin = role === 'admin';
      const personal = role === 'student';
      const actorName = me.display_name || me.username || '';
      const [ovRes, healthRes, readyRes, vlabRes, usersRes] = await Promise.allSettled([
        A.fetchOverview(true),
        A.api('/healthz'),
        A.api('/ai-edu/readyz'),
        A.api('/vlab/healthz'),
        isAdmin ? A.api('/api/v1/users') : Promise.resolve(null),
      ]);
      if (ovRes.status !== 'fulfilled') throw ovRes.reason;
      if (ctx.stale()) return;
      const ov = ovRes.value;
      const c = ov.counts || {};
      const accounts = ov.accounts || [];
      const amap = A.accountMap(accounts);
      const healthOk = healthRes.status === 'fulfilled' && healthRes.value && healthRes.value.status === 'ok';
      const readyOk = readyRes.status === 'fulfilled' && readyRes.value && readyRes.value.status === 'ready';
      const readyDb = readyOk ? String(readyRes.value.db || '').replace('postgres', 'PostgreSQL').replace('sqlite', 'SQLite') : '';
      const vlabVal = vlabRes.status === 'fulfilled' ? vlabRes.value : null;
      const vlabText = typeof vlabVal === 'string' ? vlabVal : JSON.stringify(vlabVal || '');
      const vlabOk = vlabRes.status === 'fulfilled' && /ok|running|healthy/i.test(vlabText);
      const statusRow = `
        ${A.statusChip('学习平台', healthOk, healthOk ? '运行正常' : '暂时不可用')}
        ${A.statusChip('数据库', readyOk, readyOk ? '连接正常' : '暂时不可用')}
        ${A.statusChip('实验服务', vlabOk, vlabOk ? '运行正常' : '暂时不可用')}`;
      const kpiHtml = (k) => `
        <a class="kpi kpi-link tone-${k.tone}" href="${k.href}" title="${esc(k.drill || k.label)}">
          <span class="kpi-top"><span class="kpi-icon">${icon(k.ico)}</span><span class="kpi-label">${esc(k.label)}</span><span class="kpi-arrow">${icon('arrowRight')}</span></span>
          <span class="kpi-value">${A.fmtNum(k.value)}</span>
          <span class="kpi-hint">${esc(k.hint)}</span>
        </a>`;

      const activity = ov.daily_activity || [];
      const sum = (key) => activity.reduce((s, d) => s + (d[key] || 0), 0);
      const commitSum = sum('code_commit');
      const buildSum = sum('build_test');
      const verdictItems = verdictDonutItems(ov.verdicts).map((it) => ({
        ...it,
        href: `#/assessments?verdict=${encodeURIComponent(it.verdict)}`,
      }));

      if (isAdmin) {
        const userList = usersRes.status === 'fulfilled' && usersRes.value && usersRes.value.items ? usersRes.value.items : [];
        const enabled = userList.filter((u) => u.active).length;
        const roleCount = (r) => userList.filter((u) => u.role === r).length;
        const kpis = [
          { label: '用户总数', value: userList.length, hint: `教师 ${roleCount('teacher')} · 学生 ${roleCount('student')} · 管理员 ${roleCount('admin')}`, ico: 'users', tone: 'violet', href: '#/users' },
          { label: '已启用账号', value: enabled, hint: '可正常登录', ico: 'userCheck', tone: 'green', href: '#/users' },
          { label: '实名学生', value: c.identities, hint: '已实名绑定账号', ico: 'user', tone: 'blue', href: '#/accounts' },
          { label: '学习记录', value: c.signals, hint: '代码提交与自动检查', ico: 'activity', tone: 'teal', href: '#/signals' },
          { label: '活跃仓库', value: (ov.repos || []).length, hint: '有学习活动的仓库', ico: 'repo', tone: 'blue', href: '#/repos' },
          { label: '测评次数', value: c.assessments, hint: '通过 / 未通过 / 待确认', ico: 'shield', tone: 'amber', href: '#/assessments' },
        ];
        const entryGroups = [
          {
            title: '学习页面',
            desc: '查看学生学习情况、代码作业与测评考试',
            items: [
              { title: '学习记录', desc: '代码提交与自动检查记录', href: '#/signals', ico: 'activity', tone: 'teal' },
              { title: '学生账号', desc: '学生名单与学习情况汇总', href: '#/accounts', ico: 'users', tone: 'violet' },
              { title: '代码与作业', desc: '仓库活动、检查结果与提交明细', href: '#/repos', ico: 'repo', tone: 'blue' },
              { title: '测评结果', desc: '筛选查看并发布测评结果', href: '#/assessments', ico: 'shield', tone: 'amber' },
              { title: '在线考试', desc: '查看试卷题目与提交情况', href: '#/exam', ico: 'exam', tone: 'green' },
            ],
          },
          {
            title: '管理页面',
            desc: '账号权限、操作审计与系统运行状态',
            items: [
              { title: '系统状态', desc: '服务运行状态、告警与运维入口', href: '#/ops', ico: 'server', tone: 'green' },
              { title: '用户管理', desc: '新建账号、分配角色与重置密码', href: '#/users', ico: 'settings', tone: 'violet' },
              { title: '操作日志', desc: '登录、改密与账号管理记录', href: '#/audit', ico: 'fileText', tone: 'blue' },
            ],
          },
        ];
        root.innerHTML = `
          <section class="hero-card hero-compact">
            <div class="hero-main">
              <span class="hero-eyebrow"><span class="pulse-dot"></span>管理员工作台 · ${esc(actorName)}</span>
              <h2>平台运行与学习情况一览</h2>
              <p>可查看平台全部页面：账号与权限、学习记录、代码作业、测评与考试，以及系统运行状态。</p>
              <div class="status-row">${statusRow}</div>
            </div>
            <div class="hero-side">
              <div class="hero-actions">
                <a class="btn btn-white btn-primary-hero" href="#/users">用户管理 ${icon('arrowRight')}</a>
                <a class="btn btn-glass" href="#/audit">${icon('fileText')} 操作日志</a>
                <a class="btn btn-glass" href="#/ops">${icon('server')} 系统状态</a>
              </div>
              <span class="hero-note">页面快照 · 最近更新 ${esc(A.fmtTime(new Date().toISOString()))}</span>
            </div>
          </section>
          <section class="kpi-grid cols-6">${kpis.map(kpiHtml).join('')}</section>
          <section class="grid-charts">
            <div class="card">
              ${cardHead({
                title: '近 14 天学习活动',
                desc: `代码提交 ${commitSum} 次 · 自动检查 ${buildSum} 次（点击柱形查看当天记录）`,
                iconName: 'activity',
                right: '<div class="legend-inline"><span><i class="legend-swatch swatch-1"></i>代码提交</span><span><i class="legend-swatch swatch-2"></i>自动检查</span></div><a class="btn btn-soft btn-sm" href="#/signals">全部记录</a>',
              })}
              <div class="chart-box">${charts.activity(activity, { drillHref: (date) => `#/signals?date=${encodeURIComponent(date)}` })}</div>
            </div>
            <div class="card">
              ${cardHead({
                title: '测评结果分布',
                desc: '通过、未通过与待确认三种结果；点击图例查看对应记录',
                iconName: 'shield',
                right: '<a class="btn btn-soft btn-sm" href="#/assessments">测评结果</a>',
              })}
              ${charts.donut(verdictItems, { centerLabel: '次测评', ariaLabel: '测评结果分布' })}
            </div>
          </section>
          <section class="card entry-card">
            ${cardHead({ title: '全部功能', desc: '管理员可查看平台全部页面，点击进入对应功能', iconName: 'overview' })}
            ${entryGroups.map((g) => `
              <div class="entry-group">
                <div class="entry-group-head"><h4>${esc(g.title)}</h4><span>${esc(g.desc)}</span></div>
                <div class="entry-grid cols-${g.items.length}">
                  ${g.items.map((e) => `<a class="entry-tile tone-${e.tone}" href="${e.href}">
                    <span class="entry-ico">${icon(e.ico)}</span>
                    <span class="entry-text"><strong>${esc(e.title)}</strong><small>${esc(e.desc)}</small></span>
                    <span class="entry-go">${icon('arrowRight')}</span>
                  </a>`).join('')}
                </div>
              </div>`).join('')}
          </section>`;
        return;
      }

      const canAllAccounts = A.can('accounts.read.all');

      const kpis = personal
        ? [
            { label: '学习记录', value: c.signals, hint: '提交与检查记录', ico: 'activity', tone: 'teal', href: '#/signals' },
            { label: '近 14 天代码提交', value: commitSum, hint: '每次提交自动记录', ico: 'git', tone: 'blue', href: '#/signals' },
            { label: '测评次数', value: c.assessments, hint: '通过 / 未通过 / 待确认', ico: 'shield', tone: 'amber', href: '#/assessments' },
            { label: '考试提交', value: c.exam_submissions, hint: `题库共 ${c.exam_questions ?? 0} 题`, ico: 'exam', tone: 'green', href: '#/exam' },
            { label: '本人账号', value: c.identities, hint: me.student_no ? `学号 ${me.student_no}` : '已绑定', ico: 'users', tone: 'violet', href: me.account ? `#/account/${encodeURIComponent(me.account)}` : '#/overview' },
          ]
        : [
            { label: '学生账号', value: c.identities, hint: '已实名学生', ico: 'users', tone: 'violet', href: '#/accounts' },
            { label: '学习记录', value: c.signals, hint: '全班学习动态', ico: 'activity', tone: 'teal', href: '#/signals' },
            { label: '近 14 天代码提交', value: commitSum, hint: '全班代码提交', ico: 'git', tone: 'blue', href: '#/repos' },
            { label: '近 14 天自动检查', value: buildSum, hint: '自动检查结果', ico: 'play', tone: 'amber', href: '#/repos' },
            { label: '测评次数', value: c.assessments, hint: '通过 / 未通过 / 待确认', ico: 'shield', tone: 'green', href: '#/assessments' },
          ];

      const recentSignals = ov.recent_signals || [];
      const feed = recentSignals.length
        ? `<div class="feed">${recentSignals.map((s, i) => `
            <button type="button" class="feed-item feed-btn" data-sig-open="${i}" title="查看记录详情">
              <span class="feed-mark ${s.signal_type === 'code_commit' ? 'is-blue' : 'is-teal'}"></span>
              <span class="feed-main">
                <span class="feed-title">${A.typeBadge(s.signal_type)} <strong>${esc(A.accountName(s.account, amap))}</strong> <span class="muted">·</span> <span class="mono">${esc(s.repo)}</span></span>
                <span class="feed-meta">${esc(A.signalSummary(s))}</span>
              </span>
              <span class="feed-time" title="${esc(A.fmtFull(s.occurred_at))}">${esc(A.relative(s.occurred_at))}</span>
            </button>`).join('')}</div>`
        : emptyState('activity', '暂无学习记录', '在代码托管平台提交代码后，学习记录会显示在这里。', '<a class="btn btn-soft btn-sm" href="/" target="_blank" rel="noopener">打开代码托管</a>');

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
        : emptyState('shield', '暂无测评记录', personal ? '老师发布测评结果后会显示在这里。' : '学生提交作业后，测评结果会显示在这里。', personal ? '<a class="btn btn-soft btn-sm" href="#/assessments">查看测评结果</a>' : '<a class="btn btn-soft btn-sm" href="#/assessments">查看测评结果</a>');

      const repoRows = (ov.repos || []).slice(0, 6).map((r) => {
        const total = r.commits + r.builds || 1;
        const commitPct = Math.round((r.commits / total) * 100);
        return `<tr>
          <td>${entityRepo(r.repo)}</td>
          <td><span class="num-pill blue">${r.commits}</span></td>
          <td><span class="num-pill teal">${r.builds}</span></td>
          <td><span class="num-pill muted">${r.signals}</span></td>
          <td class="repo-bar-cell">${charts.miniBar([{ label: '提交', value: r.commits, color: '--brand' }, { label: '自动检查', value: r.builds, color: '--teal' }])}<div class="cell-sub">提交 ${commitPct}% · 自动检查 ${100 - commitPct}%</div></td>
          <td class="nowrap muted" title="${esc(A.fmtFull(r.last_at))}">${esc(A.relative(r.last_at))}</td>
          <td class="nowrap"><a class="link-arrow" href="${esc(repoHash(r.repo))}">查看详情 ${icon('chevronRight')}</a></td>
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
                <span><b>${A.fmtNum(a.signals)}</b>记录</span>
                <span><b>${A.fmtNum(a.assessments || 0)}</b>测评</span>
              </span>
              <span class="person-go">${icon('chevronRight')}</span>
            </a>`).join('')}</div>`
        : emptyState('users', '暂无活跃账号', '学生提交代码并完成实名绑定后，会出现在这里。');
      const accountsCard = canAllAccounts ? `
          <div class="card">
            ${cardHead({
              title: '活跃学生',
              desc: '按最近活动排序，点击查看学生详情',
              iconName: 'users',
              right: '<a class="btn btn-soft btn-sm" href="#/accounts">全部学生</a>',
            })}
            ${accountList}
          </div>` : '';

      root.innerHTML = `
        <section class="hero-card hero-compact">
          <div class="hero-main">
            <span class="hero-eyebrow"><span class="pulse-dot"></span>${personal ? `学生 · ${esc(actorName)}` : `教师 · ${esc(actorName)}`}</span>
            <h2>${personal ? `你好，${esc(actorName)}，这是你的学习概览` : '班级学习情况一览'}</h2>
            <p>${personal ? `这里汇总了你的代码提交、自动检查与测评结果${me.student_no ? `（学号 ${esc(me.student_no)}）` : ''}。` : '查看全班学生的学习记录、代码作业与测评结果。'}</p>
            <div class="status-row">${statusRow}</div>
          </div>
          <div class="hero-side">
            <div class="hero-actions">
              <a class="btn btn-white btn-primary-hero" href="#/signals">查看学习记录 ${icon('arrowRight')}</a>
              <a class="btn btn-glass" href="/" target="_blank" rel="noopener">${icon('git')} 打开代码托管</a>
            </div>
            <span class="hero-note">页面快照 · 最近更新 ${esc(A.fmtTime(new Date().toISOString()))}</span>
          </div>
        </section>

        <section class="kpi-grid">
          ${kpis.map(kpiHtml).join('')}
        </section>

        <section class="grid-charts">
          <div class="card">
            ${cardHead({
              title: '近 14 天学习活动',
              desc: `代码提交 ${commitSum} 次 · 自动检查 ${buildSum} 次（点击柱形查看当天记录）`,
              iconName: 'activity',
              right: '<div class="legend-inline"><span><i class="legend-swatch swatch-1"></i>代码提交</span><span><i class="legend-swatch swatch-2"></i>自动检查</span></div><a class="btn btn-soft btn-sm" href="#/signals">全部记录</a>',
            })}
            <div class="chart-box">${charts.activity(activity, { drillHref: (date) => `#/signals?date=${encodeURIComponent(date)}` })}</div>
          </div>
          <div class="card">
            ${cardHead({
              title: '测评结果分布',
              desc: '通过、未通过与待确认三种结果；点击图例查看对应记录',
              iconName: 'shield',
              right: '<a class="btn btn-soft btn-sm" href="#/assessments">测评结果</a>',
            })}
            ${charts.donut(verdictItems, { centerLabel: '次测评', ariaLabel: '测评结果分布' })}
          </div>
        </section>

        <section class="grid-2">
          <div class="card">
            ${cardHead({ title: '最新学习记录', desc: '最近的学习活动，点击查看详情', iconName: 'zap' })}
            ${feed}
          </div>
          <div class="card">
            ${cardHead({ title: '最近测评', desc: '查看测评结果与复核状态', iconName: 'check', right: '<a class="btn btn-soft btn-sm" href="#/assessments">全部测评</a>' })}
            ${recentAssessHtml}
          </div>
        </section>

        <section class="${accountsCard ? 'grid-repos' : ''}">
          <div class="card">
            ${cardHead({
              title: personal ? '我参与的仓库' : '活跃仓库',
              desc: personal ? `共 ${(ov.repos || []).length} 个本人参与过的仓库，点击查看详情` : `共 ${(ov.repos || []).length} 个有学习活动的仓库，点击查看详情`,
              iconName: 'repo',
              right: '<a class="btn btn-soft btn-sm" href="#/repos">查看全部</a>',
            })}
            ${(ov.repos || []).length ? `
              <div class="table-wrap">
                <table>
                  <thead><tr><th>仓库</th><th>提交</th><th>自动检查</th><th>记录</th><th>提交 / 检查占比</th><th>最近活动</th><th></th></tr></thead>
                  <tbody>${repoRows}</tbody>
                </table>
              </div>` : emptyState('repo', '暂无仓库活动', '在代码托管平台创建仓库并提交代码后，活动会汇总到这里。')}
          </div>
          ${accountsCard}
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
          if (item) openAssessmentDrawer(item, A.can('assessments.write'), () => A.reload({ preserveScroll: true }));
        });
      });
    },
  };

  // ============================================================
  // 学生账号（列表）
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
          tbody.innerHTML = `<tr><td colspan="9">${emptyState('users', items.length ? '没有符合条件的账号' : '暂无学生账号', items.length ? '尝试更换学号、姓名或账号关键词。' : '学生完成实名绑定后，账号会出现在这里。', '<a class="btn btn-soft btn-sm" href="#/overview">返回总览</a>')}</td></tr>`;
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
            <td class="nowrap"><a class="link-arrow" href="${esc(accountHash(a.account))}">查看详情 ${icon('chevronRight')}</a></td>
          </tr>`).join('');
      };

      root.innerHTML = `
        <section class="stat-strip">
          ${miniStat('学生总数', A.fmtNum(items.length), 'violet', '已实名绑定')}
          ${miniStat('活跃学生', A.fmtNum(activeCount), 'blue', '有学习记录或测评')}
          ${miniStat('参与仓库', A.fmtNum((ov.repos || []).length), 'teal', '有过学习活动')}
          ${miniStat('自动测评', A.fmtNum(ov.counts.assessments), 'amber', '通过 / 未通过 / 待确认')}
        </section>

        <div class="card">
          ${cardHead({
            title: '学生列表',
            desc: '学生实名信息与学习情况汇总，点击查看详情',
            iconName: 'users',
            right: '<span class="muted small" id="acc-shown"></span>',
          })}
          <div class="toolbar">
            <div class="search-box">
              ${icon('search')}
              <input id="acc-search" type="search" placeholder="搜索账号 / 姓名 / 学号 / 邮箱">
            </div>
            <span class="hint-inline">${icon('info')} 点击学生可查看近 14 天趋势、参与仓库、最近记录与测评</span>
          </div>
          <div class="table-wrap" style="margin-top:14px">
            <table>
              <thead><tr><th>账号</th><th>学号</th><th>邮箱</th><th>仓库</th><th>提交</th><th>自动检查</th><th>测评</th><th>最近活动</th><th></th></tr></thead>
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
  // 账号详情（查看详情页）
  // ============================================================
  views.account = {
    async render(root, ctx) {
      const account = ctx.rest[0] || '';
      const crumb = [{ label: '学生账号', href: '#/accounts' }, { label: account || '账号详情' }];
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
          root.innerHTML = `<div class="card">${emptyState('users', '未找到该账号', `账号「${account}」尚未实名绑定，也没有学习记录或测评记录。`, '<a class="btn btn-soft btn-sm" href="#/accounts">返回账号列表</a>')}</div>`;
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
        crumb: [{ label: '学生账号', href: '#/accounts' }, { label: name }],
      });

      const verdictItems = verdictDonutItems(data.verdicts).map((it) => ({
        ...it,
        href: `#/assessments?account=${encodeURIComponent(account)}&verdict=${encodeURIComponent(it.verdict)}`,
      }));
      const verdictTotal = (data.verdicts || []).reduce((s, v) => s + v.count, 0);

      const repoRows = (data.repos || []).length
        ? data.repos.map((r) => `
            <tr>
              <td>${entityRepo(r.repo)}<div class="cell-sub">最近 ${esc(A.relative(r.last_at))}</div></td>
              <td><span class="num-pill blue">${r.commits}</span></td>
              <td><span class="num-pill teal">${r.builds}</span></td>
              <td><span class="num-pill muted">${r.signals}</span></td>
              <td class="nowrap"><a class="link-arrow" href="${esc(repoHash(r.repo))}">查看详情 ${icon('chevronRight')}</a></td>
            </tr>`).join('')
        : `<tr><td colspan="5">${emptyState('repo', '暂无参与仓库', '该账号还没有产生学习记录的仓库。')}</td></tr>`;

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
        : `<tr><td colspan="5">${emptyState('activity', '暂无学习记录', '推送代码或触发自动检查后，记录会出现在这里。')}</td></tr>`;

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
                <span class="tag tag-muted">学生账号</span>
                ${id.student_no ? `<span class="tag tag-green">学号 ${esc(id.student_no)}</span>` : '<span class="tag tag-amber">未绑定学号</span>'}
                ${data.last_at ? `<span class="tag tag-muted">最近活动 ${esc(A.relative(data.last_at))}</span>` : ''}
              </div>
              <h2>${esc(name)} <span class="detail-handle mono">@${esc(account)}</span></h2>
              <p class="detail-sub">${id.email ? `实名邮箱 ${esc(id.email)}` : '未查询到实名邮箱'} · 学习记录 ${A.fmtNum(counts.events || 0)} 条 · 仓库 ${A.fmtNum(counts.repos || 0)} 个</p>
            </div>
          </div>
          <div class="detail-actions">
            <a class="btn btn-primary btn-sm" href="#/signals?account=${encodeURIComponent(account)}">${icon('activity')}查看全部记录</a>
            <a class="btn btn-soft btn-sm" href="#/assessments?account=${encodeURIComponent(account)}">${icon('shield')}查看测评</a>
            <a class="btn btn-ghost btn-sm" href="#/accounts">${icon('arrowLeft')}返回列表</a>
          </div>
        </section>

        <section class="stat-strip cols-5">
          ${miniStat('代码提交', A.fmtNum(counts.commits || 0), 'blue', '每次提交')}
          ${miniStat('自动检查', A.fmtNum(counts.builds || 0), 'teal', '每次自动检查')}
          ${miniStat('自动测评', A.fmtNum(counts.assessments || 0), 'amber', '通过 / 未通过 / 待确认')}
          ${miniStat('参与仓库', A.fmtNum(counts.repos || 0), 'violet', '有过学习活动')}
          ${miniStat('平台动态', A.fmtNum(counts.events || 0), 'green', '全部操作记录')}
        </section>

        <section class="grid-charts">
          <div class="card">
            ${cardHead({
              title: '近 14 天学习活动',
              desc: `账号 ${name} 每日代码提交与自动检查情况（点击柱形查看当天记录）`,
              iconName: 'activity',
              right: '<div class="legend-inline"><span><i class="legend-swatch swatch-1"></i>代码提交</span><span><i class="legend-swatch swatch-2"></i>自动检查</span></div>',
            })}
            <div class="chart-box">${charts.activity(data.daily_activity || [], { drillHref: (date) => `#/signals?account=${encodeURIComponent(account)}&date=${encodeURIComponent(date)}` })}</div>
          </div>
          <div class="card">
            ${cardHead({
              title: '测评结果分布',
              desc: verdictTotal ? '点击图例查看该账号对应结论的测评记录' : '该账号尚无自动测评结论',
              iconName: 'shield',
              right: verdictTotal ? `<a class="btn btn-soft btn-sm" href="#/assessments?account=${encodeURIComponent(account)}">测评页</a>` : '',
            })}
            ${verdictTotal ? charts.donut(verdictItems, { centerLabel: '次测评', ariaLabel: '账号测评结论分布' }) : emptyState('shield', '暂无测评记录', '执行一次测评演示或提交测评后可见结论分布。', `<a class="btn btn-soft btn-sm" href="#/assessments">去测评页</a>`)}
          </div>
        </section>

        <section class="grid-2">
          <div class="card">
            ${cardHead({ title: '参与仓库', desc: `共 ${(data.repos || []).length} 个仓库，点击进入查看仓库`, iconName: 'repo', right: `<a class="btn btn-soft btn-sm" href="#/signals?account=${encodeURIComponent(account)}">全部记录</a>` })}
            <div class="table-wrap">
              <table>
                <thead><tr><th>仓库</th><th>提交</th><th>自动检查</th><th>记录</th><th></th></tr></thead>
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
          ${cardHead({ title: '最近学习记录', desc: '最近 15 条学习记录，点击查看详情', iconName: 'stream' })}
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
          if (item) openAssessmentDrawer(item, A.can('assessments.write'), () => A.reload({ preserveScroll: true }));
        });
      });
    },
  };

  // ============================================================
  // 学习记录
  // ============================================================
  function openSignalDrawer(sig, amap) {
    const meta = metaGrid([
      { label: '类型', html: A.typeBadge(sig.signal_type) },
      { label: '账号', html: entityAccount(sig.account, amap, { sub: true }) },
      { label: '仓库', html: entityRepo(sig.repo) },
      { label: '发生时间', html: esc(A.fmtFull(sig.occurred_at)) },
    ]);
    const actions = `<div class="drawer-actions">
      <a class="btn btn-soft btn-sm" href="${esc(accountHash(sig.account))}">${icon('user')}查看账号</a>
      <a class="btn btn-soft btn-sm" href="${esc(repoHash(sig.repo))}">${icon('repo')}查看仓库</a>
    </div>`;
    const summary = `<h4 class="drawer-h4">记录摘要</h4><p class="drawer-text">${esc(A.signalSummary(sig))}</p>`;
    A.drawer.open({ eyebrow: '学习记录', title: sig.signal_id, metaHtml: meta, bodyHtml: actions + summary });
  }

  function downloadCsv(filename, header, rows) {
    const content = '\uFEFF' + [header, ...rows].map((r) => r.map(A.csvCell).join(',')).join('\r\n');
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
          ${miniStat('筛选结果', A.fmtNum(filtered.length), 'blue', `共 ${items.length} 条`)}
          ${miniStat('代码提交', A.fmtNum(commits), 'teal', '推送代码')}
          ${miniStat('自动检查', A.fmtNum(builds), 'violet', '每次自动检查')}
          ${miniStat('涉及仓库', A.fmtNum(repoCount), 'green', '按仓库去重')}`;
      };

      const renderRows = () => {
        const tbody = root.querySelector('#sig-tbody');
        const shown = root.querySelector('#sig-shown');
        paintStats();
        if (shown) shown.textContent = `显示 ${filtered.length} / ${items.length} 条`;
        if (!filtered.length) {
          tbody.innerHTML = `<tr><td colspan="6">${emptyState('search', '没有符合条件的记录', '尝试更换账号、类型、仓库、日期，或清空关键词。', '<a class="btn btn-soft btn-sm" href="#/signals">清空全部条件</a>')}</td></tr>`;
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

      const segments = [['', '全部'], ['code_commit', '代码提交'], ['build_test', '自动检查']];
      const hasFilter = !!(f.account || f.type || f.repo || f.date || f.event);
      const chips = [];
      if (f.account) chips.push(filterChip('账号', A.accountName(f.account, amap), 'account'));
      if (f.repo) chips.push(filterChip('仓库', f.repo, 'repo'));
      if (f.date) chips.push(filterChip('日期', f.date, 'date'));
      if (f.event) chips.push(filterChip('来源记录', f.event, 'event'));

      root.innerHTML = `
        ${f.event ? `<div class="drill-banner tone-blue">
          ${icon('stream')}
          <span>当前仅显示同一来源的记录，共 ${items.length} 条。</span>
          <button class="btn btn-ghost btn-sm" data-clear="event" type="button">清除此条件</button>
        </div>` : ''}

        <section class="stat-strip" id="sig-stats"></section>

        <div class="card">
          ${cardHead({
            title: '学习记录',
            desc: '按账号、仓库、日期或类型筛选最近 300 条记录',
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
              <input id="sig-search" type="search" placeholder="搜索提交信息 / 提交编号 / 账号 / 仓库" value="${esc(query)}">
            </div>
            <label class="field-inline"><span>账号</span>
              <select id="sig-account">
                <option value="">全部账号</option>
                ${accounts.map((a) => `<option value="${esc(a.account)}" ${f.account === a.account ? 'selected' : ''}>${esc(A.accountName(a.account, amap))}</option>`).join('')}
              </select>
            </label>
            <div class="segmented" id="sig-type" role="group" aria-label="记录类型">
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
`;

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
        if (!filtered.length) { A.toast('当前没有可导出的记录', 'info'); return; }
        const rows = filtered.map((s) => [s.occurred_at, s.signal_type, s.account, s.repo, s.signal_id, s.source_event_id, A.signalSummary(s)]);
        downloadCsv(`ai-edu-learning-records-${A.fmtDay(new Date().toISOString()).replace(/-/g, '')}.csv`, ['时间', '类型', '账号', '仓库', '记录编号', '来源编号', '摘要'], rows);
        A.toast(`已导出 ${filtered.length} 条记录`);
      });
    },
  };

  // ============================================================
  // 代码与作业
  // ============================================================
  function assignmentLocalInput(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '';
    const pad = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  function assignmentStatusBadge(item) {
    if (item.submission_status === 'graded') return A.verdictBadge(item.verdict);
    const map = {
      submitted: ['已提交，待测评', 'badge-blue'],
      overdue: ['已逾期未提交', 'badge-fail'],
      not_submitted: ['待提交', 'badge-muted'],
    };
    const [label, cls] = map[item.submission_status] || ['—', 'badge-muted'];
    return `<span class="badge ${cls}">${esc(label)}</span>`;
  }

  function openAssignmentModal(existing, audience, onDone) {
    const item = existing || {
      title: '',
      description: '',
      repo_name: 'project-a',
      language: 'python',
      due_at: new Date(Date.now() + 7 * 86400_000).toISOString(),
      published: true,
      audience_type: 'all',
      class_name: '',
      target_accounts: [],
    };
    const audienceData = audience || { classes: [], students: [] };
    const classes = audienceData.classes || [];
    const students = audienceData.students || [];
    const initialType = item.audience_type || 'all';
    const initialClass = item.class_name || (classes[0] ? classes[0].class_name : '');
    const selectedAccounts = new Set(initialType === 'accounts' ? (item.target_accounts || []) : []);
    const classOptions = classes.length
      ? classes.map((entry) => `<option value="${esc(entry.class_name)}" ${entry.class_name === initialClass ? 'selected' : ''}>${esc(entry.class_name)}（${entry.count} 人）</option>`).join('')
      : '<option value="">暂无可选班级</option>';
    const studentOptions = students.length
      ? students.map((student) => `<label class="audience-student" data-search="${esc([student.account, student.display_name, student.student_no, student.class_name].filter(Boolean).join(' ').toLowerCase())}">
          <input type="checkbox" data-student-account value="${esc(student.account)}" ${selectedAccounts.has(student.account) ? 'checked' : ''}>
          <span><strong>${esc(student.display_name || student.account)}</strong><small>${esc(student.account)}${student.student_no ? ` · ${esc(student.student_no)}` : ''} · ${esc(student.class_name || '未分班')}</small></span>
        </label>`).join('')
      : '<div class="audience-empty">暂无在读学生，请先开通学生账号并设置班级。</div>';
    A.modal.open(`
      <form id="assignment-form" class="modal-form" autocomplete="off" novalidate>
        <div class="modal-form-head">
          <span class="card-icon">${icon('repo')}</span>
          <div><h3>${existing ? '编辑作业' : '派发新作业'}</h3><p class="muted small">先选择班级或指定多名学生；只有派发对象会收到作业，提交率也按实际派发人数计算。</p></div>
        </div>
        <div class="form-grid-2">
          <div class="form-field"><label for="as-title">作业标题 *</label><input id="as-title" type="text" value="${esc(item.title)}" placeholder="例如：Python 函数与单元测试作业"></div>
          <div class="form-field"><label for="as-repo">学生仓库名 *</label><input id="as-repo" type="text" value="${esc(item.repo_name)}" placeholder="例如 project-a"></div>
        </div>
        <div class="form-grid-2">
          <div class="form-field"><label for="as-language">编程语言 *</label><select id="as-language"><option value="python" ${item.language === 'python' ? 'selected' : ''}>Python</option><option value="cpp" ${item.language === 'cpp' ? 'selected' : ''}>C++</option></select></div>
          <div class="form-field"><label for="as-due">截止时间 *</label><input id="as-due" type="datetime-local" value="${esc(assignmentLocalInput(item.due_at))}"></div>
        </div>
        <div class="form-field"><label for="as-desc">作业要求</label><textarea id="as-desc" class="answer-input" rows="4" placeholder="说明作业目标、功能和提交要求">${esc(item.description || '')}</textarea></div>
        <div class="form-field">
          <label for="as-audience">派发给谁 *</label>
          <select id="as-audience">
            <option value="all" ${initialType === 'all' ? 'selected' : ''}>全体在读学生</option>
            <option value="class" ${initialType === 'class' ? 'selected' : ''}>按班级派发</option>
            <option value="accounts" ${initialType === 'accounts' ? 'selected' : ''}>指定学生（可多选）</option>
          </select>
        </div>
        <div class="form-field" id="as-class-wrap" ${initialType === 'class' ? '' : 'hidden'}>
          <label for="as-class">选择班级 *</label>
          <select id="as-class">${classOptions}</select>
          <span class="field-hint">${icon('info')}<span>全班在读学生都会收到；之后新增学生不会自动加入这次已派发的名单。</span></span>
        </div>
        <div class="form-field" id="as-accounts-wrap" ${initialType === 'accounts' ? '' : 'hidden'}>
          <label>选择学生 *</label>
          <div class="audience-picker">
            <div class="audience-tools">
              <input id="as-student-search" type="search" placeholder="搜索姓名、账号、学号或班级">
              <button class="btn btn-ghost btn-sm" id="as-select-visible" type="button">全选当前</button>
              <button class="btn btn-ghost btn-sm" id="as-clear-visible" type="button">取消当前</button>
              <span class="audience-count" id="as-selected-count">已选 ${selectedAccounts.size} 人</span>
            </div>
            <div class="audience-students" id="as-students">${studentOptions}</div>
          </div>
          <span class="field-hint">${icon('info')}<span>勾选多项即可一次派发给多人；名单与提交率统计保持一致。</span></span>
        </div>
        <div class="toolbar"><label class="field-inline"><input id="as-published" type="checkbox" ${item.published ? 'checked' : ''}>立即发布给学生</label></div>
        <div id="as-error" class="auth-error" role="alert" hidden></div>
        <div class="confirm-actions"><button class="btn btn-ghost" type="button" data-modal-close>取消</button><button class="btn btn-primary" id="as-submit" type="submit">${existing ? '保存作业' : '发布作业'}</button></div>
      </form>`, { className: 'modal-md' });
    const form = document.getElementById('assignment-form');
    const errBox = document.getElementById('as-error');
    const submit = document.getElementById('as-submit');
    const typeEl = document.getElementById('as-audience');
    const classWrap = document.getElementById('as-class-wrap');
    const accountsWrap = document.getElementById('as-accounts-wrap');
    const classEl = document.getElementById('as-class');
    const searchEl = document.getElementById('as-student-search');
    const studentBox = document.getElementById('as-students');
    const selectedCount = document.getElementById('as-selected-count');
    const syncAudience = () => {
      classWrap.hidden = typeEl.value !== 'class';
      accountsWrap.hidden = typeEl.value !== 'accounts';
      if (typeEl.value === 'class' && classEl && !classEl.value && classes[0]) classEl.value = classes[0].class_name;
    };
    const boxes = () => Array.from(studentBox ? studentBox.querySelectorAll('input[data-student-account]') : []);
    const syncSelected = () => {
      if (selectedCount) selectedCount.textContent = `已选 ${boxes().filter((box) => box.checked).length} 人`;
    };
    typeEl.addEventListener('change', syncAudience);
    if (searchEl) {
      searchEl.addEventListener('input', () => {
        const keyword = searchEl.value.trim().toLowerCase();
        Array.from(studentBox.querySelectorAll('.audience-student')).forEach((row) => {
          row.hidden = !!keyword && !row.dataset.search.includes(keyword);
        });
      });
    }
    if (studentBox) studentBox.addEventListener('change', syncSelected);
    const selectVisible = document.getElementById('as-select-visible');
    if (selectVisible) selectVisible.addEventListener('click', () => {
      boxes().forEach((box) => {
        const row = box.closest('.audience-student');
        if (row && !row.hidden) box.checked = true;
      });
      syncSelected();
    });
    const clearVisible = document.getElementById('as-clear-visible');
    if (clearVisible) clearVisible.addEventListener('click', () => {
      boxes().forEach((box) => {
        const row = box.closest('.audience-student');
        if (row && !row.hidden) box.checked = false;
      });
      syncSelected();
    });
    syncAudience();
    syncSelected();
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const value = (id) => (document.getElementById(id).value || '').trim();
      const dueLocal = value('as-due');
      if (!value('as-title') || !value('as-repo') || !dueLocal) {
        errBox.hidden = false;
        errBox.textContent = '请填写作业标题、仓库名和截止时间';
        return;
      }
      let dueAt;
      try { dueAt = new Date(dueLocal).toISOString(); }
      catch (err) { errBox.hidden = false; errBox.textContent = '截止时间无效'; return; }
      const audienceType = typeEl.value;
      const className = classEl ? classEl.value.trim() : '';
      const accounts = boxes().filter((box) => box.checked).map((box) => box.value);
      if (audienceType === 'class' && !className) {
        errBox.hidden = false;
        errBox.textContent = '请选择要派发的班级';
        return;
      }
      if (audienceType === 'accounts' && !accounts.length) {
        errBox.hidden = false;
        errBox.textContent = '请至少勾选一名学生';
        return;
      }
      const payload = {
        assignment_id: existing ? existing.assignment_id : undefined,
        title: value('as-title'),
        repo_name: value('as-repo').toLowerCase(),
        language: value('as-language'),
        due_at: dueAt,
        description: value('as-desc'),
        published: document.getElementById('as-published').checked,
        audience_type: audienceType,
        class_name: audienceType === 'class' ? className : null,
        accounts: audienceType === 'accounts' ? accounts : [],
      };
      errBox.hidden = true;
      submit.disabled = true;
      submit.textContent = '正在保存…';
      try {
        await A.api('/api/v1/assignments', { method: 'POST', body: payload });
        A.modal.close();
        A.toast(existing ? '作业已更新' : '作业已发布');
        if (onDone) onDone();
      } catch (err) {
        errBox.hidden = false;
        errBox.textContent = err.message || '保存失败';
        submit.disabled = false;
        submit.textContent = existing ? '保存作业' : '发布作业';
      }
    });
    setTimeout(() => document.getElementById('as-title').focus(), 30);
  }

  function openPrepareReposModal(assignment, onDone) {
    A.modal.open(`
      <form id="prepare-repos-form" class="modal-form" autocomplete="off" novalidate>
        <div class="modal-form-head">
          <span class="card-icon">${icon('repo')}</span>
          <div><h3>准备学生作业仓库 · ${esc(assignment.title)}</h3><p class="muted small">缺少目标仓库时从课程 ${assignment.language === 'cpp' ? 'C++' : 'Python'} 模板生成；已有仓库不会覆盖。仓库名：${esc(assignment.repo_name)}</p></div>
        </div>
        <div class="form-field">
          <label for="pr-accounts">指定学生账号（可选）</label>
          <input id="pr-accounts" type="text" placeholder="例如 theo；多个账号用逗号分隔；留空则为该作业全部派发对象">
          <span class="field-hint">${icon('info')}<span>只会创建 / 检查作业派发范围内“学生账号 / ${esc(assignment.repo_name)}”，已有仓库保持不变。</span></span>
        </div>
        <div id="pr-error" class="auth-error" role="alert" hidden></div>
        <div class="confirm-actions"><button class="btn btn-ghost" type="button" data-modal-close>取消</button><button class="btn btn-primary" id="pr-submit" type="submit">准备仓库</button></div>
      </form>`, { className: 'modal-md' });
    const form = document.getElementById('prepare-repos-form');
    const errBox = document.getElementById('pr-error');
    const submit = document.getElementById('pr-submit');
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const raw = document.getElementById('pr-accounts').value.trim();
      const accounts = raw ? raw.split(/[,，\s]+/).map((item) => item.trim().toLowerCase()).filter(Boolean) : undefined;
      errBox.hidden = true;
      submit.disabled = true;
      submit.textContent = '正在准备…';
      try {
        const result = await A.api(`/api/v1/assignments/${encodeURIComponent(assignment.assignment_id)}/repos`, { method: 'POST', body: accounts ? { accounts } : {} });
        A.modal.close();
        const s = result.summary || {};
        A.toast(`仓库准备完成：新建 ${s.created || 0}，已存在 ${s.existing || 0}，跳过 ${s.skipped || 0}，失败 ${s.failed || 0}`, s.failed ? 'error' : 'ok');
        if (s.failed) {
          const failed = (result.results || []).filter((item) => item.status === 'failed');
          A.modal.open(`<div class="modal-form"><div class="modal-form-head"><span class="card-icon">${icon('alert')}</span><div><h3>部分仓库准备失败</h3><p class="muted small">以下学生仓库未生成，请检查其 Gitea 账号或令牌范围。</p></div></div><div class="readonly-note">${failed.map((item) => `<div><strong class="mono">${esc(item.repo)}</strong>：${esc(item.message || '失败')}</div>`).join('')}</div><div class="confirm-actions"><button class="btn btn-primary" type="button" data-modal-close>关闭</button></div></div>`, { className: 'modal-md' });
        }
        if (onDone) onDone();
      } catch (err) {
        errBox.hidden = false;
        errBox.textContent = err.message || '准备仓库失败';
        submit.disabled = false;
        submit.textContent = '准备仓库';
      }
    });
    setTimeout(() => document.getElementById('pr-accounts').focus(), 30);
  }

  views.repos = {
    async render(root, ctx) {
      const canManageAssignments = A.can('assignments.manage');
      const [repoData, signalData, assignmentData, audienceData] = await Promise.all([
        A.api('/api/v1/repos'),
        A.api('/api/v1/signals?limit=200'),
        A.api('/api/v1/assignments'),
        canManageAssignments ? A.api('/api/v1/assignments/audience') : Promise.resolve({ classes: [], students: [] }),
      ]);
      if (ctx.stale()) return;
      const repos = repoData.items || [];
      const signals = signalData.items || [];
      const assignments = assignmentData.items || [];
      const audience = audienceData || { classes: [], students: [] };
      const assignmentRows = assignments.map((a) => `<tr>
        <td><strong>${esc(a.title)}</strong><div class="cell-sub">${esc(a.assignment_id)}</div></td>
        <td class="mono">${esc(a.target_repo || '—')}<div class="cell-sub">${a.language === 'cpp' ? 'C++' : 'Python'}</div></td>
        <td class="small">${esc(A.fmtFull(a.due_at))}${a.overdue ? '<div class="cell-sub">已过截止时间</div>' : ''}</td>
        <td>${assignmentStatusBadge(a)}${a.submitted_at ? `<div class="cell-sub">${esc(A.fmtFull(a.submitted_at))}</div>` : ''}</td>
        <td class="col-actions">${a.target_repo ? `<a class="btn btn-soft btn-sm" href="${esc(A.giteaUrl(a.target_repo))}" target="_blank" rel="noopener">${icon('external')}提交代码</a>` : '—'}</td>
      </tr>`).join('');
      const assignmentCards = assignments.map((a) => {
        const stats = a.stats || {};
        return `<article class="repo-card">
          <div class="repo-card-head">
            <span class="repo-ico">${icon('exam')}</span>
            <div class="repo-title-wrap"><strong class="repo-name">${esc(a.title)}</strong><span class="muted small">${esc(a.assignment_id)} · ${a.language === 'cpp' ? 'C++' : 'Python'}</span></div>
            <span class="badge ${a.published ? 'badge-pass' : 'badge-muted'}">${a.published ? '已发布' : '草稿'}</span>
          </div>
          <p class="muted small">${esc(a.description || '暂无作业说明')}</p>
          <div class="cell-sub">派发对象：<strong>${esc(a.audience_label || '全体在读学生')}</strong></div>
          <div class="repo-stats"><div><strong>${stats.submitted || 0}/${stats.assigned || 0}</strong><span>已提交</span></div><div><strong>${stats.graded || 0}</strong><span>已测评</span></div><div><strong>${stats.passed || 0}</strong><span>通过</span></div></div>
          <div class="cell-sub">学生仓库：本人账号 / ${esc(a.repo_name)} · 截止 ${esc(A.fmtFull(a.due_at))}</div>
          <div class="repo-links"><button class="btn btn-ghost btn-sm" type="button" data-assignment-repos="${esc(a.assignment_id)}">${icon('repo')}准备学生仓库</button><button class="btn btn-soft btn-sm" type="button" data-assignment-edit="${esc(a.assignment_id)}">${icon('edit')}编辑作业</button></div>
        </article>`;
      }).join('');
      const ciList = signals.filter((s) => s.signal_type === 'build_test').slice(0, 8);
      const commitList = signals.filter((s) => s.signal_type === 'code_commit').slice(0, 8);

      const steps = [
        { no: '01', ico: 'git', title: '提交代码', desc: '把作业代码提交到代码托管平台，系统自动记录' },
        { no: '02', ico: 'play', title: '自动检查', desc: '自动检查代码规范与测试' },
        { no: '03', ico: 'shield', title: '反馈结果', desc: '检查完成后自动回传通过或未通过结果' },
        { no: '04', ico: 'activity', title: '更新记录', desc: '学习记录与测评结果同步更新，方便随时查看' },
      ];

      const repoCards = repos.map((r) => {
        const total = r.commits + r.builds || 1;
        const commitPct = Math.round((r.commits / total) * 100);
        return `<article class="repo-card">
          <div class="repo-card-head">
            <span class="repo-ico">${icon('repo')}</span>
            <div class="repo-title-wrap">
              <a class="repo-name mono" href="${esc(repoHash(r.repo))}" title="查看仓库详情">${esc(r.repo)}</a>
              <span class="muted small">最近活动 ${esc(A.relative(r.last_at))}</span>
            </div>
            <a class="icon-btn icon-btn-sm" href="${esc(A.giteaUrl(r.repo))}" target="_blank" rel="noopener" aria-label="在代码托管平台打开" title="在代码托管平台打开">${icon('external')}</a>
          </div>
          <div class="repo-stats">
            <div><strong>${r.commits}</strong><span>提交记录</span></div>
            <div><strong>${r.builds}</strong><span>自动检查记录</span></div>
            <div><strong>${r.signals}</strong><span>记录总量</span></div>
          </div>
          <div class="repo-ratio" title="提交记录 ${r.commits} · 自动检查记录 ${r.builds}">
            ${charts.miniBar([{ label: '提交', value: r.commits, color: '--brand' }, { label: '自动检查', value: r.builds, color: '--teal' }])}
            <div class="repo-ratio-labels"><span><i class="legend-swatch swatch-1"></i>提交 ${commitPct}%</span><span><i class="legend-swatch swatch-2"></i>自动检查 ${100 - commitPct}%</span></div>
          </div>
          <div class="repo-links">
            <a class="btn btn-primary btn-sm" href="${esc(repoHash(r.repo))}">${icon('activity')}查看详情</a>
            <a class="btn btn-soft btn-sm" href="${esc(A.giteaUrl(r.repo))}" target="_blank" rel="noopener">打开仓库</a>
            <a class="btn btn-ghost btn-sm" href="${esc(A.giteaUrl(r.repo, '/actions'))}" target="_blank" rel="noopener">检查记录</a>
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
              <td class="nowrap"><a class="link-arrow" href="${esc(A.giteaUrl(s.repo, '/actions'))}" target="_blank" rel="noopener">查看检查 ${icon('external')}</a></td>
            </tr>`;
          }).join('')
        : `<tr><td colspan="6">${emptyState('play', '暂无自动检查记录', '提交一次代码或手动触发一次自动检查。')}</td></tr>`;

      const commitRows = commitList.length
        ? commitList.map((s) => {
            const p = s.payload || {};
            const sha = String(p.sha || '').slice(0, 8);
            return `<tr>
              <td class="nowrap mono muted">${esc(A.fmtTime(s.occurred_at))}</td>
              <td><a class="entity-link mono" href="${esc(A.giteaUrl(s.repo, '/commit/' + (p.sha || '')))}" target="_blank" rel="noopener" title="在代码托管平台查看提交">${esc(sha || '—')}</a></td>
              <td>${entityRepo(s.repo)}</td>
              <td><a class="entity-link" href="${esc(accountHash(s.account))}" title="查看账号">${esc(s.account)}</a></td>
              <td class="cell-ellipsis" title="${esc(p.message || '')}">${esc(p.message || '—')}</td>
            </tr>`;
          }).join('')
        : `<tr><td colspan="5">${emptyState('git', '暂无代码提交记录', '在代码托管平台提交代码后会出现。')}</td></tr>`;

      root.innerHTML = `
        ${canManageAssignments ? `
          <section class="card">
            ${cardHead({ title: '作业派发', desc: '创建并发布编程作业；学生提交后按“本人账号 / 仓库名”自动统计提交与测评状态', iconName: 'exam', right: `<button class="btn btn-primary btn-sm" id="assignment-new" type="button">${icon('plus')}派发新作业</button>` })}
            ${assignments.length ? `<div class="repo-grid">${assignmentCards}</div>` : emptyState('exam', '暂无派发作业', '点击右上角“派发新作业”，设置仓库名、语言和截止时间。')}
          </section>` : `
          <section class="card">
            ${cardHead({ title: '我的作业', desc: '查看老师已派发的作业、截止时间和本人提交状态', iconName: 'exam' })}
            ${assignments.length ? `<div class="table-wrap"><table class="data-table">
              <thead><tr><th>作业</th><th>我的仓库</th><th>截止时间</th><th>当前状态</th><th class="col-actions">操作</th></tr></thead>
              <tbody>${assignmentRows}</tbody>
            </table></div>` : emptyState('exam', '暂无已发布作业', '老师发布作业后会显示在这里。')}
          </section>`}

        <section class="card">
          ${cardHead({ title: '作业流程', desc: '从提交代码到查看结果的完整过程', iconName: 'zap', right: '<a class="btn btn-soft btn-sm" href="/" target="_blank" rel="noopener">打开代码托管平台</a>' })}
          <div class="pipeline">
            ${steps.map((st, i) => `
              <div class="pipeline-step">
                <div class="step-top"><span class="step-ico">${icon(st.ico)}</span><span class="step-no">第 ${st.no} 步</span></div>
                <h4>${esc(st.title)}</h4>
                <p>${esc(st.desc)}</p>
                ${i < steps.length - 1 ? `<span class="step-arrow">${icon('arrowRight')}</span>` : ''}
              </div>`).join('')}
          </div>
        </section>

        <section class="card">
          ${cardHead({ title: '代码仓库', desc: `共 ${repoData.count || repos.length} 个有学习活动的仓库；点击「查看详情」了解检查结果、参与学生与提交明细`, iconName: 'repo' })}
          ${repos.length ? `<div class="repo-grid">${repoCards}</div>` : emptyState('repo', '暂无仓库活动', '先在代码托管平台提交代码，仓库学习活动会汇总到这里。', '<a class="btn btn-soft btn-sm" href="/" target="_blank" rel="noopener">前往代码托管平台</a>')}
        </section>

        <section class="grid-2">
          <div class="card">
            ${cardHead({ title: '最近自动检查', desc: '系统自动检查的运行结果', iconName: 'play' })}
            <div class="table-wrap"><table>
              <thead><tr><th>时间</th><th>仓库</th><th>结论</th><th>运行编号</th><th>提交编号</th><th></th></tr></thead>
              <tbody>${ciRows}</tbody>
            </table></div>
          </div>
          <div class="card">
            ${cardHead({ title: '最近代码提交', desc: '最近提交的代码记录', iconName: 'git' })}
            <div class="table-wrap"><table>
              <thead><tr><th>时间</th><th>提交</th><th>仓库</th><th>账号</th><th>提交信息</th></tr></thead>
              <tbody>${commitRows}</tbody>
            </table></div>
          </div>
        </section>`;
      const newBtn = root.querySelector('#assignment-new');
      if (newBtn) newBtn.addEventListener('click', () => openAssignmentModal(null, audience, () => A.reload({ preserveScroll: true })));
      root.querySelectorAll('[data-assignment-edit]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const item = assignments.find((a) => a.assignment_id === btn.dataset.assignmentEdit);
          if (item) openAssignmentModal(item, audience, () => A.reload({ preserveScroll: true }));
        });
      });
      root.querySelectorAll('[data-assignment-repos]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const item = assignments.find((a) => a.assignment_id === btn.dataset.assignmentRepos);
          if (item) openPrepareReposModal(item, () => A.reload({ preserveScroll: true }));
        });
      });
    },
  };

  // ============================================================
  // 仓库详情（查看详情页）
  // ============================================================
  views.repo = {
    async render(root, ctx) {
      const owner = ctx.rest[0] || '';
      const name = ctx.rest[1] || '';
      const repo = `${owner}/${name}`;
      const crumb = [{ label: '代码与作业', href: '#/repos' }, { label: repo || '仓库详情' }];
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
          A.setHeader({ title: '仓库未找到', subtitle: `仓库「${repo}」暂无学习记录或测评记录`, crumb });
          root.innerHTML = `<div class="card">${emptyState('repo', '未找到该仓库', `仓库「${repo}」还没有有过学习活动或测评记录。`, '<a class="btn btn-soft btn-sm" href="#/repos">返回代码与作业</a>')}</div>`;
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
        subtitle: `提交 ${counts.commits || 0} 次 · 自动检查 ${counts.builds || 0} 次 · 检查通过率 ${successRate === null || successRate === undefined ? '—' : successRate + '%'}`,
        crumb,
      });

      const conclusions = ci.conclusions || [];
      const ciTotal = conclusions.reduce((s, c) => s + c.count, 0) || 1;
      const ciColor = (c) => (c === 'success' ? '--green' : c === 'failure' || c === 'failed' ? '--red' : c === 'cancelled' ? '--amber' : '--muted');
      const ciRowsHtml = conclusions.length
        ? conclusions.map((c) => `
            <div class="ci-row">
              <span class="ci-name">${esc(A.conclusionLabel(c.conclusion))}</span>
              <span class="ci-track"><span style="width:${Math.max(4, Math.round((c.count / ciTotal) * 100))}%;background:var(${ciColor(c.conclusion)})"></span></span>
              <span class="ci-num">${A.fmtNum(c.count)}</span>
            </div>`).join('')
        : emptyState('play', '暂无检查结果', '该仓库还没有自动检查记录。');

      const latest = ci.latest;
      const latestPayload = latest && latest.payload ? latest.payload : null;
      const ciLatestHtml = latestPayload
        ? `<div class="ci-latest">
            <div class="ci-latest-head">
              <span class="muted small">最近一次自动检查</span>
              ${A.conclusionBadge(latestPayload.conclusion)}
              <span class="mono small">#${esc(latestPayload.run_id ?? '—')}</span>
            </div>
            <div class="ci-latest-grid">
              <div><span>覆盖率</span><strong>${latestPayload.coverage !== undefined && latestPayload.coverage !== null ? esc(latestPayload.coverage) + '%' : '—'}</strong></div>
              <div><span>检查项数</span><strong>${esc(latestPayload.tests_total ?? '—')}</strong></div>
              <div><span>耗时</span><strong>${latestPayload.duration_ms ? esc(Math.round(Number(latestPayload.duration_ms) / 100) / 10) + 's' : '—'}</strong></div>
              <div><span>提交编号</span><strong class="mono">${esc(String(latestPayload.sha || '').slice(0, 8) || '—')}</strong></div>
            </div>
            <a class="link-arrow" href="#/signals?repo=${encodeURIComponent(repo)}&type=build_test">查看全部检查记录 ${icon('chevronRight')}</a>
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
                <span><b>${p.builds}</b>自动检查</span>
              </span>
              <span class="person-go">${icon('chevronRight')}</span>
            </a>`).join('')}</div>`
        : emptyState('users', '暂无贡献者', '该仓库还没有关联到实名账号的记录。');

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
        : `<tr><td colspan="4">${emptyState('git', '暂无提交记录', '该仓库还没有提交记录。')}</td></tr>`;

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
        : `<tr><td colspan="5">${emptyState('play', '暂无自动检查记录', '该仓库还没有自动检查记录。')}</td></tr>`;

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
                ${successRate !== null && successRate !== undefined ? `<span class="tag ${successRate >= 80 ? 'tag-green' : successRate >= 50 ? 'tag-amber' : 'tag-red'}">检查通过率 ${esc(successRate)}%</span>` : ''}
                ${data.last_at ? `<span class="tag tag-muted">最近活动 ${esc(A.relative(data.last_at))}</span>` : ''}
              </div>
              <h2 class="mono">${esc(repo)}</h2>
              <p class="detail-sub">贡献者 ${A.fmtNum(counts.contributors || 0)} 人 · 提交记录 ${A.fmtNum(counts.commits || 0)} 条 · 自动检查 ${A.fmtNum(counts.builds || 0)} 次 · 测评 ${A.fmtNum(counts.assessments || 0)} 条</p>
            </div>
          </div>
          <div class="detail-actions">
            <a class="btn btn-ghost btn-sm" href="${esc(A.giteaUrl(repo))}" target="_blank" rel="noopener">${icon('external')}代码仓库</a>
            <a class="btn btn-ghost btn-sm" href="${esc(A.giteaUrl(repo, '/actions'))}" target="_blank" rel="noopener">${icon('play')}检查记录</a>
            <a class="btn btn-primary btn-sm" href="#/signals?repo=${encodeURIComponent(repo)}">${icon('activity')}该仓库记录</a>
            <a class="btn btn-soft btn-sm" href="#/assessments?repo=${encodeURIComponent(repo)}">${icon('shield')}该仓库测评</a>
            <a class="btn btn-ghost btn-sm" href="#/repos">${icon('arrowLeft')}返回列表</a>
          </div>
        </section>

        <section class="stat-strip cols-5">
          ${miniStat('代码提交', A.fmtNum(counts.commits || 0), 'blue', '每次提交')}
          ${miniStat('自动检查', A.fmtNum(counts.builds || 0), 'teal', '每次自动检查')}
          ${miniStat('检查通过率', successRate === null || successRate === undefined ? '—' : `${successRate}%`, 'green', `共 ${ci.total || 0} 次检查`)}
          ${miniStat('贡献者', A.fmtNum(counts.contributors || 0), 'violet', '去重实名账号')}
          ${miniStat('测评记录', A.fmtNum(counts.assessments || 0), 'amber', '通过 / 未通过 / 待确认')}
        </section>

        <section class="grid-charts">
          <div class="card">
            ${cardHead({
              title: '近 14 天活动趋势',
              desc: '该仓库每日代码提交与自动检查记录（点击柱形查看当天记录）',
              iconName: 'activity',
              right: '<div class="legend-inline"><span><i class="legend-swatch swatch-1"></i>代码提交</span><span><i class="legend-swatch swatch-2"></i>自动检查</span></div>',
            })}
            <div class="chart-box">${charts.activity(data.daily_activity || [], { drillHref: (date) => `#/signals?repo=${encodeURIComponent(repo)}&date=${encodeURIComponent(date)}` })}</div>
          </div>
          <div class="card">
            ${cardHead({ title: '检查结果分布', desc: '按自动检查结果统计', iconName: 'play' })}
            <div class="ci-bars">${ciRowsHtml}</div>
            ${ciLatestHtml}
          </div>
        </section>

        <section class="grid-2">
          <div class="card">
            ${cardHead({ title: '最近代码提交', desc: '最近 12 条代码提交记录', iconName: 'git', right: '<a class="btn btn-soft btn-sm" href="#/signals?repo=' + encodeURIComponent(repo) + '&type=code_commit">全部提交</a>' })}
            <div class="table-wrap"><table>
              <thead><tr><th>时间</th><th>提交</th><th>提交信息</th><th>作者</th></tr></thead>
              <tbody>${commitRows}</tbody>
            </table></div>
          </div>
          <div class="card">
            ${cardHead({ title: '最近自动检查', desc: '最近 12 条自动检查记录', iconName: 'play', right: '<a class="btn btn-soft btn-sm" href="#/signals?repo=' + encodeURIComponent(repo) + '&type=build_test">全部检查</a>' })}
            <div class="table-wrap"><table>
              <thead><tr><th>时间</th><th>运行编号</th><th>结论</th><th>提交编号</th><th>覆盖率</th></tr></thead>
              <tbody>${buildRows}</tbody>
            </table></div>
          </div>
        </section>

        <section class="grid-2">
          <div class="card">
            ${cardHead({ title: '贡献者', desc: '在该仓库有过学习活动的账号，点击进入查看账号', iconName: 'users' })}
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
          if (item) openAssessmentDrawer(item, A.can('assessments.write'), () => A.reload({ preserveScroll: true }));
        });
      });
    },
  };

  // ============================================================
  // 自动测评
  // ============================================================
  const SCENARIOS = [
    { id: 'pass', label: '正常通过样例', expect: 'PASS', tone: 'green', ico: 'check', desc: '两次检查都通过 → 判定为通过' },
    { id: 'fail', label: '未通过样例', expect: 'FAIL', tone: 'red', ico: 'cross', desc: '两次检查都失败且原因一致 → 判定为未通过' },
    { id: 'timeout', label: '超时样例', expect: 'UNDETERMINED', tone: 'amber', ico: 'clock', desc: '两次检查都超时 → 暂不判定，转人工复核' },
    { id: 'env', label: '环境异常样例', expect: 'UNDETERMINED', tone: 'amber', ico: 'alert', desc: '检查环境出现故障 → 暂不判定，转人工复核' },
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

  function openAssessmentReview(a, onDone) {
    A.modal.open(`
      <form id="assessment-review-form" class="modal-form" autocomplete="off" novalidate>
        <div class="modal-form-head">
          <span class="card-icon">${icon('shield')}</span>
          <div><h3>人工复核确认</h3><p class="muted small">自动结论为“待确认”。请查看检查原因和两次运行明细后给出人工结论；原自动证据会保留。</p></div>
        </div>
        <div class="readonly-note"><span><strong>测评编号：</strong><code>${esc(a.assessment_id)}</code><br><strong>待确认原因：</strong>${esc((a.reasons || []).join('、') || 'missing_failure_signature')}</span></div>
        <div class="form-field" style="margin-top:12px"><label for="ar-verdict">人工结论 *</label><select id="ar-verdict"><option value="PASS">通过 PASS</option><option value="FAIL">未通过 FAIL</option></select></div>
        <div class="form-field"><label for="ar-note">复核说明 *</label><textarea id="ar-note" class="answer-input" rows="4" placeholder="说明检查结果、判断依据以及为何确认通过或不通过"></textarea></div>
        <div id="ar-error" class="auth-error" hidden></div>
        <div class="confirm-actions"><button class="btn btn-ghost" type="button" data-modal-close>取消</button><button class="btn btn-primary" id="ar-submit" type="submit">确认人工结论</button></div>
      </form>`, { className: 'modal-md' });
    const form = document.getElementById('assessment-review-form');
    const err = document.getElementById('ar-error');
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      const verdict = document.getElementById('ar-verdict').value;
      const note = document.getElementById('ar-note').value.trim();
      if (note.length < 2) { err.hidden = false; err.textContent = '请填写至少 2 个字符的复核说明'; return; }
      const submit = document.getElementById('ar-submit');
      submit.disabled = true; submit.textContent = '正在确认…'; err.hidden = true;
      try {
        await A.api(`/api/v1/assessments/${encodeURIComponent(a.assessment_id)}/review`, { method: 'POST', body: { verdict, note } });
        A.modal.close();
        A.toast(`人工复核已确认：${A.verdictLabel(verdict)}`);
        if (onDone) await onDone();
      } catch (error) {
        err.hidden = false; err.textContent = error.message || '确认失败';
        submit.disabled = false; submit.textContent = '确认人工结论';
      }
    });
  }

  function openAssessmentDrawer(a, canWrite = false, onDone = null) {
    const detail = a.detail || {};
    const inner = detail.detail || {};
    const runs = Array.isArray(inner.runs) ? inner.runs : [];
    const meta = metaGrid([
      { label: '结论', html: A.verdictBadge(a.verdict) },
      { label: '自动结论', html: a.auto_verdict ? A.verdictBadge(a.auto_verdict) : '—' },
      { label: '人工复核', html: a.manual_confirmed ? `<span class="tag tag-green">已人工确认</span><div class="cell-sub">${esc((a.review || {}).reviewed_by || '')} · ${esc(A.fmtFull((a.review || {}).reviewed_at))}</div>` : detail.manual_review ? '<span class="tag tag-amber">需要人工复核</span>' : '<span class="tag tag-green">无需复核</span>' },
      { label: '账号', html: a.account ? entityAccount(a.account, null, { sub: false }) : '—' },
      { label: '仓库', html: a.repo ? entityRepo(a.repo, { external: false }) : '—' },
      { label: '作业', html: esc(a.assignment || '—') },
      { label: '提交', html: `<code>${esc(String(a.commit_sha || '—').slice(0, 12))}</code>` },
      { label: '测评编号', html: `<code>${esc(a.assessment_id)}</code>` },
      { label: '时间', html: esc(A.fmtFull(a.created_at)) },
    ]);
    const actions = `<div class="drawer-actions">
      ${canWrite && a.verdict === 'UNDETERMINED' && !a.manual_confirmed ? `<button class="btn btn-primary btn-sm" id="asm-review" type="button">${icon('check')}人工确认</button>` : ''}
      ${a.account ? `<a class="btn btn-soft btn-sm" href="${esc(accountHash(a.account))}">${icon('user')}查看账号</a>` : ''}
      ${a.repo ? `<a class="btn btn-soft btn-sm" href="${esc(repoHash(a.repo))}">${icon('repo')}查看仓库</a>` : ''}
      <a class="btn btn-ghost btn-sm" href="#/assessments?verdict=${encodeURIComponent(a.verdict)}">${icon('shield')}同结论测评</a>
    </div>`;
    const reasons = (a.reasons || []).length
      ? `<h4 class="drawer-h4">判定依据</h4><ul class="reason-list">${a.reasons.map((r) => `<li>${esc(r)}</li>`).join('')}</ul>`
      : '';
    const runsHtml = runs.length
      ? `<h4 class="drawer-h4">检查明细</h4><div class="table-wrap"><table class="mini-table">
          <thead><tr><th>#</th><th>状态</th><th>结果</th><th>耗时</th></tr></thead>
          <tbody>${runs.map((r, i) => `<tr><td class="mono muted">${i + 1}</td><td>${runStatusTag(r.status)}</td><td class="mono">${esc(r.exit_code === null || r.exit_code === undefined ? '—' : (r.exit_code === 0 ? '正常' : '异常'))}</td><td class="mono">${r.duration_ms ? esc(r.duration_ms) + ' ms' : '—'}</td></tr>`).join('')}</tbody>
        </table></div>`
      : '';
    const reviewNote = a.manual_confirmed ? `<h4 class="drawer-h4">人工复核说明</h4><div class="readonly-note"><span>${esc((a.review || {}).note || '')}</span></div>` : '';
    A.drawer.open({ eyebrow: '测评结果', title: a.assignment || a.assessment_id, metaHtml: meta, bodyHtml: actions + reviewNote + reasons + runsHtml });
    const reviewBtn = document.getElementById('asm-review');
    if (reviewBtn) reviewBtn.addEventListener('click', () => openAssessmentReview(a, onDone));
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
        { verdict: 'PASS', tone: 'green', ico: 'check', title: '通过', desc: '两次独立检查都通过且环境正常，判定为通过。' },
        { verdict: 'FAIL', tone: 'red', ico: 'cross', title: '未通过', desc: '两次检查都失败且原因一致，判定为未通过。' },
        { verdict: 'UNDETERMINED', tone: 'amber', ico: 'alert', title: '待确认', desc: '超时、环境异常或结果不一致时不判定为失败，转人工复核。' },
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
          ${cardHead({ title: '测评演示', desc: '选择一个样例执行，查看测评结果如何产生（用于演示）', iconName: 'shield' })}
          <div class="demo-layout">
            <div class="demo-left">
              <div class="scenario-list" id="scenario-list" role="radiogroup" aria-label="测评样例">
                ${SCENARIOS.map((s) => `
                  <button type="button" class="scenario-option tone-${s.tone} ${A.state.demoScenario === s.id ? 'selected' : ''}" data-scenario="${s.id}" role="radio" aria-checked="${A.state.demoScenario === s.id}">
                    <span class="scenario-ico">${icon(s.ico)}</span>
                    <span class="scenario-text"><strong>${esc(s.label)}</strong><small>${esc(s.desc)}</small></span>
                    <span class="scenario-expect">${A.verdictBadge(s.expect)}</span>
                  </button>`).join('')}
              </div>
              <button class="btn btn-primary btn-block" id="demo-run" type="button">${icon('play')}执行测评演示</button>
              <p class="hint-small">每次执行会生成一条演示记录，显示在下方列表中。</p>
            </div>
            <div class="demo-right">
              <div class="demo-console-head"><span class="console-dots"><i></i><i></i><i></i></span><span>测评过程</span></div>
              <div class="demo-steps" id="demo-steps">
                <div class="demo-placeholder">${icon('shield')}<span>选择左侧样例并点击「执行测评演示」<br>查看测评过程与结果</span></div>
              </div>
              <div id="demo-result"></div>
            </div>
          </div>
        </section>` : `<section class="card demo-readonly">
          <div class="readonly-note">
            <span class="readonly-ico">${icon('lock')}</span>
            <div>
              <strong>查看模式</strong>
              <p>当前身份（${esc(A.roleLabel((A.state.user || {}).role))}）可查看本人测评结果；发布或重新测评由教师完成。</p>
            </div>
          </div>
        </section>`}

        <section class="card">
          <div class="card-head">
            <div class="card-head-main">
              <span class="card-icon">${icon('stream')}</span>
              <div><h3 class="card-title">测评记录</h3><p class="card-desc">最近 200 条测评结果；点击「查看」了解评分依据与检查明细</p></div>
            </div>
            <div class="card-head-right">
              <div class="segmented" id="as-filter" role="group" aria-label="按结论筛选"></div>
            </div>
          </div>
          <div class="filter-chips" id="as-chips"></div>
          <div class="table-wrap" style="margin-top:12px">
            <table>
              <thead><tr><th>时间</th><th>测评编号</th><th>账号</th><th>作业 / 仓库</th><th>结果</th><th>人工复核</th><th>原因</th><th></th></tr></thead>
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
        const opts = [['', '全部'], ['PASS', '通过'], ['FAIL', '未通过'], ['UNDETERMINED', '待确认']];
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
            ? (canWrite ? '可清除筛选查看全部，或选择上方场景运行一次评分演示。' : '可清除筛选查看全部记录。')
            : (canWrite ? '可选择上方场景运行一次评分演示，结论会实时落库。' : '暂无测评记录。');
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
            <td>${a.manual_confirmed ? `<span class="tag tag-green">已人工确认</span><div class="cell-sub">${esc((a.review || {}).reviewed_by || '')}</div>` : a.manual_review ? '<span class="tag tag-amber">需要复核</span>' : '<span class="tag tag-muted">无需复核</span>'}</td>
            <td class="cell-ellipsis muted" title="${esc((a.reasons || []).join(', '))}">${esc((a.reasons || []).join(', ') || '—')}</td>
            <td class="nowrap"><button class="btn ${canWrite && a.verdict === 'UNDETERMINED' && !a.manual_confirmed ? 'btn-primary' : 'btn-soft'} btn-sm" data-as="${esc(a.assessment_id)}" type="button">${canWrite && a.verdict === 'UNDETERMINED' && !a.manual_confirmed ? '复核' : '查看'}</button></td>
          </tr>`).join('');
      };

      const paintDemoResult = (created) => {
        const manual = created.detail && created.detail.manual_review;
        const runs = created.detail && created.detail.detail && Array.isArray(created.detail.detail.runs) ? created.detail.detail.runs : [];
        demoBox.innerHTML = `<div class="demo-result verdict-${esc(created.verdict.toLowerCase())}">
          <div class="dr-head"><span class="dr-label">测评结果</span>${A.verdictBadge(created.verdict)}</div>
          <div class="dr-id mono">${esc(created.assessment_id)}</div>
          <ul class="reason-list">${(created.reasons || []).map((r) => `<li>${esc(r)}</li>`).join('')}</ul>
          <div class="dr-flags">
            ${manual ? '<span class="tag tag-amber">需要人工复核</span>' : '<span class="tag tag-green">无需人工复核</span>'}
            <span class="tag tag-muted">${runs.length || '—'} 次检查</span>
          </div>
          <button class="btn btn-ghost btn-sm btn-block" id="demo-detail" type="button">查看详细结果</button>
        </div>`;
        const detailBtn = demoBox.querySelector('#demo-detail');
        if (detailBtn) detailBtn.addEventListener('click', () => openAssessmentDrawer(created, canWrite, reloadItems));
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
        runBtn.innerHTML = '<span class="spinner"></span>评分中…';
        demoBox.innerHTML = '';
        const stepDefs = [
          { label: '准备两次独立检查', detail: sc.desc },
          { label: '提交测评', detail: '系统按统一规则自动判定' },
          { label: '生成测评结果', detail: '结果保存后可在下方列表查看' },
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
          A.toast(`测评完成：${A.verdictLabel(created.verdict)}（预期：${A.verdictLabel(sc.expect)}）`);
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
            A.toast(`评分演示失败：${err.message}`, 'error');
          }
        } finally {
          if (!ctx.stale()) {
            runBtn.disabled = false;
            runBtn.innerHTML = `${icon('play')}执行测评演示`;
          }
        }
      });

      tbody.addEventListener('click', (e) => {
        const btn = e.target.closest('[data-as]');
        if (!btn) return;
        const found = items.find((a) => a.assessment_id === btn.dataset.as);
        if (found) openAssessmentDrawer(found, canWrite, reloadItems);
      });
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
      const [health, ready, vlab, opsRes, ovRes, monitoringRes] = await Promise.allSettled([
        probe('/healthz', (d) => d && d.status === 'ok'),
        probe('/ai-edu/readyz', (d) => d && d.status === 'ready'),
        probe('/vlab/healthz', isVlabOk),
        A.api('/api/v1/ops'),
        A.fetchOverview(),
        A.api('/api/v1/ops/monitoring'),
      ]);
      if (ctx.stale()) return;
      const healthP = health.status === 'fulfilled' ? health.value : { ok: false, ms: 0, error: '请求失败' };
      const readyP = ready.status === 'fulfilled' ? ready.value : { ok: false, ms: 0, error: '请求失败' };
      const vlabP = vlab.status === 'fulfilled' ? vlab.value : { ok: false, ms: 0, error: '请求失败' };
      const ops = opsRes.status === 'fulfilled' ? opsRes.value : null;
      const ov = ovRes.status === 'fulfilled' ? ovRes.value : null;
      const monitoring = monitoringRes.status === 'fulfilled' ? monitoringRes.value : null;
      const dbName = readyP.ok && readyP.data ? String(readyP.data.db || '').replace('postgres', 'PostgreSQL').replace('sqlite', 'SQLite') : '不可用';

      const probes = [
        { name: '学习平台', p: healthP, detail: healthP.ok ? '运行正常' : healthP.error || '检查失败', ico: 'server' },
        { name: '数据库', p: readyP, detail: readyP.ok ? '连接正常' : readyP.error || '检查失败', ico: 'database' },
        { name: '实验服务', p: vlabP, detail: vlabP.ok ? '运行正常' : vlabP.error || '检查失败', ico: 'zap' },
      ];

      const links = [
        { title: '代码托管平台', desc: '代码仓库与提交记录', url: '/', ico: 'git' },
        { title: '监控图表', desc: '查看平台运行情况图表', url: '/monitor/', ico: 'activity' },
        { title: '实验服务', desc: '实验环境服务状态', url: '/vlab/', ico: 'zap' },
      ];
      const queue = (ops && ops.assessment_queue) || {};
      const queueMetrics = [
        ['等待处理', A.fmtNum(queue.pending || 0), '持久队列 pending'],
        ['正在运行', A.fmtNum(queue.running || 0), 'worker 正在判分'],
        ['已完成', A.fmtNum(queue.done || 0), '结论已幂等落库'],
        ['失败死信', A.fmtNum(queue.failed || 0), '任务载荷异常'],
        [
          '最早待处理等待',
          queue.oldest_pending_seconds === null || queue.oldest_pending_seconds === undefined
            ? '—'
            : A.fmtSeconds(queue.oldest_pending_seconds),
          '瞬时故障会指数退避重试',
        ],
      ];
      const monTargets = (monitoring && monitoring.targets) || {};
      const monRules = (monitoring && monitoring.rules) || {};
      const monBackup = (monitoring && monitoring.backup) || {};
      const monHost = (monitoring && monitoring.host) || {};
      const monitorCards = [
        {
          label: '抓取目标',
          value: monitoring ? `${A.fmtNum(monTargets.up || 0)} / ${A.fmtNum(monTargets.total || 0)}` : '—',
          hint: monTargets.down && monTargets.down.length ? `${monTargets.down.length} 个目标异常` : '全部抓取与探测目标正常',
          tone: monTargets.down && monTargets.down.length ? 'is-bad' : 'is-ok',
        },
        {
          label: '告警规则',
          value: monitoring ? `${A.fmtNum(monRules.healthy || 0)} / ${A.fmtNum(monRules.total || 0)}` : '—',
          hint: `${A.fmtNum(monRules.firing || 0)} 条正在触发`,
          tone: monRules.firing ? 'is-warn' : 'is-ok',
        },
        {
          label: '当前活动告警',
          value: monitoring ? A.fmtNum(monitoring.alert_count || 0) : '—',
          hint: monitoring && monitoring.alertmanager_reachable ? 'Alertmanager 连接正常' : 'Alertmanager 暂不可达',
          tone: monitoring && monitoring.alert_count ? 'is-bad' : monitoring && monitoring.alertmanager_reachable ? 'is-ok' : 'is-warn',
        },
        {
          label: '最近成功备份',
          value: monBackup.available ? A.fmtDuration(monBackup.age_seconds || 0) : '—',
          hint: monBackup.available ? `完成于 ${A.fmtFull(monBackup.last_success_at)}` : '没有找到备份成功指标',
          tone: !monBackup.available || (monBackup.age_seconds || 0) > 26 * 3600 ? 'is-bad' : 'is-ok',
        },
        {
          label: '主机 CPU',
          value: monHost.cpu_percent === null || monHost.cpu_percent === undefined ? '—' : `${monHost.cpu_percent}%`,
          hint: '最近 5 分钟平均使用率',
          tone: (monHost.cpu_percent || 0) >= 90 ? 'is-bad' : '',
        },
        {
          label: '主机内存',
          value: monHost.memory_percent === null || monHost.memory_percent === undefined ? '—' : `${monHost.memory_percent}%`,
          hint: '已使用内存占比',
          tone: (monHost.memory_percent || 0) >= 90 ? 'is-bad' : '',
        },
        {
          label: '根分区磁盘',
          value: monHost.disk_percent === null || monHost.disk_percent === undefined ? '—' : `${monHost.disk_percent}%`,
          hint: '已使用空间占比',
          tone: (monHost.disk_percent || 0) >= 85 ? 'is-bad' : '',
        },
      ];
      const severityBadge = (severity) => {
        if (severity === 'critical') return '<span class="badge badge-fail">严重</span>';
        return '<span class="badge badge-undetermined">警告</span>';
      };
      const monitoringAlerts = monitoring && Array.isArray(monitoring.alerts) ? monitoring.alerts : [];

      const eventBars = ops && (ops.event_types || []).length
        ? (() => {
            const max = Math.max(...ops.event_types.map((e) => e.count), 1);
            const typeName = { 'commit.pushed': '代码提交', 'ci.completed': '自动检查完成' };
            return ops.event_types.map((e) => `<div class="bar-row">
              <span class="bar-label">${esc(typeName[e.event_type] || e.event_type)}</span>
              <span class="bar-track"><span class="bar-fill" style="width:${Math.max(4, Math.round((e.count / max) * 100))}%;display:block;height:100%"></span></span>
              <span class="bar-count">${A.fmtNum(e.count)}</span>
            </div>`).join('');
          })()
        : '<div class="empty-state compact"><p>暂无动态数据</p></div>';

      root.innerHTML = `
        <section class="probe-grid">
          ${probes.map((item) => `
            <div class="probe-card ${item.p.ok ? 'is-ok' : 'is-bad'}">
              <div class="probe-head">
                <span class="probe-ico">${icon(item.ico)}</span>
                <div><strong>${esc(item.name)}</strong></div>
                <span class="probe-pill"><span class="dot"></span>${item.p.ok ? '正常' : '异常'}</span>
              </div>
              <div class="probe-body">
                <span class="probe-latency">${item.p.ms.toFixed(1)}<small>ms</small></span>
                <span class="probe-detail">${esc(item.detail)}</span>
              </div>
            </div>`).join('')}
        </section>

        <section class="card">
          ${cardHead({
            title: '监控健康摘要',
            desc: '来自 Prometheus 与 Alertmanager 的实时汇总；监控服务不可用时不会影响门户其他页面',
            iconName: 'activity',
            right: '<a class="btn btn-soft btn-sm" href="/monitor/" target="_blank" rel="noopener">打开 Grafana ' + icon('external') + '</a>',
          })}
          ${monitoring && monitoring.available ? `
            <div class="metric-grid monitoring-summary-grid">
              ${monitorCards.map((item) => `<div class="metric-card ${item.tone}"><span class="metric-label">${esc(item.label)}</span><strong class="metric-value">${esc(item.value)}</strong><span class="metric-hint">${esc(item.hint)}</span></div>`).join('')}
            </div>
            ${monitoringAlerts.length ? `
              <h4 class="sub-title">当前活动告警</h4>
              <div class="table-wrap"><table class="data-table">
                <thead><tr><th>级别</th><th>告警名称</th><th>实例</th><th>开始时间</th><th>说明</th></tr></thead>
                <tbody>${monitoringAlerts.map((alert) => `<tr>
                  <td>${severityBadge(alert.severity)}</td>
                  <td><strong class="mono">${esc(alert.name)}</strong><div class="cell-sub">${esc(alert.state || '')}</div></td>
                  <td class="mono small">${esc(alert.instance || '—')}</td>
                  <td class="nowrap muted">${esc(alert.active_at ? A.relative(alert.active_at) : '—')}</td>
                  <td class="small">${esc(alert.summary || '—')}</td>
                </tr>`).join('')}</tbody>
              </table></div>` : '<div class="readonly-note is-ok" style="margin-top:12px">' + icon('check') + '<span>当前没有待处理告警，抓取链路和告警规则均正常。</span></div>'}
            ${monitoring.errors && monitoring.errors.length ? `<p class="hint-small">${icon('info')} 部分辅助指标暂未取得：${esc(monitoring.errors.map((item) => item.source).join('、'))}；其余摘要仍可正常查看。</p>` : ''}
          ` : errorCard('Prometheus 或 Alertmanager 暂时不可达，请稍后刷新；门户登录、作业和学习数据不受影响。')}
        </section>

        <section class="grid-2">
          <div class="card">
            ${cardHead({
              title: '运行概况',
              desc: '查看服务运行时长、数据更新与最近操作情况',
              iconName: 'server',
              right: `<button class="btn btn-soft btn-sm" id="ops-refresh" type="button">${icon('refresh')}刷新状态</button>`,
            })}
            ${ops ? `
              <div class="ops-stat-grid">
                <div class="ops-stat"><span>服务运行时长</span><strong>${ops.uptime_seconds !== null && ops.uptime_seconds !== undefined ? esc(A.fmtDuration(ops.uptime_seconds)) : '—'}</strong></div>
                <div class="ops-stat"><span>数据存储</span><strong>${esc(ops.db_backend === 'postgres' ? '主数据库' : ops.db_backend === 'sqlite' ? '本地数据库' : '正常')}</strong></div>
                <div class="ops-stat"><span>平均记录延迟</span><strong>${esc(A.fmtSeconds(ops.ingest_lag && ops.ingest_lag.avg_seconds))}</strong></div>
                <div class="ops-stat"><span>最大记录延迟</span><strong>${esc(A.fmtSeconds(ops.ingest_lag && ops.ingest_lag.max_seconds))}</strong></div>
                <div class="ops-stat"><span>最近数据更新</span><strong class="sm">${esc(ops.latest_event_at ? A.fmtTime(ops.latest_event_at) : '—')}</strong></div>
                <div class="ops-stat"><span>最近交卷</span><strong class="sm">${esc(ops.latest_submission_at ? A.fmtTime(ops.latest_submission_at) : '—')}</strong></div>
              </div>
              <h4 class="sub-title">学习动态类型分布</h4>
              <div class="bars">${eventBars}</div>
            ` : errorCard('运行数据暂时无法获取，请稍后重试')}
          </div>
          <div class="card">
            ${cardHead({ title: '告警通知流程', desc: '监控数据 → 发现异常 → 发送通知', iconName: 'alert' })}
            <div class="flow-chips">
              <span class="flow-chip">${icon('activity')}数据采集</span><span class="flow-arrow">${icon('arrowRight')}</span>
              <span class="flow-chip">${icon('filter')}异常判断</span><span class="flow-arrow">${icon('arrowRight')}</span>
              <span class="flow-chip">${icon('alert')}告警整理</span><span class="flow-arrow">${icon('arrowRight')}</span>
              <span class="flow-chip">${icon('external')}消息通知</span>
            </div>
            <div class="ops-round">平台共有 ${ov ? A.fmtNum(ov.counts.signals) : '—'} 条学习记录、${ov ? A.fmtNum(ov.counts.assessments) : '—'} 条测评记录，本页数据与运行情况实时同步。</div>
            <h4 class="sub-title">常用入口</h4>
            <div class="link-grid compact">
              ${links.map((l) => `<a class="link-card" href="${esc(l.url)}" target="_blank" rel="noopener">
                <span class="link-ico">${icon(l.ico)}</span>
                <span class="link-text"><strong>${esc(l.title)}</strong><span>${esc(l.desc)}</span></span>
                <span class="link-go">${icon('external')}</span>
              </a>`).join('')}
            </div>
          </div>
        </section>

        <section class="card">
          ${cardHead({ title: '测评任务队列', desc: '来自 assessment_jobs 的当前状态，实时反映自动测评排队与执行情况', iconName: 'shield' })}
          <div class="metric-grid">
            ${queueMetrics.map(([label, value, hint]) => `<div class="metric-card"><span class="metric-label">${esc(label)}</span><strong class="metric-value">${esc(value)}</strong><span class="metric-hint">${esc(hint)}</span></div>`).join('')}
          </div>
          <p class="hint-small">Prometheus 与 Alertmanager 端口仅绑定服务器回环地址，告警规则与历史数据请由管理员在服务器本机或经受保护的管理通道查看，不再提供不安全的 HTTP 直连链接。</p>
        </section>`;

      root.querySelector('#ops-refresh').addEventListener('click', () => A.reload({ preserveScroll: true }));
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
  const NEW_CLASS_VALUE = '__new_class__';

  function classOptionsHtml(classes, current) {
    const entries = (classes || []).filter((item) => item && item.class_name && item.class_name !== '未分班');
    const names = new Set(entries.map((item) => item.class_name));
    const options = entries.map((item) => `<option value="${esc(item.class_name)}">${esc(item.class_name)}（${A.fmtNum(item.count || 0)} 人）</option>`);
    if (current && current !== '未分班' && !names.has(current)) {
      options.unshift(`<option value="${esc(current)}">${esc(current)}（当前班级）</option>`);
    }
    return `<option value="">未分班</option>${options.join('')}<option value="${NEW_CLASS_VALUE}">＋新增班级…</option>`;
  }

  function bindClassPicker(select, newInput, current) {
    if (!select || !newInput) return;
    if (current && current !== '未分班') select.value = current;
    const sync = () => {
      const creating = select.value === NEW_CLASS_VALUE;
      newInput.hidden = !creating;
      newInput.required = creating;
    };
    select.addEventListener('change', sync);
    sync();
  }

  function pickedClassName(select, newInput) {
    if (!select) return '';
    if (select.value === NEW_CLASS_VALUE) return (newInput && newInput.value || '').trim();
    return (select.value || '').trim();
  }

  function showOnboardingResult(result) {
    const labels = {
      created: '已创建',
      existing: '已存在',
      updated: '已补全',
      skipped: '已跳过',
      failed: '失败',
    };
    const gitea = result.gitea || {};
    const giteaTone = gitea.status === 'created' || gitea.status === 'existing'
      ? 'tag-green'
      : gitea.status === 'failed' ? 'tag-red' : 'tag-muted';
    A.modal.open(`
      <div class="modal-form">
        <div class="modal-form-head">
          <span class="card-icon">${icon('userCheck')}</span>
          <div><h3>实名账号开通结果 · ${esc(result.username)}</h3><p class="muted small">账号已处理完成，请妥善保存初始密码。密码只在本次结果中显示一次。</p></div>
        </div>
        <div class="meta-grid">
          <div><span class="meta-label">实名映射</span><strong>${esc(labels[result.identity_status] || result.identity_status || '—')}</strong></div>
          <div><span class="meta-label">门户账号</span><strong>${esc(labels[result.portal_status] || result.portal_status || '—')}</strong></div>
          <div><span class="meta-label">角色</span><strong>${esc(A.roleLabel(result.role))}</strong></div>
          <div><span class="meta-label">学号 / 班级 / 邮箱</span><strong class="small">${esc(result.student_no || '—')} · ${esc(result.class_name || '未分班')} · ${esc(result.email || '—')}</strong></div>
          <div class="span-2"><span class="meta-label">Gitea 账号</span><span class="tag ${giteaTone}">${esc(labels[gitea.status] || gitea.status || '—')}</span><div class="cell-sub">${esc(gitea.message || '')}</div></div>
        </div>
        ${result.initial_password ? `<div class="readonly-note" style="margin-top:14px">${icon('key')}<span><strong>门户初始密码：</strong><code id="onboard-password">${esc(result.initial_password)}</code><br>首次登录必须修改密码；请通过安全渠道交给本人，不要投屏或写入代码仓库。</span></div>` : `<div class="readonly-note" style="margin-top:14px">${icon('info')}<span>门户账号已存在，本次未重置密码。如需补建 Gitea 账号，请先重置门户密码并提供新的初始密码。</span></div>`}
        <div class="confirm-actions">
          ${result.initial_password ? `<button class="btn btn-ghost" id="onboard-copy" type="button">${icon('copy')}复制初始密码</button>` : ''}
          <button class="btn btn-primary" id="onboard-done" type="button">我已保存，关闭</button>
        </div>
      </div>`, { className: 'modal-md', dismissible: false });
    const copyBtn = document.getElementById('onboard-copy');
    if (copyBtn) {
      copyBtn.addEventListener('click', async () => {
        const ok = await A.copy(result.initial_password);
        A.toast(ok ? '初始密码已复制' : '复制失败，请手动选择密码', ok ? 'ok' : 'error');
      });
    }
    document.getElementById('onboard-done').addEventListener('click', () => A.modal.close(true));
  }

  function openRealAccountOnboardingModal(roles, onboarding, classes, onDone) {
    const giteaReady = !!(onboarding && onboarding.gitea_provisioning_enabled);
    A.modal.open(`
      <form id="real-account-form" class="modal-form" autocomplete="off" novalidate>
        <div class="modal-form-head">
          <span class="card-icon">${icon('userCheck')}</span>
          <div><h3>开通实名账号</h3><p class="muted small">一次建立实名映射、门户账号和可选 Gitea 同名账号；系统自动生成初始密码并强制首次改密。</p></div>
        </div>
        <div class="form-grid-2">
          <div class="form-field"><label for="ra-username">学习账号 / Gitea 用户名 *</label><input id="ra-username" type="text" autocomplete="off" placeholder="例如 2328921001 或 zhangsan"></div>
          <div class="form-field"><label for="ra-role">角色 *</label><select id="ra-role">${roles.map((r) => `<option value="${esc(r.role)}" ${r.role === 'student' ? 'selected' : ''}>${esc(r.label)}</option>`).join('')}</select></div>
        </div>
        <div class="form-grid-2">
          <div class="form-field"><label for="ra-display">真实姓名 *</label><input id="ra-display" type="text" placeholder="例如 张三"></div>
          <div class="form-field"><label for="ra-email">实名邮箱 *</label><input id="ra-email" type="email" placeholder="name@example.edu.cn"></div>
        </div>
        <div class="form-grid-2">
          <div class="form-field"><label for="ra-student-no">学号 <span id="ra-student-required">*</span></label><input id="ra-student-no" type="text" placeholder="学生账号必填，例如 2328921001"></div>
          <div class="form-field"><label for="ra-class">班级归属（用于作业派发）</label><select id="ra-class">${classOptionsHtml(classes, '')}</select><input id="ra-class-new" class="class-new-input" type="text" placeholder="输入新班级名称，例如 计科2302班" hidden></div>
        </div>
        <div class="form-field"><label for="ra-password">指定初始密码（可选）</label><input id="ra-password" type="password" autocomplete="new-password" placeholder="新账号留空自动生成；已有账号补建 Gitea 时请填写"></div>
        <div class="toolbar"><label class="field-inline"><input id="ra-gitea" type="checkbox" ${giteaReady ? 'checked' : 'disabled'}>同时创建 Gitea 同名账号</label><span class="muted small">${giteaReady ? '管理员令牌已配置，将尝试同步创建' : '当前未配置 GITEA_ADMIN_TOKEN，先创建实名映射与门户账号'}</span></div>
        <p class="form-hint">${icon('info')}<span>${esc(PASSWORD_RULE)}。新账号留空会自动生成；已有门户账号若需补建 Gitea，请在这里填写一个新的初始密码。密码仅显示一次，首次登录强制修改。</span></p>
        <div id="ra-error" class="auth-error" role="alert" hidden></div>
        <div class="confirm-actions">
          <button class="btn btn-ghost" type="button" data-modal-close>取消</button>
          <button class="btn btn-primary" id="ra-submit" type="submit">开通账号</button>
        </div>
      </form>`, { className: 'modal-md' });
    const form = document.getElementById('real-account-form');
    const roleEl = document.getElementById('ra-role');
    const classSelect = document.getElementById('ra-class');
    const classNew = document.getElementById('ra-class-new');
    bindClassPicker(classSelect, classNew, '');
    const requiredHint = document.getElementById('ra-student-required');
    const errBox = document.getElementById('ra-error');
    const submit = document.getElementById('ra-submit');
    const syncRequired = () => { requiredHint.hidden = roleEl.value !== 'student'; };
    roleEl.addEventListener('change', syncRequired);
    syncRequired();
    const fail = (msg) => { errBox.hidden = false; errBox.textContent = msg; };
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const value = (id) => (document.getElementById(id).value || '').trim();
      if (roleEl.value === 'student' && classSelect.value === NEW_CLASS_VALUE && !value('ra-class-new')) return fail('请输入新班级名称');
      const payload = {
        username: value('ra-username').toLowerCase(),
        role: roleEl.value,
        display_name: value('ra-display'),
        email: value('ra-email').toLowerCase(),
        student_no: value('ra-student-no'),
        class_name: roleEl.value === 'student' ? pickedClassName(classSelect, classNew) || undefined : undefined,
        initial_password: document.getElementById('ra-password').value || undefined,
        provision_gitea: giteaReady && document.getElementById('ra-gitea').checked,
      };
      if (!payload.username || !payload.display_name || !payload.email) return fail('请填写学习账号、真实姓名和实名邮箱');
      if (payload.role === 'student' && !payload.student_no) return fail('学生账号必须填写学号');
      errBox.hidden = true;
      submit.disabled = true;
      submit.textContent = '正在开通…';
      try {
        const result = await A.api('/api/v1/onboarding/accounts', { method: 'POST', body: payload });
        if (onDone) onDone();
        showOnboardingResult(result);
      } catch (err) {
        fail(err && err.message ? err.message : '开通失败');
        submit.disabled = false;
        submit.textContent = '开通账号';
      }
    });
    setTimeout(() => document.getElementById('ra-username').focus(), 30);
  }

  function openUserCreateModal(roles, classes, onDone) {
    A.modal.open(`
      <form id="user-create-form" class="modal-form" autocomplete="off" novalidate>
        <div class="modal-form-head">
          <span class="card-icon">${icon('userCheck')}</span>
          <div><h3>新建用户</h3><p class="muted small">创建后即可使用用户名与初始密码登录</p></div>
        </div>
        <div class="form-grid-2">
          <div class="form-field">
            <label for="nu-username">用户名 *</label>
            <input id="nu-username" type="text" autocomplete="off" placeholder="2~32 位小写字母 / 数字 / . _ -" required>
          </div>
          <div class="form-field">
            <label for="nu-role">角色 *</label>
            <select id="nu-role">${roles.map((r) => `<option value="${esc(r.role)}" ${r.role === 'student' ? 'selected' : ''}>${esc(r.label)}</option>`).join('')}</select>
          </div>
        </div>
        <div class="form-grid-2">
          <div class="form-field"><label for="nu-display">显示姓名</label><input id="nu-display" type="text" placeholder="例如 张三"></div>
          <div class="form-field"><label for="nu-email">邮箱</label><input id="nu-email" type="email" placeholder="name@example.edu.cn"></div>
        </div>
        <div class="form-grid-2">
          <div class="form-field"><label for="nu-account">关联学生账号</label><input id="nu-account" type="text" placeholder="学生默认与用户名一致"></div>
          <div class="form-field"><label for="nu-student-no">学号</label><input id="nu-student-no" type="text" placeholder="例如 2328921001"></div>
        </div>
        <div class="form-field"><label for="nu-class">班级归属（用于作业派发）</label><select id="nu-class">${classOptionsHtml(classes, '')}</select><input id="nu-class-new" class="class-new-input" type="text" placeholder="输入新班级名称，例如 计科2302班" hidden></div>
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
    const classSelect = document.getElementById('nu-class');
    const classNew = document.getElementById('nu-class-new');
    bindClassPicker(classSelect, classNew, '');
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
      if (classSelect.value === NEW_CLASS_VALUE && !value('nu-class-new')) return fail('请输入新班级名称');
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
            class_name: document.getElementById('nu-role').value === 'student' ? pickedClassName(classSelect, classNew) || undefined : undefined,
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

  function openUserEditModal(user, roles, classes, selfName, onDone) {
    const isSelf = user.username === selfName;
    A.modal.open(`
      <form id="user-edit-form" class="modal-form" autocomplete="off" novalidate>
        <div class="modal-form-head">
          <span class="card-icon">${icon('edit')}</span>
          <div><h3>编辑用户 · ${esc(user.username)}</h3><p class="muted small">变更角色后该用户需重新登录${isSelf ? '（当前登录账号不可修改自己的角色）' : ''}</p></div>
        </div>
        <div class="form-grid-2">
          <div class="form-field"><label for="eu-display">显示姓名</label><input id="eu-display" type="text" value="${esc(user.display_name || '')}"></div>
          <div class="form-field">
            <label for="eu-role">角色</label>
            <select id="eu-role" ${isSelf ? 'disabled' : ''}>
              ${roles.map((r) => `<option value="${esc(r.role)}" ${r.role === user.role ? 'selected' : ''}>${esc(r.label)}</option>`).join('')}
            </select>
          </div>
        </div>
        <div class="form-grid-2">
          <div class="form-field"><label for="eu-email">邮箱</label><input id="eu-email" type="email" value="${esc(user.email || '')}" placeholder="name@example.edu.cn"></div>
          <div class="form-field"><label for="eu-student-no">学号</label><input id="eu-student-no" type="text" value="${esc(user.student_no || '')}" placeholder="例如 2328921001"></div>
        </div>
        <div class="form-grid-2">
          <div class="form-field">
            <label for="eu-account">关联学生账号</label>
            <input id="eu-account" type="text" value="${esc(user.account || '')}" placeholder="学生登录后看到的账号名">
          </div>
          <div class="form-field">
            <label for="eu-class">班级归属（用于作业派发）</label>
            <select id="eu-class">${classOptionsHtml(classes, user.class_name || '')}</select>
            <input id="eu-class-new" class="class-new-input" type="text" placeholder="输入新班级名称，例如 计科2302班" hidden>
          </div>
        </div>
        <span class="field-hint">${icon('info')}<span>学生只能查看该账号名下的学习记录、仓库与测评；班级留空时归入“未分班”。</span></span>
        <div id="eu-error" class="auth-error" role="alert" hidden></div>
        <div class="confirm-actions">
          <button class="btn btn-ghost" type="button" data-modal-close>取消</button>
          <button class="btn btn-primary" id="eu-submit" type="submit">保存修改</button>
        </div>
      </form>`, { className: 'modal-md' });
    const form = document.getElementById('user-edit-form');
    const errBox = document.getElementById('eu-error');
    const submit = document.getElementById('eu-submit');
    const classSelect = document.getElementById('eu-class');
    const classNew = document.getElementById('eu-class-new');
    bindClassPicker(classSelect, classNew, user.class_name || '');
    const fail = (msg) => { errBox.hidden = false; errBox.textContent = msg; };
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const value = (id) => (document.getElementById(id).value || '').trim();
      if (classSelect.value === NEW_CLASS_VALUE && !value('eu-class-new')) return fail('请输入新班级名称');
      const patch = {
        display_name: value('eu-display') || null,
        email: value('eu-email') || null,
        student_no: value('eu-student-no') || null,
        account: value('eu-account') || null,
        class_name: pickedClassName(classSelect, classNew) || null,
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
          <div><h3>重置密码 · ${esc(user.username)}</h3><p class="muted small">重置后该用户需使用新密码重新登录${isSelf ? '（这正是当前登录账号，重置后需要重新登录）' : ''}</p></div>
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

  const PERM_LABELS = {
    '查看学习信号（学生仅本人）': '查看学习记录（学生仅本人）',
    '查看事件流（学生仅本人）': '查看学习明细（学生仅本人）',
    '查看仓库与 CI（学生仅参与仓库）': '查看代码与作业（学生仅参与仓库）',
    '查看运维与监控摘要': '查看系统运行状态',
    '查看安全审计日志': '查看操作日志',
  };
  function permLabel(label) { return PERM_LABELS[label] || label; }

  function permissionMatrixTable(roles, catalog) {
    return `<div class="table-wrap">
      <table class="data-table matrix-table">
        <thead><tr><th>功能</th>${roles.map((r) => `<th class="center">${roleBadge(r.role)}</th>`).join('')}</tr></thead>
        <tbody>
          ${Object.entries(catalog).map(([perm, label]) => `<tr>
            <td>${esc(permLabel(label))}</td>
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
      const classes = data.classes || [];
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
            title: '用户列表',
            desc: '分配角色、重置密码或停用账号；停用或变更角色后该用户需重新登录',
            iconName: 'settings',
            right: `<div class="row-actions"><button class="btn btn-soft btn-sm" id="user-onboard" type="button">${icon('userCheck')}实名开通</button><button class="btn btn-primary btn-sm" id="user-new" type="button">${icon('plus')}新建用户</button></div>`,
          })}
          <div class="toolbar user-toolbar">
            <div class="search-box">
              ${icon('search')}
              <input id="user-search" type="search" placeholder="搜索用户名 / 姓名 / 学号 / 学生账号 / 邮箱" value="${esc(query)}">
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
              <thead><tr><th>用户</th><th>角色</th><th>学生账号 / 学号</th><th>联系方式</th><th>状态</th><th>最近登录</th><th class="col-actions">操作</th></tr></thead>
              <tbody id="user-rows"></tbody>
            </table>
          </div>
        </section>

        <section class="card">
          ${cardHead({ title: '角色与权限说明', desc: '每种角色可以使用的功能一览', iconName: 'shield' })}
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
          return [u.username, u.display_name, u.student_no, u.class_name, u.account, u.email, u.role_label].join(' ').toLowerCase().includes(q);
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
            ? `<span class="tag tag-muted" title="统一身份认证${u.gitea_login ? `：${esc(u.gitea_login)}` : ''}">统一认证登录</span>`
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
            <td>${u.account ? `<span class="mono">${esc(u.account)}</span>` : '<span class="muted">—</span>'}${u.student_no ? `<div class="cell-sub">学号 ${esc(u.student_no)}</div>` : ''}${u.role === 'student' ? `<div class="cell-sub">${esc(u.class_name || '未分班')}</div>` : ''}</td>
            <td class="small">${u.email ? esc(u.email) : '<span class="muted">未填写</span>'}<div class="cell-sub">记录 ${A.fmtNum(u.signals)} · 测评 ${A.fmtNum(u.assessments)}</div></td>
            <td>${u.active ? '<span class="status-dot is-on"><i></i>已启用</span>' : '<span class="status-dot is-off"><i></i>已停用</span>'}${u.must_change_password ? ' <span class="tag tag-blue">待首次改密</span>' : ''}</td>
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

      root.querySelector('#user-onboard').addEventListener('click', () => openRealAccountOnboardingModal(roles, data.onboarding || {}, classes, reload));
      root.querySelector('#user-new').addEventListener('click', () => openUserCreateModal(roles, classes, reload));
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
          openUserEditModal(user, roles, classes, selfName, reload);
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
    ['auth', '登录与退出'],
    ['user', '账号管理'],
    ['assignment', '作业派发'],
    ['assessment', '测评记录'],
    ['exam', '在线考试'],
    ['audit', '日志查看'],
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
        root.innerHTML = `<section class="card">${errorCard(err && err.message ? err.message : '操作日志加载失败')}</section>`;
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
          ${miniStat('成功操作', A.fmtNum(okCount), 'green', '登录与操作成功')}
          ${miniStat('失败 / 锁定', A.fmtNum(badCount), badCount ? 'red' : 'teal', '登录失败或无权操作')}
          ${miniStat('涉及操作者', A.fmtNum(actors), 'violet', latest ? `最近 ${A.fmtTime(latest)}` : '暂无记录')}
        </section>

        <section class="card">
          ${cardHead({
            title: '操作日志',
            desc: '记录登录、退出、改密、账号管理、测评与考试等关键操作，仅新增、不可修改',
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
          </div>` : emptyState('fileText', '没有符合条件的操作记录', hasFilter ? '尝试清空筛选条件或调整动作 / 结果 / 操作者。' : '当前暂无操作记录，登录或管理操作后会自动记录。')}
          <p class="hint-small" style="margin-top:12px">${icon('shield')} 操作日志仅新增、不提供修改或删除功能；管理员的操作同样会被记录。</p>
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
            eyebrow: `操作记录 #${it.seq}`,
            title: `${it.action_label || it.action} · ${it.actor || '匿名'}`,
            metaHtml: `<div class="audit-drawer-meta">
              <div><span class="meta-label">发生时间</span><strong>${esc(A.fmtFull(it.occurred_at))}</strong></div>
              <div><span class="meta-label">操作者</span><strong>${esc(it.actor || '匿名')}</strong> ${it.role ? roleBadge(it.role) : ''}</div>
              <div><span class="meta-label">动作</span><strong>${esc(it.action_label || it.action)}</strong></div>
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
