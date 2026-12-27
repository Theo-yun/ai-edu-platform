/* AI_EDU 学习平台门户：登录与会话、角色导航、页面路由、面包屑、主题、快捷搜索、自动刷新 */
(() => {
  'use strict';

  const A = window.AIEDU;
  const esc = A.esc;
  const icon = A.icon;

  const TOP = { label: '首页', href: '#/overview' };
  const ROUTES = {
    overview: { label: '首页', group: '首页', icon: 'overview', title: '首页', subtitle: '学习情况与最新动态一览' },
    signals: { label: '学习记录', group: '学习', icon: 'activity', allowedRoles: ['student', 'teacher'], title: '学习记录', subtitle: '代码提交、自动检查等学习活动记录' },
    accounts: { label: '学生账号', group: '学习', icon: 'users', permission: 'accounts.read.all', allowedRoles: ['teacher'], title: '学生账号', subtitle: '学生名单与学习情况汇总', parent: TOP },
    repos: { label: '代码与作业', group: '学习', icon: 'repo', allowedRoles: ['student', 'teacher'], title: '代码与作业', subtitle: '代码仓库、自动检查与提交记录', parent: TOP },
    assessments: { label: '测评结果', group: '学习', icon: 'shield', allowedRoles: ['student', 'teacher'], title: '测评结果', subtitle: '查看作业测评结果与复核状态', parent: TOP },
    exam: { label: '在线考试', group: '学习', icon: 'exam', allowedRoles: ['student'], title: '在线考试', subtitle: '在线答题并即时查看成绩', parent: TOP },
    ops: { label: '系统状态', group: '管理', icon: 'server', permission: 'ops.read', allowedRoles: ['admin'], title: '系统状态', subtitle: '服务运行状态、告警与运维信息', parent: TOP },
    users: { label: '用户管理', group: '管理', icon: 'settings', permission: 'users.manage', allowedRoles: ['admin'], title: '用户管理', subtitle: '账号、角色与权限管理', parent: TOP },
    audit: { label: '操作日志', group: '管理', icon: 'fileText', permission: 'audit.read', allowedRoles: ['admin'], title: '操作日志', subtitle: '登录与关键操作记录', parent: TOP },
    examManage: { label: '考试管理', group: '管理', icon: 'exam', permission: 'exams.manage', allowedRoles: ['teacher', 'admin'], title: '考试管理', subtitle: '发布考试、编排题目与查看成绩分析', parent: TOP },
    repo: { label: '仓库详情', hidden: true, allowedRoles: ['student', 'teacher'], icon: 'repo', title: '仓库详情', subtitle: '查看仓库的检查结果、贡献者与最近提交', parent: { label: '代码与作业', href: '#/repos' } },
    account: { label: '学生详情', hidden: true, allowedRoles: ['teacher'], icon: 'user', title: '学生详情', subtitle: '查看学生信息、学习记录与测评结果', parent: { label: '学生账号', href: '#/accounts' } },
  };
  const GROUP_ORDER = ['首页', '学习', '管理'];
  const REFRESH_PAUSE = ['exam', 'assessments', 'repo', 'account', 'users', 'audit'];

  function routeAllowed(route, user = A.state.user) {
    if (!route) return false;
    // 系统管理员可查看全部页面（权限仍按 permission 校验，管理员拥有全部权限）
    const isAdmin = !!(user && user.role === 'admin');
    if (route.allowedRoles && !isAdmin && (!user || !route.allowedRoles.includes(user.role))) return false;
    if (route.permission && !A.can(route.permission)) return false;
    return true;
  }

  let activeCleanup = null;
  let renderSeq = 0;
  let autoTimer = null;
  let appStarted = false;

  function isEditing() {
    const el = document.activeElement;
    return !!(el && ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName));
  }

  function nowLabel() {
    const d = new Date();
    const p = (n) => String(n).padStart(2, '0');
    return `更新于 ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
  }

  // ---------- 登录页 ----------
  function authError(message, tone = 'error') {
    const box = document.getElementById('auth-error');
    if (!box) return;
    if (!message) {
      box.hidden = true;
      box.textContent = '';
      return;
    }
    box.hidden = false;
    box.textContent = message;
    box.className = `auth-error ${tone === 'info' ? 'is-info' : ''}`;
  }

  function showAuth({ message = '', tone = message ? 'info' : 'error' } = {}) {
    const screen = document.getElementById('auth-screen');
    const app = document.getElementById('app');
    if (!screen || !app) return;
    app.hidden = true;
    screen.hidden = false;
    document.title = '登录 · AI_EDU 学习平台';
    const cfg = A.state.authConfig || {};
    const localEnabled = cfg.local_login_enabled !== false;
    const oauthEnabled = !!cfg.gitea_oauth_enabled;
    const form = document.getElementById('auth-form');
    const divider = document.getElementById('auth-divider');
    const giteaBtn = document.getElementById('auth-gitea');
    const hint = document.getElementById('auth-hint');
    if (form) form.hidden = !localEnabled;
    if (divider) divider.hidden = !(localEnabled && oauthEnabled);
    if (giteaBtn) giteaBtn.hidden = !oauthEnabled;
    const ttl = document.getElementById('auth-ttl');
    if (ttl) ttl.textContent = String(cfg.session_ttl_hours || 8);
    if (hint) {
      hint.textContent = localEnabled
        ? (cfg.password_policy ? `口令策略：${cfg.password_policy}` : '')
        : '账号密码登录已关闭，请使用统一身份认证登录。';
    }
    authError(message, tone);
    setTimeout(() => {
      const target = localEnabled ? document.getElementById('auth-username') : giteaBtn;
      if (target && typeof target.focus === 'function') target.focus();
    }, 30);
  }

  function enterApp() {
    const screen = document.getElementById('auth-screen');
    const app = document.getElementById('app');
    if (screen) screen.hidden = true;
    if (app) app.hidden = false;
    renderUserPanel();
    renderNav();
    setAutoRefresh(false);
    if (!location.hash) history.replaceState(null, '', '#/overview');
    appStarted = true;
    renderRoute();
  }

  async function submitLogin(event) {
    if (event) event.preventDefault();
    const form = document.getElementById('auth-form');
    const btn = document.getElementById('auth-submit');
    const usernameEl = document.getElementById('auth-username');
    const passwordEl = document.getElementById('auth-password');
    const username = (usernameEl.value || '').trim();
    const password = passwordEl.value || '';
    if (!username || !password) {
      authError('请输入用户名和密码');
      (username ? passwordEl : usernameEl).focus();
      return;
    }
    authError('');
    if (btn) { btn.disabled = true; btn.textContent = '正在登录…'; }
    try {
      const data = await A.api('/api/v1/auth/login', {
        method: 'POST',
        body: { username, password },
        skipAuthHandler: true,
      });
      A.setSession(data);
      if (form) form.reset();
      if (data.user && data.user.must_change_password) {
        authError('首次登录必须先修改初始密码');
        openPasswordModal({
          force: true,
          onSuccess: () => {
            enterApp();
            A.toast(`欢迎，${data.user.display_name || data.user.username}`);
          },
        });
        return;
      }
      enterApp();
      A.toast(`欢迎，${(data.user && (data.user.display_name || data.user.username)) || username}`);
    } catch (err) {
      authError(err && err.message ? err.message : '登录失败，请重试');
      if (passwordEl) { passwordEl.value = ''; passwordEl.focus(); }
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = '登录'; }
    }
  }

  async function doLogout() {
    const user = A.state.user;
    const label = user ? `${user.display_name || user.username}（${A.roleLabel(user.role)}）` : '';
    const ok = await A.confirm({
      title: '退出登录',
      message: `确定退出当前账号 ${label} 吗？`,
      okText: '退出登录',
      danger: true,
    });
    if (!ok) return;
    try {
      await A.api('/api/v1/auth/logout', { method: 'POST', skipAuthHandler: true });
    } catch (e) { /* 会话已失效时仍继续清理本地状态 */ }
    A.clearExamDrafts(user);
    A.clearSession();
    closeSidebar();
    if (A.drawer.isOpen()) A.drawer.close();
    clearInterval(autoTimer);
    autoTimer = null;
    showAuth({ message: '已安全退出，请重新登录' });
  }

  function openPasswordModal({ force = false, onSuccess = null } = {}) {
    const user = A.state.user;
    if (!user) return;
    if (user.auth_source !== 'local') {
      A.modal.open(`
        <div class="confirm-box">
          <div class="confirm-icon">${icon('lock')}</div>
          <h3>修改密码</h3>
          <p>当前账号通过统一身份认证登录，请在统一认证平台修改密码。</p>
          <div class="confirm-actions"><button class="btn btn-primary" type="button" data-modal-close>知道了</button></div>
        </div>`, { className: 'modal-sm' });
      return;
    }
    A.modal.open(`
      <form id="pwd-form" class="modal-form" autocomplete="off" novalidate>
        <div class="modal-form-head">
          <span class="card-icon">${icon('key')}</span>
          <div><h3>${force ? '首次登录必须修改密码' : '修改密码'}</h3><p class="muted small">${force ? '修改初始密码后才能进入平台；其他设备上的会话会立即失效' : '修改后其他设备上的会话会立即失效'}</p></div>
        </div>
        <input type="text" name="username" value="${esc(user.username)}" autocomplete="username" readonly hidden>
        <div class="form-field">
          <label for="pwd-current">当前密码</label>
          <input id="pwd-current" type="password" autocomplete="current-password" placeholder="输入当前密码" required>
        </div>
        <div class="form-field">
          <label for="pwd-new">新密码</label>
          <input id="pwd-new" type="password" autocomplete="new-password" placeholder="至少 10 位，含大小写/数字/符号中三类" required>
        </div>
        <div class="form-field">
          <label for="pwd-confirm">确认新密码</label>
          <input id="pwd-confirm" type="password" autocomplete="new-password" placeholder="再次输入新密码" required>
        </div>
        <div id="pwd-error" class="auth-error" hidden></div>
        <div class="confirm-actions">
          ${force ? '' : '<button class="btn btn-ghost" type="button" data-modal-close>取消</button>'}
          <button class="btn btn-primary" type="submit" id="pwd-submit">确认修改</button>
        </div>
      </form>`, { className: 'modal-sm', dismissible: !force });
    const form = document.getElementById('pwd-form');
    const errBox = document.getElementById('pwd-error');
    const submit = document.getElementById('pwd-submit');
    const fail = (msg) => { errBox.hidden = false; errBox.textContent = msg; };
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const current = document.getElementById('pwd-current').value;
      const next = document.getElementById('pwd-new').value;
      const confirm = document.getElementById('pwd-confirm').value;
      if (!current || !next) return fail('请填写当前密码与新密码');
      if (next !== confirm) return fail('两次输入的新密码不一致');
      errBox.hidden = true;
      submit.disabled = true;
      submit.textContent = '正在修改…';
      try {
        await A.api('/api/v1/auth/password', { method: 'POST', body: { current_password: current, new_password: next } });
        if (A.state.user) A.state.user.must_change_password = false;
        A.modal.close(true);
        A.toast('密码已修改，其他设备的会话已失效');
        if (typeof onSuccess === 'function') onSuccess();
      } catch (err) {
        fail(err && err.message ? err.message : '修改失败');
      } finally {
        submit.disabled = false;
        submit.textContent = '确认修改';
      }
    });
    setTimeout(() => document.getElementById('pwd-current').focus(), 30);
  }

  function renderUserPanel() {
    const panel = document.getElementById('sidebar-user');
    const user = A.state.user;
    if (!panel || !user) return;
    panel.hidden = false;
    const name = user.display_name || user.username;
    const avatarEl = document.getElementById('sidebar-avatar');
    avatarEl.textContent = String(name || '?').trim().slice(0, 1).toUpperCase() || '?';
    avatarEl.className = `sidebar-avatar role-${user.role}`;
    document.getElementById('sidebar-username').textContent = name;
    const roleBits = [A.roleLabel(user.role)];
    if (user.role === 'student' && user.account) roleBits.push(user.account);
    if (!user.active) roleBits.push('已停用');
    const roleEl = document.getElementById('sidebar-role');
    roleEl.textContent = roleBits.join(' · ');
    roleEl.className = `role-tag role-${user.role}`;
    document.getElementById('sidebar-password').innerHTML = icon('key');
    document.getElementById('sidebar-logout').innerHTML = icon('logout');
  }

  // ---------- 导航 ----------
  function renderNav() {
    const nav = document.getElementById('nav');
    nav.innerHTML = GROUP_ORDER.map((group) => {
      const items = Object.entries(ROUTES).filter(([, r]) => !r.hidden && r.group === group && routeAllowed(r));
      if (!items.length) return '';
      return `<div class="nav-group">
        <div class="nav-group-label">${esc(group)}</div>
        ${items.map(([id, r]) => `<a class="nav-item" data-route="${id}" href="#/${id}">${icon(r.icon)}<span>${esc(r.label)}</span></a>`).join('')}
      </div>`;
    }).join('');
    nav.querySelectorAll('.nav-item').forEach((el) => {
      el.addEventListener('click', closeSidebar);
    });
  }

  function openSidebar() {
    document.getElementById('sidebar').classList.add('open');
    document.getElementById('sidebar-scrim').classList.add('show');
    const btn = document.getElementById('menu-btn');
    if (btn) btn.setAttribute('aria-expanded', 'true');
    const first = document.querySelector('#nav .nav-item');
    if (first) first.focus({ preventScroll: true });
  }

  function closeSidebar({ restoreFocus = false } = {}) {
    document.getElementById('sidebar').classList.remove('open');
    document.getElementById('sidebar-scrim').classList.remove('show');
    const btn = document.getElementById('menu-btn');
    if (btn) {
      btn.setAttribute('aria-expanded', 'false');
      if (restoreFocus) btn.focus({ preventScroll: true });
    }
  }

  // ---------- 顶栏标题 / 面包屑 ----------
  function routeParent(id, meta) {
    if (id === 'account' && !A.can('accounts.read.all')) return { label: '首页', href: '#/overview' };
    return meta.parent || null;
  }

  function defaultCrumbs(id, meta, rest) {
    const list = [];
    if (id === 'overview') return list;
    if (id === 'repo') {
      list.push({ label: '代码与作业', href: '#/repos' });
      list.push({ label: rest.length >= 2 ? `${rest[0]}/${rest[1]}` : '仓库详情' });
      return list;
    }
    if (id === 'account') {
      const parent = routeParent(id, meta);
      list.push({ ...parent });
      list.push({ label: rest[0] || '账号详情' });
      return list;
    }
    const parent = routeParent(id, meta);
    if (parent) list.push({ ...parent });
    list.push({ label: meta.label });
    return list;
  }

  function crumbsHtml(crumbs) {
    if (!crumbs || !crumbs.length) return '';
    return crumbs.map((crumb, i) => {
      const last = i === crumbs.length - 1;
      const node = crumb.href && !last
        ? `<a href="${esc(crumb.href)}">${esc(crumb.label)}</a>`
        : `<span class="${last ? 'is-current' : ''}"${last ? ' aria-current="page"' : ''}>${esc(crumb.label)}</span>`;
      return node + (last ? '' : `<span class="crumb-sep">${icon('chevronRight')}</span>`);
    }).join('');
  }

  A.setHeader = ({ title, subtitle, crumb } = {}) => {
    const header = A.state.header || (A.state.header = {});
    if (title !== undefined && title !== null) header.title = title;
    if (subtitle !== undefined && subtitle !== null) header.subtitle = subtitle;
    if (crumb !== undefined) header.crumb = crumb;
    const titleEl = document.getElementById('page-title');
    const subEl = document.getElementById('page-subtitle');
    const crumbEl = document.getElementById('breadcrumb');
    if (titleEl) titleEl.textContent = header.title || '';
    if (subEl) subEl.textContent = header.subtitle || '';
    if (crumbEl) crumbEl.innerHTML = crumbsHtml(header.crumb || []);
    document.title = `${header.title || '首页'} · AI_EDU 学习平台`;
  };

  function renderHeader(id, meta, rest) {
    const backBtn = document.getElementById('back-btn');
    const parent = routeParent(id, meta);
    if (backBtn) {
      if (parent) {
        backBtn.hidden = false;
        backBtn.href = parent.href;
        backBtn.title = `返回${parent.label}`;
        backBtn.setAttribute('aria-label', `返回${parent.label}`);
      } else {
        backBtn.hidden = true;
      }
    }
    A.setHeader({ title: meta.title, subtitle: meta.subtitle, crumb: defaultCrumbs(id, meta, rest) });
  }

  // ---------- 主题 ----------
  function applyTheme(theme) {
    A.state.theme = theme === 'dark' ? 'dark' : 'light';
    document.documentElement.dataset.theme = A.state.theme;
    try { localStorage.setItem('ai_edu_theme', A.state.theme); } catch (e) { /* ignore */ }
    const btn = document.getElementById('theme-btn');
    if (btn) {
      btn.innerHTML = icon(A.state.theme === 'dark' ? 'sun' : 'moon');
      btn.title = A.state.theme === 'dark' ? '切换到浅色主题' : '切换到深色主题';
      btn.setAttribute('aria-label', btn.title);
    }
  }

  function toggleTheme() {
    applyTheme(A.state.theme === 'dark' ? 'light' : 'dark');
    A.toast(A.state.theme === 'dark' ? '已切换到深色主题' : '已切换到浅色主题', 'info');
  }

  function initTheme() {
    let saved = 'light';
    try { saved = localStorage.getItem('ai_edu_theme') || 'light'; } catch (e) { /* ignore */ }
    try {
      const q = new URLSearchParams(location.search).get('theme');
      if (q === 'dark' || q === 'light') saved = q;
    } catch (e) { /* ignore */ }
    applyTheme(saved);
  }

  // ---------- 路由渲染 ----------
  function currentId() {
    const raw = A.parseRoute().id;
    return ROUTES[raw] ? raw : 'overview';
  }

  function renderNoAccess(view, meta, updated) {
    const user = A.state.user || {};
    view.innerHTML = `<div class="card"><div class="no-access">
      <span class="no-access-ico">${icon('lock')}</span>
      <h3>当前账号无法查看「${esc(meta.label)}」</h3>
      <p>当前登录身份为 <strong>${esc(A.roleLabel(user.role) || '未知')}</strong>，该页面未对当前身份开放。如需使用请联系管理员调整账号。</p>
      <div class="error-actions"><a class="btn btn-primary" href="#/overview">返回首页</a></div>
    </div></div>`;
    if (updated) updated.textContent = '无权限';
  }

  async function renderRoute({ preserveScroll = false } = {}) {
    if (!A.state.user) return false;
    const { id: rawId, rest, params } = A.parseRoute();
    let id = ROUTES[rawId] ? rawId : 'overview';
    if (!ROUTES[rawId] || !routeAllowed(ROUTES[rawId])) {
      id = 'overview';
      history.replaceState(null, '', '#/overview');
    }
    const meta = ROUTES[id];
    if (typeof activeCleanup === 'function') {
      try { activeCleanup(); } catch (e) { /* ignore cleanup errors */ }
      activeCleanup = null;
    }
    if (A.drawer.isOpen()) A.drawer.close();
    renderSeq += 1;
    const seq = renderSeq;
    const view = document.getElementById('view');
    const scrollY = window.scrollY;
    renderHeader(id, meta, rest);
    document.querySelectorAll('.nav-item').forEach((el) => {
      const active = el.dataset.route === id;
      el.classList.toggle('active', active);
      if (active) el.setAttribute('aria-current', 'page');
      else el.removeAttribute('aria-current');
    });
    const updated = document.getElementById('updated-at');
    if (meta.permission && !A.can(meta.permission)) {
      renderNoAccess(view, meta, updated);
      return false;
    }
    if (updated) updated.textContent = '加载中…';
    view.innerHTML = A.skeleton(id === 'repo' || id === 'account' ? 2 : 3);
    if (!preserveScroll) window.scrollTo(0, 0);
    const ctx = {
      stale: () => renderSeq !== seq || currentId() !== id,
      params,
      rest,
      route: id,
    };
    try {
      const cleanup = await A.views[id].render(view, ctx);
      if (ctx.stale()) {
        if (typeof cleanup === 'function') cleanup();
        return false;
      }
      if (typeof cleanup === 'function') activeCleanup = cleanup;
      if (updated) updated.textContent = nowLabel();
      if (preserveScroll) window.scrollTo(0, scrollY);
      return true;
    } catch (err) {
      if (ctx.stale()) return false;
      if (err && err.status === 401) return false;
      console.error(err);
      const forbidden = err && err.status === 403;
      view.innerHTML = `<div class="card"><div class="error-box"><strong>${forbidden ? '无权访问：' : '页面加载失败：'}</strong>${esc(err && err.message ? err.message : String(err))}</div><div class="error-actions"><button class="btn btn-primary" id="retry-btn" type="button">重新加载</button><a class="btn btn-ghost" href="#/overview">返回总览</a></div></div>`;
      const retry = view.querySelector('#retry-btn');
      if (retry) retry.addEventListener('click', () => renderRoute());
      if (updated) updated.textContent = forbidden ? '无权限' : '加载失败';
      return false;
    }
  }

  // ---------- 自动刷新 ----------
  function setAutoRefresh(on) {
    A.state.autoRefresh = !!on;
    clearInterval(autoTimer);
    autoTimer = null;
    const btn = document.getElementById('auto-btn');
    if (btn) {
      btn.classList.toggle('active', A.state.autoRefresh);
      btn.innerHTML = `${icon('clock')}<span>自动刷新 ${A.state.autoRefresh ? '15s' : '关'}</span>`;
      btn.title = A.state.autoRefresh ? '每 15 秒自动刷新（答题、测评与详情页暂停）' : '开启每 15 秒自动刷新';
    }
    if (A.state.autoRefresh) {
      autoTimer = setInterval(() => {
        if (!A.state.user || document.visibilityState !== 'visible') return;
        if (A.drawer.isOpen() || A.modal.isOpen() || isEditing()) return;
        if (REFRESH_PAUSE.includes(currentId())) return;
        renderRoute({ preserveScroll: true });
      }, 15000);
    }
  }

  // ---------- 命令面板 ----------
  const palette = {
    items: [],
    filtered: [],
    index: 0,
    build() {
      const pages = Object.entries(ROUTES)
        .filter(([, r]) => !r.hidden && routeAllowed(r))
        .map(([id, r]) => ({
          label: r.label, hint: r.subtitle, ico: r.icon, kind: '页面',
          run: () => { location.hash = `#/${id}`; },
        }));
      const actions = [
        { label: '刷新当前页面数据', hint: '重新加载页面内容', ico: 'refresh', kind: '操作', run: async () => { A.state.overview = null; const ok = await renderRoute({ preserveScroll: true }); A.toast(ok ? '数据已刷新' : '刷新失败，请检查网络或权限', ok ? 'ok' : 'error'); } },
        { label: A.state.theme === 'dark' ? '切换到浅色主题' : '切换到深色主题', hint: '界面外观', ico: A.state.theme === 'dark' ? 'sun' : 'moon', kind: '操作', run: toggleTheme },
        { label: '打开代码托管', hint: '代码仓库与提交', ico: 'external', kind: '链接', run: () => window.open('/', '_blank', 'noopener') },
      ];
      if (A.state.user && A.state.user.role === 'admin' && A.can('ops.read')) {
        actions.push(
          { label: '打开监控图表', hint: '运行监控大盘', ico: 'external', kind: '链接', run: () => window.open('/monitor/', '_blank', 'noopener') },
        );
      }
      if (A.state.user && A.state.user.auth_source === 'local') {
        actions.push({ label: '修改我的密码', hint: '账号安全', ico: 'key', kind: '操作', run: openPasswordModal });
      }
      actions.push({ label: '退出登录', hint: '结束当前会话', ico: 'logout', kind: '操作', run: doLogout });
      return [...pages, ...actions];
    },
    paint() {
      const list = document.getElementById('palette-list');
      const count = document.getElementById('palette-count');
      if (!list) return;
      if (count) count.textContent = String(this.filtered.length);
      if (!this.filtered.length) {
        list.innerHTML = '<div class="palette-empty">没有匹配的页面或操作</div>';
        return;
      }
      list.innerHTML = this.filtered.map((item, i) => `
        <button type="button" class="palette-item ${i === this.index ? 'selected' : ''}" data-i="${i}">
          <span class="palette-ico">${icon(item.ico)}</span>
          <span class="palette-text"><strong>${esc(item.label)}</strong><small>${esc(item.hint || '')}</small></span>
          <span class="palette-kind">${esc(item.kind)}</span>
        </button>`).join('');
      list.querySelectorAll('.palette-item').forEach((el) => {
        el.addEventListener('mousemove', () => {
          const i = Number(el.dataset.i);
          if (i !== this.index) { this.index = i; this.paint(); }
        });
        el.addEventListener('click', () => this.execute(i));
      });
      const sel = list.querySelector('.palette-item.selected');
      if (sel && sel.scrollIntoView) sel.scrollIntoView({ block: 'nearest' });
    },
    filter(query) {
      const q = (query || '').trim().toLowerCase();
      this.filtered = q ? this.items.filter((it) => `${it.label} ${it.hint || ''} ${it.kind}`.toLowerCase().includes(q)) : this.items.slice();
      this.index = 0;
      this.paint();
    },
    execute(i) {
      const item = this.filtered[i];
      if (!item) return;
      A.modal.close();
      item.run();
    },
    open() {
      this.items = this.build();
      this.filtered = this.items.slice();
      this.index = 0;
      A.modal.open(`
        <div class="palette">
          <div class="palette-search">
            ${icon('search')}
            <input id="palette-input" type="text" placeholder="搜索页面或操作…" autocomplete="off" spellcheck="false">
            <kbd>Esc</kbd>
          </div>
          <div class="palette-list" id="palette-list"></div>
          <div class="palette-foot"><span><kbd>↑</kbd><kbd>↓</kbd> 选择</span><span><kbd>Enter</kbd> 打开</span><span>共 <b id="palette-count">0</b> 项</span></div>
        </div>`, { className: 'modal-palette', ariaLabel: '搜索页面或操作' });
      const input = document.getElementById('palette-input');
      this.paint();
      input.addEventListener('input', () => this.filter(input.value));
      input.addEventListener('keydown', (e) => {
        if (e.key === 'ArrowDown') {
          e.preventDefault();
          if (!this.filtered.length) return;
          this.index = (this.index + 1) % this.filtered.length;
          this.paint();
        } else if (e.key === 'ArrowUp') {
          e.preventDefault();
          if (!this.filtered.length) return;
          this.index = (this.index - 1 + this.filtered.length) % this.filtered.length;
          this.paint();
        } else if (e.key === 'Enter') {
          e.preventDefault();
          this.execute(this.index);
        }
      });
      setTimeout(() => input.focus(), 20);
    },
  };

  // ---------- 启动 ----------
  async function init() {
    A.state.theme = 'light';
    initTheme();

    document.getElementById('auth-form').addEventListener('submit', submitLogin);
    document.getElementById('auth-eye').addEventListener('click', () => {
      const pwd = document.getElementById('auth-password');
      const show = pwd.type === 'password';
      pwd.type = show ? 'text' : 'password';
      document.getElementById('auth-eye').textContent = show ? '隐藏' : '显示';
      document.getElementById('auth-eye').setAttribute('aria-label', show ? '隐藏密码' : '显示密码');
      pwd.focus();
    });
    document.getElementById('auth-theme-btn').addEventListener('click', toggleTheme);

    const refreshBtn = document.getElementById('refresh-btn');
    refreshBtn.innerHTML = `${icon('refresh')}<span class="hide-sm">刷新</span>`;
    refreshBtn.addEventListener('click', async () => {
      if (refreshBtn.classList.contains('spinning')) return;
      refreshBtn.classList.add('spinning');
      A.state.overview = null;
      const ok = await renderRoute({ preserveScroll: true });
      refreshBtn.classList.remove('spinning');
      A.toast(ok ? '数据已刷新' : '刷新失败，请检查网络或权限', ok ? 'ok' : 'error');
    });

    document.getElementById('auto-btn').addEventListener('click', () => setAutoRefresh(!A.state.autoRefresh));
    document.getElementById('theme-btn').addEventListener('click', toggleTheme);
    document.getElementById('palette-btn').addEventListener('click', () => palette.open());
    document.getElementById('sidebar-logout').addEventListener('click', doLogout);
    document.getElementById('sidebar-password').addEventListener('click', openPasswordModal);
    document.getElementById('menu-btn').addEventListener('click', () => {
      if (document.getElementById('sidebar').classList.contains('open')) closeSidebar();
      else openSidebar();
    });
    document.getElementById('sidebar-scrim').addEventListener('click', () => closeSidebar());

    document.addEventListener('keydown', (e) => {
      if (!A.state.user) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (!A.modal.isOpen()) palette.open();
        return;
      }
      if (e.key === 'Escape') {
        if (A.modal.isOpen()) { A.modal.close(); return; }
        if (A.drawer.isOpen()) { A.drawer.close(); return; }
        if (document.getElementById('sidebar').classList.contains('open')) { closeSidebar({ restoreFocus: true }); return; }
        return;
      }
      if (e.key === '/' && !isEditing() && !A.modal.isOpen()) {
        e.preventDefault();
        palette.open();
      }
    });

    A.onUnauthorized = (message) => {
      const screen = document.getElementById('auth-screen');
      if (screen && !screen.hidden) return;
      A.clearSession();
      appStarted = false;
      closeSidebar();
      if (A.drawer.isOpen()) A.drawer.close();
      showAuth({ message: message || '登录已过期，请重新登录' });
    };

    window.addEventListener('hashchange', () => {
      if (!A.state.user) return;
      if (!appStarted) return;
      window.scrollTo(0, 0);
      renderRoute();
    });

    const me = await A.authMe();
    if (me && me.authenticated) {
      if (me.user && me.user.must_change_password) {
        showAuth({ message: '首次登录必须先修改初始密码', tone: 'info' });
        openPasswordModal({ force: true, onSuccess: enterApp });
      } else {
        enterApp();
      }
    } else {
      const params = new URLSearchParams(location.search);
      const err = params.get('auth_error');
      const message = me && me.service_error
        ? `服务暂时不可用：${me.error || '请稍后重试'}`
        : (err ? '统一认证登录未完成，请重试' : '');
      showAuth({ message, tone: me && me.service_error ? 'error' : 'info' });
    }
  }

  A.reload = (opts = {}) => renderRoute(opts);
  A.palette = palette;
  A.showAuth = showAuth;

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
