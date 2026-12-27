/* AI_EDU 学习工程平台门户 · 核心工具（零依赖） */
(() => {
  'use strict';

  const A = {};
  const root = () => document.documentElement;

  // ---------- 文本与时间 ----------
  A.esc = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const pad = (n) => String(n).padStart(2, '0');

  A.fmtTime = (iso, withDate = true) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    const t = `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
    return withDate ? `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${t}` : t;
  };

  A.fmtFull = (iso) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  };

  A.fmtDay = (iso) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  };

  A.relative = (iso) => {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    const diff = (Date.now() - d.getTime()) / 1000;
    if (diff < 0) return A.fmtTime(iso);
    if (diff < 10) return '刚刚';
    if (diff < 60) return `${Math.floor(diff)} 秒前`;
    if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
    if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
    if (diff < 86400 * 7) return `${Math.floor(diff / 86400)} 天前`;
    return A.fmtTime(iso);
  };

  A.fmtNum = (n) => Number(n || 0).toLocaleString('zh-CN');

  A.csvCell = (value) => {
    let text = String(value ?? '');
    // 防止 Excel/WPS 把外部文本当公式执行（CSV formula injection）
    if (/^[=+\-@\t\r]/.test(text)) text = `'${text}`;
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };

  A.fmtDuration = (seconds) => {
    const s = Math.max(0, Math.floor(Number(seconds) || 0));
    const d = Math.floor(s / 86400);
    const h = Math.floor((s % 86400) / 3600);
    const m = Math.floor((s % 3600) / 60);
    if (d > 0) return `${d} 天 ${h} 小时`;
    if (h > 0) return `${h} 小时 ${m} 分`;
    if (m > 0) return `${m} 分 ${s % 60} 秒`;
    return `${s} 秒`;
  };

  A.fmtSeconds = (value) => {
    if (value === null || value === undefined) return '—';
    const n = Number(value);
    if (!Number.isFinite(n)) return '—';
    return n >= 10 ? `${n.toFixed(1)}s` : `${n.toFixed(2)}s`;
  };

  A.pretty = (obj) => {
    try { return JSON.stringify(obj, null, 2); } catch (e) { return String(obj); }
  };

  A.compactJson = (obj, max = 90) => {
    let text;
    try { text = JSON.stringify(obj); } catch (e) { text = String(obj); }
    return text && text.length > max ? text.slice(0, max) + '…' : text || '';
  };

  A.highlightJson = (value) => {
    const raw = typeof value === 'string' ? value : A.pretty(value);
    const re = /("(?:\\u[a-fA-F0-9]{4}|\\[^u]|[^\\"])*"(?:\s*:)?|\b(?:true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g;
    let out = '';
    let last = 0;
    let match;
    while ((match = re.exec(raw))) {
      out += A.esc(raw.slice(last, match.index));
      const token = match[0];
      let cls = 'j-num';
      if (token[0] === '"') cls = /:\s*$/.test(token) ? 'j-key' : 'j-str';
      else if (token === 'true' || token === 'false') cls = 'j-bool';
      else if (token === 'null') cls = 'j-null';
      out += `<span class="${cls}">${A.esc(token)}</span>`;
      last = match.index + token.length;
    }
    out += A.esc(raw.slice(last));
    return out;
  };

  // ---------- 接口 ----------
  A.api = async (path, options = {}) => {
    const { skipAuthHandler = false, ...rest } = options;
    const opts = { ...rest, credentials: 'same-origin', headers: { Accept: 'application/json', ...(rest.headers || {}) } };
    opts.method = (opts.method || 'GET').toUpperCase();
    if (opts.body !== undefined && typeof opts.body !== 'string') opts.body = JSON.stringify(opts.body);
    if (opts.body !== undefined && !opts.headers['Content-Type']) opts.headers['Content-Type'] = 'application/json';
    if (!['GET', 'HEAD'].includes(opts.method) && A.state.csrf) opts.headers['X-CSRF-Token'] = A.state.csrf;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 10000);
    try {
      const res = await fetch(path, { ...opts, signal: controller.signal });
      const text = await res.text();
      let data = text;
      try { data = text ? JSON.parse(text) : null; } catch (e) { /* 非 JSON 响应保留文本 */ }
      if (!res.ok) {
        const msg = data && typeof data === 'object' && data.error ? data.error : `请求失败，请稍后重试（错误码 ${res.status}）`;
        const err = new Error(msg);
        err.status = res.status;
        if (res.status === 401 && !skipAuthHandler && typeof A.onUnauthorized === 'function') {
          A.onUnauthorized(msg);
        }
        throw err;
      }
      return data;
    } catch (err) {
      if (err && err.name === 'AbortError') throw new Error('网络超时，请稍后重试');
      if (err instanceof TypeError) throw new Error('无法连接服务，请检查网络后重试');
      throw err;
    } finally {
      clearTimeout(timer);
    }
  };

  A.copy = async (text) => {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (e) { /* 降级到 execCommand */ }
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand('copy');
      ta.remove();
      return ok;
    } catch (e) {
      return false;
    }
  };

  // ---------- 路由（hash 支持多级路径与查询参数） ----------
  A.parseRoute = () => {
    const raw = (location.hash || '#/overview').replace(/^#\/?/, '');
    const [pathPart, queryPart = ''] = raw.split('?');
    const segments = pathPart
      .split('/')
      .filter(Boolean)
      .map((seg) => {
        try { return decodeURIComponent(seg); } catch (e) { return seg; }
      });
    const params = {};
    new URLSearchParams(queryPart).forEach((value, key) => {
      if (value !== '') params[key] = value;
    });
    return { id: segments[0] || 'overview', rest: segments.slice(1), params };
  };

  A.buildHash = (id, rest = [], params = {}) => {
    const path = [id, ...rest].map((seg) => encodeURIComponent(String(seg))).join('/');
    const qs = new URLSearchParams();
    Object.entries(params || {}).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== '') qs.set(key, String(value));
    });
    const query = qs.toString();
    return `#/${path}${query ? `?${query}` : ''}`;
  };

  /** 页面跳转：写入历史记录，可用浏览器后退返回上一页。 */
  A.go = (id, { rest = [], params = {}, replace = false } = {}) => {
    const hash = A.buildHash(id, rest, params);
    if (replace) {
      history.replaceState(null, '', hash);
      if (typeof A.reload === 'function') A.reload();
      return;
    }
    if (location.hash === hash) {
      if (typeof A.reload === 'function') A.reload();
      return;
    }
    location.hash = hash;
  };

  /** 仅更新查询参数（不新增历史、不重渲染），返回合并后的参数。 */
  A.updateQuery = (patch = {}, { replace = true } = {}) => {
    const cur = A.parseRoute();
    const next = { ...cur.params, ...patch };
    Object.keys(next).forEach((key) => {
      if (next[key] === '' || next[key] === null || next[key] === undefined) delete next[key];
    });
    const hash = A.buildHash(cur.id, cur.rest, next);
    if (replace) history.replaceState(null, '', hash);
    return next;
  };

  A.repoHash = (repo, suffix = '') => {
    const parts = String(repo || '').split('/').map((part) => encodeURIComponent(part));
    return `#/repo/${parts.join('/')}${suffix}`;
  };

  A.accountHash = (account, suffix = '') => `#/account/${encodeURIComponent(String(account || ''))}${suffix}`;

  // ---------- 全局状态 ----------
  A.state = {
    overview: null,
    theme: 'light',
    autoRefresh: false,
    demoScenario: 'pass',
    demoResult: null,
    header: { title: '', subtitle: '' },
    user: null,
    permissions: [],
    csrf: '',
    authConfig: {},
  };

  A.setSession = (payload = {}) => {
    A.state.user = payload.user || null;
    A.state.permissions = Array.isArray(payload.permissions) ? payload.permissions : [];
    A.state.csrf = payload.csrf_token || '';
    A.state.authConfig = {
      local_login_enabled: payload.local_login_enabled !== false,
      gitea_oauth_enabled: !!payload.gitea_oauth_enabled,
      session_ttl_hours: payload.session_ttl_hours || 8,
      password_policy: payload.password_policy || '',
    };
  };

  A.clearSession = () => {
    A.state.user = null;
    A.state.permissions = [];
    A.state.csrf = '';
    A.state.overview = null;
    A.state.demoResult = null;
  };

  A.can = (permission) => {
    if (!permission) return true;
    if (Array.isArray(permission)) return permission.some((p) => A.state.permissions.includes(p));
    return A.state.permissions.includes(permission);
  };

  A.roleLabel = (role) => ({ student: '学生', teacher: '教师', admin: '管理员', system: '系统' }[role] || role || '');

  A.authMe = async () => {
    try {
      const data = await A.api('/api/v1/auth/me', { skipAuthHandler: true });
      if (data && data.authenticated) A.setSession(data);
      else {
        A.clearSession();
        A.state.authConfig = {
          local_login_enabled: data.local_login_enabled !== false,
          gitea_oauth_enabled: !!data.gitea_oauth_enabled,
          session_ttl_hours: data.session_ttl_hours || 8,
          password_policy: data.password_policy || '',
        };
      }
      return data;
    } catch (e) {
      return { authenticated: false, service_error: true, error: e && e.message ? e.message : '服务暂时不可用' };
    }
  };

  A.fetchOverview = async (force = false) => {
    if (A.state.overview && !force) return A.state.overview;
    A.state.overview = await A.api('/api/v1/overview');
    return A.state.overview;
  };

  // 外链先经门户校验仓库是否仍存在；已删除仓库会得到说明页，而不是裸 404。
  A.giteaUrl = (repo, suffix = '') => {
    const encoded = String(repo || '').split('/').map(encodeURIComponent).join('/');
    const url = `/api/v1/repo-open/${encoded}`;
    return suffix ? `${url}?path=${encodeURIComponent(String(suffix))}` : url;
  };

  // ---------- 考试草稿隔离 ----------
  A.examDraftKey = (examId, user = A.state.user || {}) => {
    const owner = String(user.username || user.account || user.student_no || 'anonymous');
    return `ai_edu_exam_draft_v2_${encodeURIComponent(String(examId || 'default'))}_${encodeURIComponent(owner)}`;
  };

  A.clearExamDrafts = (user = A.state.user || {}) => {
    try {
      const ownerSuffix = `_${encodeURIComponent(String(user.username || user.account || user.student_no || 'anonymous'))}`;
      const keys = Array.from({ length: localStorage.length }, (_, index) => localStorage.key(index)).filter(Boolean);
      keys.forEach((key) => {
        // 旧版未绑定用户的草稿也在主动退出时清理，避免共享电脑残留答案。
        if (key.startsWith('ai_edu_exam_draft_v2_') && key.endsWith(ownerSuffix)) localStorage.removeItem(key);
        if (key.startsWith('ai_edu_exam_draft_') && !key.startsWith('ai_edu_exam_draft_v2_')) localStorage.removeItem(key);
      });
    } catch (e) { /* localStorage 不可用时忽略 */ }
  };

  // ---------- 图标 ----------
  const svg = (body) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
  A.icons = {
    overview: svg('<rect x="3" y="3" width="7" height="7" rx="1.6"/><rect x="14" y="3" width="7" height="7" rx="1.6"/><rect x="3" y="14" width="7" height="7" rx="1.6"/><rect x="14" y="14" width="7" height="7" rx="1.6"/>'),
    activity: svg('<path d="M3 12h4l2.5-7 5 14L17 12h4"/>'),
    repo: svg('<path d="M5 4.5A2.5 2.5 0 0 1 7.5 2H20v17H7.5A2.5 2.5 0 0 0 5 21.5z"/><path d="M5 19V4.5"/><path d="M9 7h7"/><circle cx="9" cy="11" r="1"/><path d="M10 11h6"/>'),
    shield: svg('<path d="M12 3l7 3v5c0 4.5-2.9 8.1-7 10-4.1-1.9-7-5.5-7-10V6z"/><path d="M9 12l2.2 2.2L15.5 10"/>'),
    stream: svg('<path d="M4 6h16M4 12h16M4 18h10"/><circle cx="19" cy="18" r="1.2" fill="currentColor" stroke="none"/>'),
    exam: svg('<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h5"/>'),
    server: svg('<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>'),
    architecture: svg('<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 12l9 5 9-5"/><path d="M3 16l9 5 9-5"/>'),
    refresh: svg('<path d="M20 11a8 8 0 0 0-14.7-4.4L4 8"/><path d="M4 4v4h4"/><path d="M4 13a8 8 0 0 0 14.7 4.4L20 16"/><path d="M20 20v-4h-4"/>'),
    sun: svg('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>'),
    moon: svg('<path d="M20.5 14.5A8.5 8.5 0 0 1 9.5 3.5a8.5 8.5 0 1 0 11 11z"/>'),
    search: svg('<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>'),
    menu: svg('<path d="M4 7h16M4 12h16M4 17h16"/>'),
    close: svg('<path d="M6 6l12 12M18 6L6 18"/>'),
    copy: svg('<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h9"/>'),
    download: svg('<path d="M12 3v12M7 11l5 5 5-5M4 21h16"/>'),
    external: svg('<path d="M14 4h6v6M20 4l-9 9"/><path d="M18 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4"/>'),
    check: svg('<path d="M5 12.5l4.5 4.5L19 7.5"/>'),
    cross: svg('<path d="M6 6l12 12M18 6L6 18"/>'),
    alert: svg('<path d="M12 3l9.5 17h-19z"/><path d="M12 10v4M12 17.2h.01"/>'),
    info: svg('<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>'),
    clock: svg('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.2 2"/>'),
    database: svg('<ellipse cx="12" cy="5.5" rx="8" ry="3"/><path d="M4 5.5v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/><path d="M4 11.5v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>'),
    zap: svg('<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>'),
    git: svg('<circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="9" r="2.5"/><path d="M6 8.5v7M18 11.5c0 3-4 2.2-7.5 3.5"/>'),
    arrowRight: svg('<path d="M5 12h14M13 6l6 6-6 6"/>'),
    arrowLeft: svg('<path d="M19 12H5M11 6l-6 6 6 6"/>'),
    chevronRight: svg('<path d="M9 6l6 6-6 6"/>'),
    user: svg('<circle cx="12" cy="8" r="3.5"/><path d="M4.5 20c.6-3.5 3.5-5.5 7.5-5.5s6.9 2 7.5 5.5"/>'),
    users: svg('<circle cx="9" cy="8" r="3.2"/><path d="M2.8 20c.4-3.3 3-5.2 6.2-5.2s5.8 1.9 6.2 5.2"/><path d="M16 5.5a3.2 3.2 0 0 1 0 6.2M18 14.8c2 .7 3.2 2.4 3.4 5.2"/>'),
    play: svg('<path d="M7 5l12 7-12 7z"/>'),
    filter: svg('<path d="M4 5h16l-6 7.5V19l-4 1.5v-8z"/>'),
    key: svg('<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M17 6l3 3M14 9l2 2"/>'),
    logout: svg('<path d="M10 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h4"/><path d="M15 8l4 4-4 4M19 12H9"/>'),
    fileText: svg('<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h6"/>'),
    plus: svg('<path d="M12 5v14M5 12h14"/>'),
    lock: svg('<rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>'),
    userCheck: svg('<circle cx="9" cy="8" r="3.2"/><path d="M2.8 20c.4-3.3 3-5.2 6.2-5.2s5.8 1.9 6.2 5.2"/><path d="M16 11l2.2 2.2L22 9.5"/>'),
    settings: svg('<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1 1.55V21a2 2 0 1 1-4 0v-.09a1.7 1.7 0 0 0-1.1-1.55 1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.7 1.7 0 0 0 4.6 15a1.7 1.7 0 0 0-1.55-1H3a2 2 0 1 1 0-4h.09A1.7 1.7 0 0 0 4.6 9a1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.7 1.7 0 0 0 9 4.6a1.7 1.7 0 0 0 1-1.55V3a2 2 0 1 1 4 0v.09a1.7 1.7 0 0 0 1 1.55 1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.7 1.7 0 0 0 19.4 9c.14.6.67 1.04 1.3 1.04H21a2 2 0 1 1 0 4h-.09c-.63 0-1.16.43-1.3 1z"/>'),
    edit: svg('<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>'),
  };
  A.icon = (name) => A.icons[name] || '';

  // ---------- 徽标与摘要 ----------
  A.typeLabel = (type) => (type === 'code_commit' ? '代码提交' : type === 'build_test' ? '自动检查' : type || '—');

  A.typeBadge = (type) => {
    const cls = type === 'code_commit' ? 'badge-blue' : type === 'build_test' ? 'badge-teal' : 'badge-muted';
    return `<span class="badge ${cls}"><span class="badge-dot"></span>${A.esc(A.typeLabel(type))}</span>`;
  };

  A.verdictLabel = (verdict) => ({ PASS: '通过', FAIL: '未通过', UNDETERMINED: '待确认' }[verdict] || verdict || '—');

  A.verdictBadge = (verdict) => {
    const cls = verdict === 'PASS' ? 'badge-pass' : verdict === 'FAIL' ? 'badge-fail' : verdict === 'UNDETERMINED' ? 'badge-undetermined' : 'badge-muted';
    return `<span class="badge ${cls}">${A.esc(A.verdictLabel(verdict))}</span>`;
  };

  A.conclusionLabel = (conclusion) => ({ success: '通过', failure: '未通过', failed: '未通过', cancelled: '已取消', timeout: '超时' }[conclusion] || (conclusion ? '未完成' : '未完成'));

  A.conclusionBadge = (conclusion) => {
    const ok = conclusion === 'success';
    const cls = ok ? 'badge-pass' : conclusion ? 'badge-fail' : 'badge-muted';
    return `<span class="badge ${cls}">${A.esc(A.conclusionLabel(conclusion))}</span>`;
  };

  A.eventBadge = (eventType) => {
    const cls = eventType === 'commit.pushed' ? 'badge-blue' : eventType === 'ci.completed' ? 'badge-teal' : 'badge-violet';
    const label = eventType === 'commit.pushed' ? '代码提交' : eventType === 'ci.completed' ? '自动检查完成' : eventType;
    return `<span class="badge ${cls}">${A.esc(label)}</span>`;
  };

  A.signalSummary = (signal) => {
    const p = signal.payload || {};
    if (signal.signal_type === 'code_commit') {
      const sha = String(p.sha || '').slice(0, 8);
      return `${sha}${p.message ? ' · ' + p.message : ''}`;
    }
    if (signal.signal_type === 'build_test') {
      const bits = [A.conclusionLabel(p.conclusion), `第 ${p.run_id ?? '-'} 次`];
      if (p.tests_total) bits.push(`测试 ${p.tests_total}${p.tests_failed ? `（失败 ${p.tests_failed}）` : ''}`);
      if (p.coverage !== undefined && p.coverage !== null) bits.push(`覆盖率 ${p.coverage}%`);
      return bits.join(' · ');
    }
    return A.compactJson(p);
  };

  A.accountMap = (accounts) => {
    const map = {};
    (accounts || []).forEach((a) => { map[a.account] = a; });
    return map;
  };

  A.accountName = (account, map) => {
    const info = map && map[account];
    return info && info.display_name ? `${info.display_name}（${account}）` : account || '—';
  };

  A.statusChip = (label, ok, detail = '') => `<span class="status-chip ${ok ? 'is-ok' : 'is-bad'}"><span class="dot"></span><span class="status-name">${A.esc(label)}</span>${detail ? `<span class="status-detail">${A.esc(detail)}</span>` : ''}</span>`;

  A.skeleton = (cards = 3) => `<div class="skeleton-wrap">${Array.from({ length: cards }).map(() => `<div class="skeleton-card"><div class="sk sk-title"></div><div class="sk sk-line"></div><div class="sk sk-line short"></div></div>`).join('')}</div>`;

  // ---------- Toast ----------
  A.toast = (message, type = 'ok') => {
    const host = document.getElementById('toast-root');
    if (!host) return;
    const el = document.createElement('div');
    el.className = `toast toast-${type}`;
    el.setAttribute('role', type === 'error' ? 'alert' : 'status');
    el.innerHTML = `${A.icon(type === 'error' ? 'alert' : type === 'info' ? 'info' : 'check')}<span>${A.esc(message)}</span>`;
    host.appendChild(el);
    requestAnimationFrame(() => el.classList.add('show'));
    setTimeout(() => {
      el.classList.remove('show');
      setTimeout(() => el.remove(), 240);
    }, 3200);
  };

  // ---------- 抽屉（详情） ----------
  let lastFocused = null;
  let focusSeq = 0;
  const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';

  function trapFocus(event, host) {
    if (event.key !== 'Tab') return;
    const panel = host && host.querySelector('[role="dialog"]');
    if (!panel) return;
    const items = Array.from(panel.querySelectorAll(FOCUSABLE)).filter((el) => !el.hidden && el.offsetParent !== null);
    if (!items.length) {
      event.preventDefault();
      panel.focus();
      return;
    }
    const first = items[0];
    const last = items[items.length - 1];
    if (event.shiftKey && (document.activeElement === first || document.activeElement === panel)) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  function labelDialog(panel, opts = {}) {
    const heading = panel.querySelector('h3');
    if (heading) {
      focusSeq += 1;
      heading.id = opts.labelledBy || `dialog-title-${focusSeq}`;
      panel.setAttribute('aria-labelledby', heading.id);
    } else {
      panel.setAttribute('aria-label', opts.ariaLabel || '对话框');
    }
  }

  A.drawer = {
    open({ eyebrow = '详情', title = '', metaHtml = '', bodyHtml = '', raw } = {}) {
      const host = document.getElementById('drawer-root');
      if (!host) return;
      lastFocused = document.activeElement;
      // 顾客界面不展示原始技术数据（调用方仍可传入 raw 以便调试）
      const rawBlock = '';
      host.innerHTML = `
        <div class="drawer-backdrop" data-drawer-close></div>
        <aside class="drawer-panel" role="dialog" aria-modal="true" aria-label="${A.esc(title)}" tabindex="-1">
          <header class="drawer-head">
            <div>
              <div class="drawer-eyebrow">${A.esc(eyebrow)}</div>
              <h3>${A.esc(title)}</h3>
            </div>
            <button class="icon-btn" data-drawer-close type="button" aria-label="关闭">${A.icon('close')}</button>
          </header>
          <div class="drawer-body">
            ${metaHtml}
            ${bodyHtml}
            ${rawBlock}
          </div>
        </aside>`;
      host.querySelectorAll('[data-drawer-close]').forEach((el) => el.addEventListener('click', () => A.drawer.close()));
      host.onkeydown = (event) => trapFocus(event, host);
      const copyBtn = host.querySelector('#drawer-copy');
      if (copyBtn) {
        copyBtn.addEventListener('click', async () => {
          const text = typeof raw === 'string' ? raw : A.pretty(raw);
          const ok = await A.copy(text);
          A.toast(ok ? '已复制到剪贴板' : '复制失败，请手动选择文本', ok ? 'ok' : 'error');
        });
      }
      requestAnimationFrame(() => host.classList.add('open'));
      document.body.classList.add('no-scroll');
      const panel = host.querySelector('.drawer-panel');
      if (panel) panel.focus({ preventScroll: true });
    },
    close() {
      const host = document.getElementById('drawer-root');
      if (!host || !host.innerHTML) return;
      host.classList.remove('open');
      host.onkeydown = null;
      const panel = host.querySelector('.drawer-panel');
      if (panel) panel.classList.add('leaving');
      setTimeout(() => {
        if (!host.classList.contains('open')) {
          host.innerHTML = '';
          if (!A.modal.isOpen()) document.body.classList.remove('no-scroll');
          if (lastFocused && lastFocused.isConnected && typeof lastFocused.focus === 'function') lastFocused.focus();
        }
      }, 180);
    },
    isOpen: () => {
      const host = document.getElementById('drawer-root');
      return !!(host && host.classList.contains('open'));
    },
  };

  // ---------- 通用弹层与确认框 ----------
  let modalOnClose = null;
  let modalLastFocused = null;
  let modalDismissible = true;
  A.modal = {
    open(html, opts = {}) {
      const host = document.getElementById('modal-root');
      if (!host) return;
      if (!A.modal.isOpen()) modalLastFocused = document.activeElement;
      modalOnClose = opts.onClose || null;
      modalDismissible = opts.dismissible !== false;
      const backdropClose = modalDismissible ? ' data-modal-close' : '';
      host.innerHTML = `<div class="modal-backdrop"${backdropClose}></div><div class="modal-panel ${opts.className || ''}" role="dialog" aria-modal="true" tabindex="-1">${html}</div>`;
      const panel = host.querySelector('.modal-panel');
      labelDialog(panel, opts);
      host.onkeydown = (event) => trapFocus(event, host);
      host.querySelectorAll('[data-modal-close]').forEach((el) => el.addEventListener('click', () => A.modal.close()));
      document.body.classList.add('no-scroll');
      const autoFocus = panel.querySelector('[autofocus]');
      const first = panel.querySelector(FOCUSABLE);
      const target = autoFocus || first || panel;
      if (target) target.focus({ preventScroll: true });
    },
    close(force = false) {
      const host = document.getElementById('modal-root');
      if (!host || !host.innerHTML || (!modalDismissible && !force)) return;
      host.innerHTML = '';
      host.onkeydown = null;
      modalDismissible = true;
      if (!A.drawer.isOpen()) document.body.classList.remove('no-scroll');
      const cb = modalOnClose;
      modalOnClose = null;
      if (cb) cb();
      if (modalLastFocused && modalLastFocused.isConnected && typeof modalLastFocused.focus === 'function') {
        modalLastFocused.focus({ preventScroll: true });
      }
      modalLastFocused = null;
    },
    isOpen: () => {
      const host = document.getElementById('modal-root');
      return !!(host && host.innerHTML);
    },
  };

  A.confirm = ({ title = '请确认', message = '', okText = '确认', cancelText = '取消', danger = false } = {}) => new Promise((resolve) => {
    let settled = false;
    const done = (val) => {
      if (settled) return;
      settled = true;
      resolve(val);
    };
    A.modal.open(`
      <div class="confirm-box">
        <div class="confirm-icon ${danger ? 'danger' : ''}">${A.icon(danger ? 'alert' : 'info')}</div>
        <h3>${A.esc(title)}</h3>
        <p>${A.esc(message)}</p>
        <div class="confirm-actions">
          <button class="btn btn-ghost" id="confirm-cancel" type="button">${A.esc(cancelText)}</button>
          <button class="btn ${danger ? 'btn-danger' : 'btn-primary'}" id="confirm-ok" type="button">${A.esc(okText)}</button>
        </div>
      </div>`, { className: 'modal-sm', onClose: () => done(false) });
    const host = document.getElementById('modal-root');
    host.querySelector('#confirm-cancel').addEventListener('click', () => { done(false); A.modal.close(); });
    host.querySelector('#confirm-ok').addEventListener('click', () => { done(true); A.modal.close(); });
    host.querySelector('#confirm-ok').focus();
  });

  window.AIEDU = A;
})();
