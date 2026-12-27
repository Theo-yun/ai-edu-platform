/* 正式在线考试页：考试窗口、服务端草稿、截止自动交卷、幂等提交与结果策略 */
(() => {
  'use strict';

  const A = window.AIEDU;
  const esc = A.esc;
  const icon = A.icon;
  const charts = A.charts;

  function miniStat(label, value, tone = 'blue', hint = '') {
    return `<div class="mini-stat tone-${tone}"><span class="mini-stat-label">${esc(label)}</span><strong class="mini-stat-value">${esc(value)}</strong>${hint ? `<span class="mini-stat-hint">${esc(hint)}</span>` : ''}</div>`;
  }

  function emptyState(iconName, title, desc, actionHtml = '') {
    return `<div class="empty-state"><span class="empty-icon">${icon(iconName)}</span><strong>${esc(title)}</strong><p>${esc(desc)}</p>${actionHtml}</div>`;
  }

  function cardHeader({ title, desc = '', iconName = '', right = '' }) {
    return `<div class="card-head"><div class="card-head-main">${iconName ? `<span class="card-icon">${icon(iconName)}</span>` : ''}<div><h3 class="card-title">${esc(title)}</h3>${desc ? `<p class="card-desc">${esc(desc)}</p>` : ''}</div></div>${right ? `<div class="card-head-right">${right}</div>` : ''}</div>`;
  }

  function policyLabel(policy) {
    return ({ immediate: '提交后立即公布', after_deadline: '考试截止后公布', never: '由教师统一发布' }[policy] || '按考试规则公布');
  }

  function availabilityBadge(exam) {
    const map = {
      active: ['可参加', 'badge-pass'],
      upcoming: ['尚未开始', 'badge-undetermined'],
      ended: ['已结束', 'badge-muted'],
    };
    const [label, cls] = map[exam.availability] || ['未知', 'badge-muted'];
    return `<span class="badge ${cls}">${label}</span>`;
  }

  function pickerHtml(exams, selectedId) {
    if (exams.length <= 1) return '';
    return `<section class="card" style="margin-bottom:14px">
      <div class="toolbar" style="margin:0">
        <label class="field-inline" style="flex:1"><span>选择考试</span>
          <select id="exam-select" class="select-input" style="flex:1;max-width:420px">
            ${exams.map((exam) => `<option value="${esc(exam.exam_id)}" ${exam.exam_id === selectedId ? 'selected' : ''}>${esc(exam.title)} · ${esc(availabilityBadgeText(exam))}</option>`).join('')}
          </select>
        </label>
      </div>
    </section>`;
  }

  function availabilityBadgeText(exam) {
    return ({ active: '进行中', upcoming: '未开始', ended: '已结束' }[exam.availability] || '未知');
  }

  function bindPicker(root) {
    const select = root.querySelector('#exam-select');
    if (select) {
      select.addEventListener('change', () => {
        location.hash = A.buildHash('exam', [], { exam: select.value });
      });
    }
  }

  const QUESTION_TYPE_LABELS = {
    text: '填空题',
    single_choice: '单选题',
    multiple_choice: '多选题',
    code: '代码题',
  };

  function questionControl(q, value, examId) {
    const qid = String(q.question_id || '');
    const type = q.question_type || 'text';
    const id = `answer-${qid}`;
    const titleId = `q-title-${qid}`;
    if (type === 'single_choice' || type === 'multiple_choice') {
      const multiple = type === 'multiple_choice';
      const selected = new Set(String(value || '').toUpperCase().split(/[,，\s]+/).filter(Boolean));
      return `<div class="choice-list">${(q.options || []).map((option) => {
        const key = String(option.key || '').toUpperCase();
        const checked = selected.has(key) ? 'checked' : '';
        return `<label class="choice-option">
          <input class="answer-choice" type="${multiple ? 'checkbox' : 'radio'}" name="q-${esc(examId)}-${esc(qid)}" data-qid="${esc(qid)}" value="${esc(key)}" ${checked}>
          <strong>${esc(key)}</strong><span>${esc(option.text || '')}</span>
        </label>`;
      }).join('')}</div>`;
    }
    if (type === 'code') {
      return `<textarea id="${esc(id)}" class="answer-input code-answer" data-qid="${esc(qid)}" aria-labelledby="${esc(titleId)}" rows="6" spellcheck="false" placeholder="在此输入代码；Ctrl/⌘ + Enter 进入下一题">${esc(value || '')}</textarea>`;
    }
    return `<input id="${esc(id)}" type="text" class="answer-input" data-qid="${esc(qid)}" aria-labelledby="${esc(titleId)}" placeholder="输入答案后按 Enter 进入下一题" value="${esc(value || '')}" autocomplete="off" spellcheck="false">`;
  }

  const NEW_CLASS_VALUE = '__new_class__';

  function classOptionsHtml(classes, current) {
    const entries = (classes || []).filter((item) => item && item.class_name);
    const names = new Set(entries.map((item) => item.class_name));
    const options = entries.map((item) => `<option value="${esc(item.class_name)}">${esc(item.class_name)}（${A.fmtNum(item.count || 0)} 人）</option>`);
    if (current && !names.has(current)) {
      options.unshift(`<option value="${esc(current)}">${esc(current)}（当前班级）</option>`);
    }
    return `<option value="">请选择班级</option>${options.join('')}`;
  }

  function bindClassPicker(select, newInput, current) {
    if (!select || !newInput) return;
    if (current) select.value = current;
    const sync = () => {
      newInput.hidden = select.value !== NEW_CLASS_VALUE;
      newInput.required = select.value === NEW_CLASS_VALUE;
    };
    select.addEventListener('change', sync);
    sync();
  }

  function pickedClass(select, newInput) {
    if (!select) return '';
    if (select.value === NEW_CLASS_VALUE) return (newInput && newInput.value || '').trim();
    return (select.value || '').trim();
  }

  A.views.exam = {
    async render(root, ctx) {
      const viewer = A.state.user || {};
      const isStaff = viewer.role !== 'student';
      const examsData = await A.api('/api/v1/exams/');
      if (ctx.stale()) return;
      const exams = examsData.items || [];
      if (!exams.length) {
        root.innerHTML = `<section class="card"><div class="empty-state"><strong>暂无已发布考试</strong><p>教师发布考试后会显示在这里。</p></div></section>`;
        return;
      }
      let selectedId = ctx.params.exam || '';
      let selected = exams.find((exam) => exam.exam_id === selectedId);
      if (!selected) {
        selected = exams.find((exam) => exam.availability === 'active') || exams[0];
        selectedId = selected.exam_id;
      }
      const current = await A.api(`/api/v1/exams/${encodeURIComponent(selectedId)}/attempts/current`);
      if (ctx.stale()) return;

      let timer = null;
      let saveTimer = null;
      let saveRetryTimer = null;
      let retryTimer = null;
      let clockSyncTimer = null;
      let revision = 0;
      let savedRevision = 0;
      let requestSave = null;
      let state = null;
      let disposed = false;

      const clearTimers = () => {
        clearInterval(timer);
        clearTimeout(saveTimer);
        clearTimeout(saveRetryTimer);
        clearTimeout(retryTimer);
        clearInterval(clockSyncTimer);
        timer = null;
        saveTimer = null;
        saveRetryTimer = null;
        retryTimer = null;
        clockSyncTimer = null;
      };

      const formatClock = (seconds) => {
        const safe = Math.max(0, Math.floor(seconds));
        const h = Math.floor(safe / 3600);
        const m = Math.floor((safe % 3600) / 60);
        const sec = safe % 60;
        const mm = String(m).padStart(2, '0');
        const ss = String(sec).padStart(2, '0');
        return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
      };

      const flushDraft = () => {
        if (!state || state.status !== 'in_progress' || revision === savedRevision) return;
        const endpoint = `/api/v1/exam-attempts/${encodeURIComponent(state.attempt_id)}/draft`;
        fetch(endpoint, {
          method: 'PUT',
          credentials: 'same-origin',
          keepalive: true,
          headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-CSRF-Token': A.state.csrf },
          body: JSON.stringify({ answers: state.answers, revision: state.revision }),
        }).catch(() => {});
      };
      const warnUnsaved = (event) => {
        if (!state || state.status !== 'in_progress' || revision === savedRevision) return;
        event.preventDefault();
        event.returnValue = '';
      };
      const onOnline = () => {
        if (requestSave) requestSave();
      };
      window.addEventListener('pagehide', flushDraft);
      window.addEventListener('beforeunload', warnUnsaved);
      window.addEventListener('online', onOnline);

      const cleanup = () => {
        disposed = true;
        clearTimers();
        requestSave = null;
        window.removeEventListener('pagehide', flushDraft);
        window.removeEventListener('beforeunload', warnUnsaved);
        window.removeEventListener('online', onOnline);
        if (state && state.status === 'in_progress' && revision !== savedRevision) flushDraft();
      };

      const paintIntro = () => {
        const exam = current.exam || selected;
        const attemptsText = isStaff
          ? '教师/管理员练习不占用学生作答次数'
          : `已用 ${exam.attempts_used || 0} / ${exam.attempts_allowed || 1} 次`;
        const canStart = isStaff ? exam.availability === 'active' : !!exam.can_start;
        root.innerHTML = `
          ${pickerHtml(exams, selectedId)}
          <section class="card exam-intro">
            ${cardHeader(exam)}
            <div class="drill-banner tone-blue">${icon('info')}<span>${esc(policyLabel(exam.result_policy))}；草稿自动保存到平台，截止时服务端自动交卷。</span></div>
            <div class="ops-stat-grid" style="margin-top:16px">
              <div class="ops-stat"><span>考试时间</span><strong class="sm">${esc(A.fmtFull(exam.start_at))}</strong><span>至 ${esc(A.fmtFull(exam.end_at))}</span></div>
              <div class="ops-stat"><span>作答时长</span><strong>${esc(exam.duration_minutes)} 分钟</strong></div>
              <div class="ops-stat"><span>题目 / 满分</span><strong>${esc(exam.question_count)} 题 / ${esc(exam.max_score)} 分</strong></div>
              <div class="ops-stat"><span>作答次数</span><strong class="sm">${esc(attemptsText)}</strong></div>
            </div>
            ${isStaff ? `<div class="form-field" style="margin-top:16px;max-width:360px"><label for="practice-student-no">练习用学号</label><input id="practice-student-no" type="text" value="practice-${esc(viewer.username || 'staff')}" maxlength="32"></div>` : ''}
            <div class="error-actions" style="justify-content:flex-start;margin-top:18px">
              <button class="btn btn-primary" id="exam-start" type="button" ${canStart ? '' : 'disabled'}>${icon('play')} ${exam.availability === 'active' ? (current.attempt ? '再次练习' : '开始考试') : (exam.availability === 'upcoming' ? '考试尚未开始' : '考试已结束')}</button>
              <a class="btn btn-ghost" href="#/overview">返回首页</a>
            </div>
          </section>`;
        bindPicker(root);
        const startBtn = root.querySelector('#exam-start');
        if (startBtn) {
          startBtn.addEventListener('click', async () => {
            if (startBtn.disabled) return;
            startBtn.disabled = true;
            startBtn.textContent = '正在准备试卷…';
            try {
              const body = {};
              const practiceInput = root.querySelector('#practice-student-no');
              if (isStaff && practiceInput) body.student_no = practiceInput.value.trim();
              const attempt = await A.api(`/api/v1/exams/${encodeURIComponent(selectedId)}/attempts`, { method: 'POST', body });
              if (!ctx.stale() && !disposed) paintAttempt(attempt);
            } catch (err) {
              startBtn.disabled = false;
              startBtn.innerHTML = `${icon('play')} 重新开始`;
              A.toast(err.message || '开始考试失败', 'error');
            }
          });
        }
      };

      const cardHeader = (exam) => `
        <div class="card-head">
          <div class="card-head-main">
            <span class="card-icon">${icon('exam')}</span>
            <div>
              <h3 class="card-title">${esc(exam.title || '在线考试')}</h3>
              <p class="card-desc">${esc(exam.description || `考试编号 ${exam.exam_id}`)}</p>
            </div>
          </div>
          <div class="card-head-right">${availabilityBadge(exam)}</div>
        </div>`;

      const paintSubmitted = (attempt) => {
        clearTimers();
        state = { ...attempt, status: 'submitted' };
        const exam = attempt.exam;
        const revealed = !!attempt.results_revealed;
        const reviews = attempt.results || [];
        const resultHtml = revealed
          ? `<div class="exam-result-card">
              <div class="exam-result-top">
                ${charts.scoreRing(attempt.score, attempt.max_score)}
                <div class="exam-result-info">
                  <h4>提交成功</h4>
                  <p class="muted small">学号 ${esc(attempt.student_no)}</p>
                  <p class="mono small">${esc(attempt.attempt_id)}</p>
                  <p class="muted small">${esc(A.fmtFull(attempt.submitted_at))}</p>
                </div>
              </div>
              <ul class="review-list">${(attempt.questions || []).map((q, i) => {
                const r = reviews.find((item) => item.question_id === q.question_id) || { correct: false, earned: 0, points: q.points };
                return `<li class="${r.correct ? 'ok' : 'bad'}"><span class="rv-icon">${icon(r.correct ? 'check' : 'cross')}</span><span>第 ${i + 1} 题</span><span class="rv-score">${r.earned}/${r.points} 分</span><span class="rv-tag">${r.correct ? '正确' : '未得分'}</span></li>`;
              }).join('')}</ul>
            </div>`
          : `<div class="empty-state compact"><span class="empty-icon">${icon('lock')}</span><strong>答卷已提交，成绩尚未公布</strong><p>${esc(policyLabel(attempt.result_policy))}。提交时间：${esc(A.fmtFull(attempt.submitted_at))}</p></div>`;
        root.innerHTML = `
          ${pickerHtml(exams, selectedId)}
          <section class="card">
            ${cardHeader(exam)}
            ${attempt.submit_reason === 'deadline' ? `<div class="drill-banner tone-blue" style="margin-bottom:14px">${icon('clock')}<span>已到达本次作答截止时间，系统使用最近一次服务端草稿自动交卷。</span></div>` : ''}
            <div id="exam-result">${resultHtml}</div>
            <div class="result-actions">
              <a class="btn btn-soft btn-block" href="#/overview">${icon('overview')}返回首页</a>
              ${isStaff ? `<button class="btn btn-ghost btn-block" id="exam-practice-again" type="button">再练习一次</button>` : ''}
            </div>
          </section>`;
        bindPicker(root);
        const again = root.querySelector('#exam-practice-again');
        if (again) again.addEventListener('click', () => paintIntro());
      };

      const paintAttempt = (attempt) => {
        if (attempt.status === 'submitted') {
          paintSubmitted(attempt);
          return;
        }
        clearTimers();
        const questions = attempt.questions || [];
        const maxScore = questions.reduce((sum, q) => sum + Number(q.points || 0), 0);
        let clockBaseRemaining = Math.max(0, Number(attempt.remaining_seconds || 0));
        let clockBaseMono = performance.now();
        let submitting = false;
        let retryCount = 0;
        let saveFailures = 0;
        state = {
          attempt_id: attempt.attempt_id,
          exam: attempt.exam,
          status: 'in_progress',
          revision: Number(attempt.revision || 0),
          student_no: attempt.student_no,
          answers: { ...(attempt.answers || {}) },
          questions,
          deadline_at: attempt.deadline_at,
        };
        revision = 0;
        savedRevision = 0;

        root.innerHTML = `
          ${pickerHtml(exams, selectedId)}
          ${isStaff ? `<div class="drill-banner tone-blue" style="margin-bottom:12px">${icon('info')}<span>练习模式：本次作答以 ${esc(attempt.student_no)} 记录，不占用真实学生次数。</span></div>` : ''}
          <div class="exam-layout">
            <div class="exam-main">
              <section class="card">
                ${cardHeader(attempt.exam)}
                <p class="hint-small" style="margin-top:10px">作答截止：${esc(A.fmtFull(attempt.deadline_at))} · 到点由服务端自动交卷</p>
                <div class="progress-line"><div class="progress-fill" id="exam-progress" style="width:0%"></div></div>
                <div class="exam-meta-line"><span id="exam-answered">已作答 0 / ${questions.length}</span><span id="exam-save-state">草稿保存到平台</span></div>
              </section>
              <form id="exam-form" class="exam-questions" autocomplete="off" novalidate>
                ${questions.map((q, idx) => `
                  <div class="question-card" data-qid="${esc(q.question_id)}">
                    <div class="question-head">
                      <span class="q-no">${idx + 1}</span>
                      <span class="question-title" id="q-title-${esc(q.question_id)}">${esc(q.prompt)} <span class="tag tag-muted">${esc(QUESTION_TYPE_LABELS[q.question_type || 'text'] || '题目')}</span></span>
                      <span class="points-tag">${esc(q.points)} 分</span>
                    </div>
                    ${questionControl(q, state.answers[q.question_id], selectedId)}
                    <div class="q-review"></div>
                  </div>`).join('')}
              </form>
            </div>
            <aside class="exam-side">
              <section class="card side-card">
                <div class="card-head"><div class="card-head-main"><span class="card-icon">${icon('clock')}</span><div><h3 class="card-title">剩余时间</h3><p class="card-desc">以服务端截止时间为准</p></div></div></div>
                <div class="timer-chip" id="exam-timer" style="font-size:20px;padding:8px 14px">--:--</div>
                <div class="side-block" style="margin-top:16px">
                  <div class="side-block-head"><span>答题卡</span><span class="muted small" id="dots-summary">0 / ${questions.length}</span></div>
                  <div class="answer-dots" id="answer-dots">
                    ${questions.map((q, idx) => `<button type="button" class="answer-dot" data-target="${esc(q.question_id)}" aria-label="第 ${idx + 1} 题，未作答">${idx + 1}</button>`).join('')}
                  </div>
                </div>
                <div class="form-field" style="margin-top:16px">
                  <label>作答人学号</label>
                  <input type="text" value="${esc(attempt.student_no)}" readonly aria-readonly="true">
                </div>
                <button class="btn btn-primary btn-block" id="exam-submit" type="button">提交答卷</button>
                <div id="exam-result"></div>
                <p class="hint-small">满分 ${esc(maxScore)} 分 · ${esc(policyLabel(attempt.exam.result_policy))}</p>
              </section>
            </aside>
          </div>`;
        bindPicker(root);

        const form = root.querySelector('#exam-form');
        const submitBtn = root.querySelector('#exam-submit');
        const timerEl = root.querySelector('#exam-timer');
        const saveState = root.querySelector('#exam-save-state');
        const inputs = Array.from(root.querySelectorAll('.answer-input'));
        const choiceInputs = Array.from(root.querySelectorAll('.answer-choice'));
        const dots = Array.from(root.querySelectorAll('.answer-dot'));

        const answeredCount = () => questions.filter((q) => String(state.answers[q.question_id] || '').trim() !== '').length;
        const updateProgress = () => {
          const answered = answeredCount();
          const pct = questions.length ? Math.round((answered / questions.length) * 100) : 0;
          root.querySelector('#exam-progress').style.width = `${pct}%`;
          root.querySelector('#exam-answered').textContent = `已作答 ${answered} / ${questions.length}`;
          root.querySelector('#dots-summary').textContent = `${answered} / ${questions.length}`;
          dots.forEach((btn, index) => {
            const done = String(state.answers[btn.dataset.target] || '').trim() !== '';
            btn.classList.toggle('answered', done);
            btn.setAttribute('aria-label', `第 ${index + 1} 题，${done ? '已作答' : '未作答'}`);
          });
          submitBtn.textContent = answered ? `提交答卷（已答 ${answered}/${questions.length}）` : '提交答卷';
        };

        const setSaveState = (text, isError = false) => {
          if (!saveState) return;
          saveState.textContent = text;
          saveState.style.color = isError ? 'var(--red)' : '';
        };

        const saveNow = async ({ silent = false } = {}) => {
          if (!state || state.status !== 'in_progress' || revision === savedRevision) return true;
          clearTimeout(saveTimer);
          saveTimer = null;
          const savingRev = revision;
          const snapshot = { ...state.answers };
          if (!silent) setSaveState('正在保存…');
          try {
            const result = await A.api(`/api/v1/exam-attempts/${encodeURIComponent(state.attempt_id)}/draft`, {
              method: 'PUT',
              body: { answers: snapshot, revision: state.revision },
            });
            if (result.status === 'submitted') {
              paintSubmitted(result);
              return true;
            }
            state.revision = result.revision;
            saveFailures = 0;
            clearTimeout(saveRetryTimer);
            saveRetryTimer = null;
            savedRevision = Math.max(savedRevision, savingRev);
            if (revision === savingRev) setSaveState(`已保存 ${A.fmtTime(result.last_saved_at, false)}`);
            else scheduleSave();
            return true;
          } catch (err) {
            saveFailures += 1;
            const delay = Math.min(10000, 1000 * 2 ** Math.min(4, saveFailures - 1));
            if (!silent) setSaveState(`保存失败：${err.message || '请检查网络'}，${Math.round(delay / 1000)} 秒后重试`, true);
            clearTimeout(saveRetryTimer);
            saveRetryTimer = setTimeout(() => saveNow(), delay);
            return false;
          }
        };

        const scheduleSave = () => {
          clearTimeout(saveTimer);
          saveTimer = setTimeout(() => saveNow(), 800);
        };
        requestSave = () => saveNow();

        const submit = async (automatic = false) => {
          if (!state || state.status !== 'in_progress' || submitting) return;
          submitting = true;
          clearTimeout(saveTimer);
          clearTimeout(saveRetryTimer);
          clearTimeout(retryTimer);
          submitBtn.disabled = true;
          submitBtn.innerHTML = `<span class="spinner"></span>${automatic ? '正在自动交卷…' : '正在评分…'}`;
          if (automatic) setSaveState('到达截止时间，正在提交服务端草稿…');
          try {
            await saveNow({ silent: true });
            if (!state || state.status !== 'in_progress') return;
            const result = await A.api(`/api/v1/exam-attempts/${encodeURIComponent(state.attempt_id)}/submit`, {
              method: 'POST',
              body: { answers: state.answers, revision: state.revision },
            });
            submitting = false;
            if (!disposed) paintSubmitted(result);
          } catch (err) {
            submitting = false;
            if (disposed) return;
            submitBtn.disabled = false;
            updateProgress();
            A.toast(`${automatic ? '自动交卷' : '提交'}失败：${err.message || '请检查网络'}`, 'error');
            if (automatic && retryCount < 3) {
              retryCount += 1;
              retryTimer = setTimeout(() => submit(true), 2000);
            }
          }
        };

        const tick = () => {
          if (!state || state.status !== 'in_progress') return;
          const elapsed = (performance.now() - clockBaseMono) / 1000;
          const remaining = Math.max(0, Math.ceil(clockBaseRemaining - elapsed));
          timerEl.textContent = formatClock(remaining);
          timerEl.classList.toggle('is-urgent', remaining <= 60);
          if (remaining <= 0) {
            clearInterval(timer);
            submit(true);
          }
        };
        timer = setInterval(tick, 1000);
        clockSyncTimer = setInterval(async () => {
          if (!state || state.status !== 'in_progress' || disposed) return;
          try {
            const latest = await A.api(`/api/v1/exam-attempts/${encodeURIComponent(state.attempt_id)}`);
            if (latest.status === 'submitted') {
              paintSubmitted(latest);
              return;
            }
            clockBaseRemaining = Math.max(0, Number(latest.remaining_seconds || 0));
            clockBaseMono = performance.now();
          } catch (err) {
            // 网络抖动时继续使用单调时钟倒计时，下一次周期会自动重试校时。
          }
        }, 30000);
        tick();

        inputs.forEach((input) => {
          input.addEventListener('input', () => {
            state.answers[input.dataset.qid] = input.value;
            revision += 1;
            updateProgress();
            setSaveState('有未保存的更改…');
            scheduleSave();
          });
          input.addEventListener('keydown', (event) => {
            if (input.tagName === 'TEXTAREA') {
              if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
                event.preventDefault();
                const cards = Array.from(root.querySelectorAll('.question-card'));
                const idx = cards.findIndex((card) => card.contains(input));
                if (idx >= 0 && idx < cards.length - 1) {
                  const nextControl = cards[idx + 1].querySelector('.answer-input, .answer-choice');
                  if (nextControl) nextControl.focus();
                }
              }
              return;
            }
            if (event.key !== 'Enter') return;
            event.preventDefault();
            const cards = Array.from(root.querySelectorAll('.question-card'));
            const idx = cards.findIndex((card) => card.contains(input));
            const nextControl = idx >= 0 && idx < cards.length - 1 ? cards[idx + 1].querySelector('.answer-input, .answer-choice') : null;
            if (nextControl) nextControl.focus();
            else submit(false);
          });
        });
        choiceInputs.forEach((input) => {
          input.addEventListener('change', () => {
            const qid = input.dataset.qid;
            const question = questions.find((item) => item.question_id === qid);
            if (!question) return;
            if (question.question_type === 'multiple_choice') {
              state.answers[qid] = choiceInputs.filter((el) => el.dataset.qid === qid && el.checked).map((el) => el.value).sort().join(',');
            } else {
              state.answers[qid] = input.checked ? input.value : '';
            }
            revision += 1;
            updateProgress();
            setSaveState('有未保存的更改…');
            scheduleSave();
          });
        });
        form.addEventListener('submit', (event) => {
          event.preventDefault();
          submit(false);
        });
        submitBtn.addEventListener('click', async () => {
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
          submit(false);
        });
        dots.forEach((btn) => {
          btn.addEventListener('click', () => {
            const card = root.querySelector(`.question-card[data-qid="${btn.dataset.target}"]`);
            const control = card && card.querySelector('.answer-input, .answer-choice');
            if (control) {
              card.scrollIntoView({ behavior: 'smooth', block: 'center' });
              setTimeout(() => control.focus({ preventScroll: true }), 180);
            }
          });
        });
        updateProgress();
      };

      if (current.attempt) {
        if (current.attempt.status === 'submitted') paintSubmitted(current.attempt);
        else paintAttempt(current.attempt);
      } else {
        paintIntro();
      }
      return cleanup;
    },
  };

  function toLocalInput(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '';
    const pad = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  function parseOptionLines(text) {
    const options = [];
    String(text || '').split(/\r?\n/).map((line) => line.trim()).filter(Boolean).forEach((line) => {
      const match = line.match(/^([A-Za-z])\s*[|:：.、\-]?\s*(.+)$/);
      if (match && /^[A-Za-z]$/.test(match[1])) options.push({ key: match[1].toUpperCase(), text: match[2].trim() });
      else options.push({ key: String.fromCharCode(65 + options.length), text: line });
    });
    return options;
  }

  function optionLines(options) {
    return (options || []).map((item) => `${item.key} ${item.text}`).join('\n');
  }

  function exportResultsCsv(data) {
    const header = ['学号', '姓名', '用户名', '作答次数', '状态', '成绩', '满分', '开始时间', '提交时间', '提交方式'];
    const rows = (data.records || []).map((row) => [
      row.student_no,
      row.display_name || '',
      row.username,
      row.attempt_no,
      row.status === 'submitted' ? '已提交' : row.status === 'in_progress' ? '作答中' : row.status,
      row.score ?? '',
      row.max_score,
      row.started_at,
      row.submitted_at || '',
      row.submit_reason || '',
    ]);
    const content = '\uFEFF' + [header, ...rows].map((r) => r.map(A.csvCell).join(',')).join('\r\n');
    const url = URL.createObjectURL(new Blob([content], { type: 'text/csv;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = `exam-results-${data.exam.exam_id}-${A.fmtDay(new Date().toISOString()).replace(/-/g, '')}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  A.views.examManage = {
    async render(root, ctx) {
      let data = await A.api('/api/v1/exam-management');
      if (ctx.stale()) return;
      let items = data.items || [];
      let audience = data.audience || { classes: [], students: [] };
      let questionSeq = 0;

      const statusText = (exam) => ({ active: '进行中', upcoming: '未开始', ended: '已结束' }[exam.availability] || '未知');

      const paint = () => {
        const published = items.filter((exam) => exam.published).length;
        const active = items.filter((exam) => exam.availability === 'active').length;
        const attempts = items.reduce((sum, exam) => sum + (exam.attempt_count || 0), 0);
        root.innerHTML = `
          <section class="stat-strip">
            ${miniStat('考试总数', A.fmtNum(items.length), 'blue', '包含草稿与已发布')}
            ${miniStat('已发布', A.fmtNum(published), 'green', '学生可见')}
            ${miniStat('当前进行中', A.fmtNum(active), 'amber', '处于考试窗口内')}
            ${miniStat('累计作答', A.fmtNum(attempts), 'violet', '所有 attempt')}
          </section>
          <section class="card">
            ${cardHeader({ title: '考试管理', desc: '发布考试、编排题目、查看作答统计与导出成绩', iconName: 'exam', right: `<button class="btn btn-primary btn-sm" id="exam-new" type="button">${icon('plus')}新建考试</button>` })}
            <div class="table-wrap">
              <table class="data-table">
                <thead><tr><th>考试</th><th>状态</th><th>考试窗口</th><th>题目 / 满分</th><th>作答</th><th class="col-actions">操作</th></tr></thead>
                <tbody>${items.length ? items.map((exam) => `<tr>
                  <td><strong>${esc(exam.title)}</strong><div class="cell-sub mono">${esc(exam.exam_id)} · ${exam.published ? '已发布' : '草稿'} · ${esc(exam.audience_label || '全体在读学生')}${exam.results_released ? ' · 成绩已发布' : ''}</div></td>
                  <td><span class="badge ${exam.availability === 'active' ? 'badge-pass' : exam.availability === 'upcoming' ? 'badge-undetermined' : 'badge-muted'}">${esc(statusText(exam))}</span></td>
                  <td class="small">${esc(A.fmtFull(exam.start_at))}<div class="cell-sub">至 ${esc(A.fmtFull(exam.end_at))}</div></td>
                  <td>${exam.question_count} 题<div class="cell-sub">${exam.max_score} 分 · ${exam.duration_minutes} 分钟</div></td>
                  <td>${exam.attempt_count || 0} 次<div class="cell-sub">${exam.editable ? '可编辑' : '已有作答，锁定'}</div></td>
                  <td class="col-actions"><div class="row-actions">
                    <button class="btn btn-soft btn-sm" data-exam-edit="${esc(exam.exam_id)}" type="button" ${exam.editable ? '' : 'disabled title="已有作答记录，不能修改"'}>${icon('edit')}编辑</button>
                    <button class="btn btn-ghost btn-sm" data-exam-copy="${esc(exam.exam_id)}" type="button">${icon('copy')}复制</button>
                    ${exam.result_policy === 'never' && !exam.results_released ? `<button class="btn btn-ghost btn-sm" data-exam-release="${esc(exam.exam_id)}" type="button">${icon('check')}发布成绩</button>` : ''}
                    <button class="btn btn-ghost btn-sm" data-exam-results="${esc(exam.exam_id)}" type="button">${icon('activity')}成绩</button>
                  </div></td>
                </tr>`).join('') : `<tr><td colspan="6">${emptyState('exam', '暂无考试', '点击右上角新建考试并编排题目。')}</td></tr>`}</tbody>
              </table>
            </div>
          </section>`;
        root.querySelector('#exam-new').addEventListener('click', () => openEditor(null));
        root.querySelectorAll('[data-exam-edit]').forEach((btn) => btn.addEventListener('click', () => openEditor(items.find((e) => e.exam_id === btn.dataset.examEdit))));
        root.querySelectorAll('[data-exam-results]').forEach((btn) => btn.addEventListener('click', () => openResults(btn.dataset.examResults)));
        root.querySelectorAll('[data-exam-copy]').forEach((btn) => btn.addEventListener('click', async () => {
          const source = items.find((e) => e.exam_id === btn.dataset.examCopy);
          if (!source) return;
          const ok = await A.confirm({
            title: `复制考试 ${source.title}`,
            message: '将复制考试配置和全部题目，创建一个未发布的新考试；原作答记录不会复制。',
            okText: '复制为草稿',
          });
          if (!ok) return;
          try {
            await A.api(`/api/v1/exam-management/${encodeURIComponent(source.exam_id)}/copy`, { method: 'POST', body: {} });
            A.toast('已复制为新考试草稿');
            data = await A.api('/api/v1/exam-management');
            items = data.items || [];
            audience = data.audience || audience;
            paint();
          } catch (err) {
            A.toast(err.message || '复制失败', 'error');
          }
        }));
        root.querySelectorAll('[data-exam-release]').forEach((btn) => btn.addEventListener('click', async () => {
          const exam = items.find((e) => e.exam_id === btn.dataset.examRelease);
          if (!exam) return;
          const ok = await A.confirm({
            title: `发布 ${exam.title} 的成绩`,
            message: '发布后，参加考试的学生可以查看自己的成绩；该操作暂不支持撤销。',
            okText: '发布成绩',
          });
          if (!ok) return;
          try {
            await A.api(`/api/v1/exam-management/${encodeURIComponent(exam.exam_id)}/release-results`, { method: 'POST', body: {} });
            A.toast('成绩已向学生发布');
            data = await A.api('/api/v1/exam-management');
            items = data.items || [];
            paint();
          } catch (err) {
            A.toast(err.message || '发布失败', 'error');
          }
        }));
      };

      const openEditor = (existing) => {
        const exam = existing || {
          exam_id: `exam-${Date.now().toString(36)}`,
          title: '',
          description: '',
          start_at: new Date(Date.now() - 3600_000).toISOString(),
          end_at: new Date(Date.now() + 7 * 86400_000).toISOString(),
          duration_minutes: 30,
          attempts_allowed: 1,
          result_policy: 'immediate',
          pass_percent: 60,
          score_policy: 'latest',
          shuffle_questions: false,
          published: true,
          audience_type: 'all',
          class_name: '',
          target_accounts: [],
        };
        const classes = audience.classes || [];
        const students = audience.students || [];
        const initialType = exam.audience_type || 'all';
        const initialClass = exam.class_name || (classes[0] ? classes[0].class_name : '');
        const selectedAccounts = new Set(initialType === 'accounts' ? (exam.target_accounts || []) : []);
        const studentOptions = students.length
          ? students.map((student) => `<label class="audience-student" data-search="${esc([student.account, student.display_name, student.student_no, student.class_name].filter(Boolean).join(' ').toLowerCase())}">
              <input type="checkbox" data-exam-student value="${esc(student.account)}" ${selectedAccounts.has(student.account) ? 'checked' : ''}>
              <span><strong>${esc(student.display_name || student.account)}</strong><small>${esc(student.account)}${student.student_no ? ` · ${esc(student.student_no)}` : ''} · ${esc(student.class_name || '未分班')}</small></span>
            </label>`).join('')
          : '<div class="audience-empty">暂无在读学生，请先开通学生账号并设置班级。</div>';
        let drafts = existing && existing.questions.length
          ? existing.questions.map((q) => ({ ...q, optionsText: optionLines(q.options) }))
          : [{ question_id: '', prompt: '', question_type: 'text', optionsText: '', answer_key: '', points: 10 }];
        A.modal.open(`
          <form id="exam-editor-form" class="modal-form" autocomplete="off" novalidate>
            <div class="modal-form-head"><span class="card-icon">${icon('exam')}</span><div><h3>${existing ? '编辑考试' : '新建考试'}</h3><p class="muted small">已有学生作答后将锁定考试与题目。时间按本机时区输入，保存时转为 UTC。</p></div></div>
            <div class="form-grid-2">
              <div class="form-field"><label for="ex-title">考试名称</label><input id="ex-title" required value="${esc(exam.title)}" placeholder="例如：网络工程期末考试"></div>
              <div class="form-field"><label for="ex-id">考试编号</label><input id="ex-id" required readonly value="${esc(exam.exam_id)}"></div>
              <div class="form-field"><label for="ex-start">开始时间</label><input id="ex-start" type="datetime-local" required value="${toLocalInput(exam.start_at)}"></div>
              <div class="form-field"><label for="ex-end">结束时间</label><input id="ex-end" type="datetime-local" required value="${toLocalInput(exam.end_at)}"></div>
              <div class="form-field"><label for="ex-duration">作答时长（分钟）</label><input id="ex-duration" type="number" min="1" max="480" value="${esc(exam.duration_minutes)}"></div>
              <div class="form-field"><label for="ex-attempts">允许作答次数</label><input id="ex-attempts" type="number" min="1" max="20" value="${esc(exam.attempts_allowed)}"></div>
              <div class="form-field"><label for="ex-policy">成绩公布策略</label><select id="ex-policy" class="select-input"><option value="immediate" ${exam.result_policy === 'immediate' ? 'selected' : ''}>提交后立即公布</option><option value="after_deadline" ${exam.result_policy === 'after_deadline' ? 'selected' : ''}>考试截止后公布</option><option value="never" ${exam.result_policy === 'never' ? 'selected' : ''}>由教师统一发布</option></select></div>
              <div class="form-field"><label for="ex-pass">及格线（%）</label><input id="ex-pass" type="number" min="1" max="100" value="${esc(exam.pass_percent || 60)}"></div>
              <div class="form-field"><label for="ex-score-policy">多次作答计分</label><select id="ex-score-policy" class="select-input"><option value="latest" ${exam.score_policy === 'latest' ? 'selected' : ''}>最近一次提交</option><option value="first" ${exam.score_policy === 'first' ? 'selected' : ''}>第一次提交</option><option value="highest" ${exam.score_policy === 'highest' ? 'selected' : ''}>最高成绩</option></select></div>
              <div class="form-field"><label for="ex-desc">考试说明</label><input id="ex-desc" value="${esc(exam.description || '')}" placeholder="可选说明"></div>
            </div>
            <div class="form-field">
              <label for="ex-audience">应考对象 *</label>
              <select id="ex-audience">
                <option value="all" ${initialType === 'all' ? 'selected' : ''}>全体在读学生</option>
                <option value="class" ${initialType === 'class' ? 'selected' : ''}>按班级发布</option>
                <option value="accounts" ${initialType === 'accounts' ? 'selected' : ''}>指定学生（可多选）</option>
              </select>
            </div>
            <div class="form-field" id="ex-class-wrap" ${initialType === 'class' ? '' : 'hidden'}>
              <label for="ex-class">选择班级 *</label>
              <select id="ex-class">${classOptionsHtml(classes, initialClass)}</select>
              <input id="ex-class-new" class="class-new-input" type="text" placeholder="输入新班级名称，例如 计科2302班" hidden>
            </div>
            <div class="form-field" id="ex-accounts-wrap" ${initialType === 'accounts' ? '' : 'hidden'}>
              <label>选择应考学生 *</label>
              <div class="audience-picker">
                <div class="audience-tools">
                  <input id="ex-student-search" type="search" placeholder="搜索姓名、账号、学号或班级">
                  <button class="btn btn-ghost btn-sm" id="ex-select-visible" type="button">全选当前</button>
                  <button class="btn btn-ghost btn-sm" id="ex-clear-visible" type="button">取消当前</button>
                  <span class="audience-count" id="ex-selected-count">已选 ${selectedAccounts.size} 人</span>
                </div>
                <div class="audience-students" id="ex-students">${studentOptions}</div>
              </div>
            </div>
            <div class="toolbar"><label class="field-inline"><input id="ex-published" type="checkbox" ${exam.published ? 'checked' : ''}>发布给学生</label><label class="field-inline"><input id="ex-shuffle" type="checkbox" ${exam.shuffle_questions ? 'checked' : ''}>题目乱序</label></div>
            <h4 class="sub-title">题目列表</h4>
            <div id="eq-drafts" class="exam-drafts"></div>
            <div class="row-actions">
              <button class="btn btn-ghost btn-sm" id="eq-add" type="button">${icon('plus')}添加题目</button>
              <button class="btn btn-ghost btn-sm" id="eq-import" type="button">${icon('fileText')}导入题目 JSON</button>
              <button class="btn btn-ghost btn-sm" id="eq-export" type="button">${icon('download')}导出当前题目</button>
              <input id="eq-file" type="file" accept=".json,application/json" hidden>
            </div>
            <div id="exam-editor-error" class="auth-error" hidden></div>
            <div class="confirm-actions"><button class="btn btn-ghost" type="button" data-modal-close>取消</button><button class="btn btn-primary" id="exam-editor-save" type="submit">保存考试</button></div>
          </form>`, { className: 'modal-wide' });
        const host = document.getElementById('exam-editor-form');
        const list = host.querySelector('#eq-drafts');
        const audienceSelect = host.querySelector('#ex-audience');
        const classWrap = host.querySelector('#ex-class-wrap');
        const accountsWrap = host.querySelector('#ex-accounts-wrap');
        const classSelect = host.querySelector('#ex-class');
        const classNew = host.querySelector('#ex-class-new');
        const studentBox = host.querySelector('#ex-students');
        const studentSearch = host.querySelector('#ex-student-search');
        const selectedCount = host.querySelector('#ex-selected-count');
        const studentBoxes = () => Array.from(studentBox ? studentBox.querySelectorAll('input[data-exam-student]') : []);
        const syncAudience = () => {
          classWrap.hidden = audienceSelect.value !== 'class';
          accountsWrap.hidden = audienceSelect.value !== 'accounts';
        };
        const syncSelected = () => {
          if (selectedCount) selectedCount.textContent = `已选 ${studentBoxes().filter((box) => box.checked).length} 人`;
        };
        bindClassPicker(classSelect, classNew, initialClass);
        audienceSelect.addEventListener('change', syncAudience);
        if (studentSearch) studentSearch.addEventListener('input', () => {
          const keyword = studentSearch.value.trim().toLowerCase();
          Array.from(studentBox.querySelectorAll('.audience-student')).forEach((row) => {
            row.hidden = !!keyword && !row.dataset.search.includes(keyword);
          });
        });
        if (studentBox) studentBox.addEventListener('change', syncSelected);
        host.querySelector('#ex-select-visible').addEventListener('click', () => {
          studentBoxes().forEach((box) => {
            const row = box.closest('.audience-student');
            if (row && !row.hidden) box.checked = true;
          });
          syncSelected();
        });
        host.querySelector('#ex-clear-visible').addEventListener('click', () => {
          studentBoxes().forEach((box) => {
            const row = box.closest('.audience-student');
            if (row && !row.hidden) box.checked = false;
          });
          syncSelected();
        });
        syncAudience();
        syncSelected();
        const paintDrafts = () => {
          list.innerHTML = drafts.map((q, index) => {
            const type = q.question_type || 'text';
            const choice = type === 'single_choice' || type === 'multiple_choice';
            return `<div class="exam-draft-item" data-qi="${index}">
              <div class="exam-draft-head"><strong>第 ${index + 1} 题</strong><button class="btn btn-ghost btn-sm btn-quiet-danger" data-remove-q="${index}" type="button">${icon('close')}删除</button></div>
              <div class="form-field"><label>题干</label><textarea class="answer-input" data-field="prompt" rows="2" placeholder="输入题目内容">${esc(q.prompt || '')}</textarea></div>
              <div class="form-grid-2">
                <div class="form-field"><label>题型</label><select class="select-input" data-field="question_type">${Object.entries(QUESTION_TYPE_LABELS).map(([value, label]) => `<option value="${value}" ${type === value ? 'selected' : ''}>${label}</option>`).join('')}</select></div>
                <div class="form-field"><label>分值</label><input type="number" min="1" max="1000" data-field="points" value="${esc(q.points || 10)}"></div>
              </div>
              ${choice ? `<div class="form-field"><label>选项（每行一个，如 “A 选项内容”）</label><textarea class="answer-input" data-field="optionsText" rows="3" placeholder="A 第一项&#10;B 第二项">${esc(q.optionsText || '')}</textarea></div>` : ''}
              <div class="form-field"><label>${type === 'multiple_choice' ? '正确答案（多选如 A,C）' : type === 'single_choice' ? '正确答案（选项字母）' : type === 'code' ? '参考代码' : '标准答案'}</label><textarea class="answer-input" data-field="answer_key" rows="${type === 'code' ? 4 : 1}" placeholder="${type === 'single_choice' ? 'A' : type === 'multiple_choice' ? 'A,C' : ''}">${esc(q.answer_key || '')}</textarea></div>
            </div>`;
          }).join('');
          list.querySelectorAll('.exam-draft-item').forEach((box) => {
            const idx = Number(box.dataset.qi);
            box.querySelectorAll('[data-field]').forEach((field) => {
              const eventName = field.tagName === 'SELECT' ? 'change' : 'input';
              field.addEventListener(eventName, () => {
                drafts[idx][field.dataset.field] = field.value;
                if (field.dataset.field === 'question_type') {
                  drafts[idx].question_type = field.value;
                  if (!['single_choice', 'multiple_choice'].includes(field.value)) drafts[idx].optionsText = '';
                  paintDrafts();
                }
              });
            });
          });
          list.querySelectorAll('[data-remove-q]').forEach((btn) => btn.addEventListener('click', () => {
            if (drafts.length <= 1) { A.toast('至少保留一道题', 'info'); return; }
            drafts.splice(Number(btn.dataset.removeQ), 1);
            paintDrafts();
          }));
        };
        paintDrafts();
        host.querySelector('#eq-add').addEventListener('click', () => {
          drafts.push({ question_id: '', prompt: '', question_type: 'text', optionsText: '', answer_key: '', points: 10 });
          paintDrafts();
          list.lastElementChild?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        });
        host.querySelector('#eq-import').addEventListener('click', () => host.querySelector('#eq-file').click());
        host.querySelector('#eq-file').addEventListener('change', async (event) => {
          const file = event.target.files && event.target.files[0];
          if (!file) return;
          try {
            const parsed = JSON.parse(await file.text());
            if (!Array.isArray(parsed)) throw new Error('JSON 顶层必须是题目数组');
            const imported = parsed.map((item) => ({
              question_id: '',
              prompt: String(item.prompt || '').trim(),
              question_type: ['text', 'single_choice', 'multiple_choice', 'code'].includes(item.question_type) ? item.question_type : 'text',
              optionsText: optionLines(Array.isArray(item.options) ? item.options : []),
              answer_key: String(item.answer_key || '').trim(),
              points: Math.max(1, Number(item.points || 10)),
            })).filter((item) => item.prompt && item.answer_key);
            if (!imported.length) throw new Error('没有找到包含题干、答案的有效题目');
            drafts.push(...imported);
            paintDrafts();
            A.toast(`已导入 ${imported.length} 道题目`);
          } catch (err) {
            A.toast(err.message || '题目 JSON 解析失败', 'error');
          } finally {
            event.target.value = '';
          }
        });
        host.querySelector('#eq-export').addEventListener('click', () => {
          const payload = drafts.map((q) => ({
            prompt: String(q.prompt || '').trim(),
            question_type: q.question_type || 'text',
            options: ['single_choice', 'multiple_choice'].includes(q.question_type) ? parseOptionLines(q.optionsText) : [],
            answer_key: String(q.answer_key || '').trim(),
            points: Number(q.points || 10),
          }));
          const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json;charset=utf-8' }));
          const link = document.createElement('a');
          link.href = url;
          link.download = `${exam.exam_id}-questions.json`;
          document.body.appendChild(link);
          link.click();
          link.remove();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
        });
        host.addEventListener('submit', async (event) => {
          event.preventDefault();
          const errBox = host.querySelector('#exam-editor-error');
          const save = host.querySelector('#exam-editor-save');
          const localIso = (id) => {
            const value = host.querySelector(id).value;
            if (!value) throw new Error('请填写考试开始与结束时间');
            return new Date(value).toISOString();
          };
          try {
            const audienceType = audienceSelect.value;
            const className = pickedClass(classSelect, classNew);
            const targetAccounts = studentBoxes().filter((box) => box.checked).map((box) => box.value);
            if (audienceType === 'class' && !className) throw new Error('请选择应考班级');
            if (audienceType === 'accounts' && !targetAccounts.length) throw new Error('请至少勾选一名应考学生');
            const payloadExam = {
              exam_id: exam.exam_id,
              title: host.querySelector('#ex-title').value.trim(),
              description: host.querySelector('#ex-desc').value.trim(),
              start_at: localIso('#ex-start'),
              end_at: localIso('#ex-end'),
              duration_minutes: Number(host.querySelector('#ex-duration').value),
              attempts_allowed: Number(host.querySelector('#ex-attempts').value),
              result_policy: host.querySelector('#ex-policy').value,
              pass_percent: Number(host.querySelector('#ex-pass').value),
              score_policy: host.querySelector('#ex-score-policy').value,
              published: host.querySelector('#ex-published').checked,
              shuffle_questions: host.querySelector('#ex-shuffle').checked,
              audience_type: audienceType,
              class_name: audienceType === 'class' ? className : null,
              accounts: audienceType === 'accounts' ? targetAccounts : [],
            };
            const questions = drafts.map((q, index) => ({
              question_id: `${exam.exam_id}-q${index + 1}`,
              prompt: String(q.prompt || '').trim(),
              points: Number(q.points || 0),
              question_type: q.question_type || 'text',
              options: ['single_choice', 'multiple_choice'].includes(q.question_type) ? parseOptionLines(q.optionsText) : [],
              answer_key: String(q.answer_key || '').trim(),
            }));
            save.disabled = true;
            save.textContent = '正在保存…';
            await A.api('/api/v1/exam-management', { method: 'POST', body: { exam: payloadExam, questions } });
            A.modal.close();
            A.toast('考试已保存');
            data = await A.api('/api/v1/exam-management');
            items = data.items || [];
            audience = data.audience || audience;
            paint();
          } catch (err) {
            errBox.hidden = false;
            errBox.textContent = err.message || '保存失败';
            save.disabled = false;
            save.textContent = '保存考试';
          }
        });
      };

      const openResults = async (examId) => {
        try {
          const result = await A.api(`/api/v1/exams/${encodeURIComponent(examId)}/results`);
          const summary = result.summary || {};
          const exam = result.exam || {};
          A.modal.open(`
            <div class="modal-form">
              <div class="modal-form-head"><span class="card-icon">${icon('activity')}</span><div><h3>${esc(exam.title || examId)} · 成绩统计</h3><p class="muted small">只统计正式应考记录，不包含教师练习；每名学生按最近一次已提交作答计算汇总成绩。</p></div></div>
              <div class="stat-strip">
                ${miniStat('已提交人数', A.fmtNum(summary.submitted), 'blue', `应考 ${summary.assigned || 0} · 进行中 ${summary.in_progress || 0}`)}
                ${miniStat('平均分', summary.average_score ?? '—', 'teal', `最高 ${summary.highest_score ?? '—'} / 最低 ${summary.lowest_score ?? '—'}`)}
                ${miniStat('及格率', summary.pass_rate === null || summary.pass_rate === undefined ? '—' : `${summary.pass_rate}%`, 'green', `按总分的 ${summary.pass_percent || 60}%`)}
                ${miniStat('提交人次', A.fmtNum(summary.submitted_attempts || 0), 'violet', `未开始 ${summary.not_started || 0} · ${exam.question_count} 道题`)}
              </div>
              <h4 class="sub-title">逐题正确率</h4>
              <div class="table-wrap"><table class="mini-table"><thead><tr><th>题目</th><th>题型</th><th>作答</th><th>正确</th><th>正确率</th></tr></thead><tbody>
                ${(result.per_question || []).map((q, i) => `<tr><td>第 ${i + 1} 题 · ${esc(q.prompt.slice(0, 42))}</td><td>${esc(QUESTION_TYPE_LABELS[q.question_type] || q.question_type)}</td><td>${q.answered}</td><td>${q.correct}</td><td>${q.correct_rate}%</td></tr>`).join('')}
              </tbody></table></div>
              <h4 class="sub-title">学生成绩</h4>
              <div class="table-wrap"><table class="mini-table"><thead><tr><th>学号</th><th>学生</th><th>次数</th><th>状态</th><th>成绩</th><th>提交时间</th></tr></thead><tbody>
                ${(result.records || []).length ? result.records.map((r) => `<tr><td class="mono">${esc(r.student_no)}</td><td>${esc(r.display_name || r.username)}</td><td>${r.attempt_no}</td><td>${r.status === 'submitted' ? '已提交' : '作答中'}</td><td>${r.score ?? '—'} / ${r.max_score}</td><td>${esc(r.submitted_at ? A.fmtFull(r.submitted_at) : '—')}</td></tr>`).join('') : `<tr><td colspan="6"><div class="empty-state compact"><p>暂无正式作答记录</p></div></td></tr>`}
              </tbody></table></div>
              <div class="confirm-actions"><button class="btn btn-ghost" id="exam-export-csv" type="button">${icon('download')}导出成绩 CSV</button><button class="btn btn-primary" type="button" data-modal-close>关闭</button></div>
            </div>`, { className: 'modal-wide' });
          const exportBtn = document.getElementById('exam-export-csv');
          exportBtn.disabled = !(result.records || []).length;
          exportBtn.addEventListener('click', () => exportResultsCsv(result));
        } catch (err) {
          A.toast(err.message || '成绩加载失败', 'error');
        }
      };

      paint();
    },
  };
})();
