/* 正式在线考试页：考试窗口、服务端草稿、截止自动交卷、幂等提交与结果策略 */
(() => {
  'use strict';

  const A = window.AIEDU;
  const esc = A.esc;
  const icon = A.icon;
  const charts = A.charts;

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
      let retryTimer = null;
      let revision = 0;
      let savedRevision = 0;
      let state = null;
      let disposed = false;

      const clearTimers = () => {
        clearInterval(timer);
        clearTimeout(saveTimer);
        clearTimeout(retryTimer);
        timer = null;
        saveTimer = null;
        retryTimer = null;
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
          body: JSON.stringify({ answers: state.answers }),
        }).catch(() => {});
      };
      window.addEventListener('pagehide', flushDraft);

      const cleanup = () => {
        disposed = true;
        clearTimers();
        window.removeEventListener('pagehide', flushDraft);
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
        let deadlineTs = Date.now() + Math.max(0, Number(attempt.remaining_seconds || 0)) * 1000;
        let submitting = false;
        let retryCount = 0;
        state = {
          attempt_id: attempt.attempt_id,
          exam: attempt.exam,
          status: 'in_progress',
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
                      <span class="question-title" id="q-title-${esc(q.question_id)}">${esc(q.prompt)}</span>
                      <span class="points-tag">${esc(q.points)} 分</span>
                    </div>
                    <input id="answer-${esc(q.question_id)}" type="text" class="answer-input" data-qid="${esc(q.question_id)}" aria-labelledby="q-title-${esc(q.question_id)}" placeholder="输入答案后按 Enter 进入下一题" value="${esc(state.answers[q.question_id] || '')}" autocomplete="off" spellcheck="false">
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
            const result = await A.api(`/api/v1/exam-attempts/${encodeURIComponent(state.attempt_id)}/draft`, { method: 'PUT', body: { answers: snapshot } });
            if (result.status === 'submitted') {
              paintSubmitted(result);
              return true;
            }
            savedRevision = Math.max(savedRevision, savingRev);
            if (revision === savingRev) setSaveState(`已保存 ${A.fmtTime(result.last_saved_at, false)}`);
            else scheduleSave();
            return true;
          } catch (err) {
            if (!silent) setSaveState(`保存失败：${err.message || '请检查网络'}`, true);
            return false;
          }
        };

        const scheduleSave = () => {
          clearTimeout(saveTimer);
          saveTimer = setTimeout(() => saveNow(), 800);
        };

        const submit = async (automatic = false) => {
          if (!state || state.status !== 'in_progress' || submitting) return;
          submitting = true;
          clearTimeout(saveTimer);
          clearTimeout(retryTimer);
          submitBtn.disabled = true;
          submitBtn.innerHTML = `<span class="spinner"></span>${automatic ? '正在自动交卷…' : '正在评分…'}`;
          if (automatic) setSaveState('到达截止时间，正在提交服务端草稿…');
          try {
            await saveNow({ silent: true });
            if (!state || state.status !== 'in_progress') return;
            const result = await A.api(`/api/v1/exam-attempts/${encodeURIComponent(state.attempt_id)}/submit`, {
              method: 'POST',
              body: { answers: state.answers },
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
          const remaining = Math.max(0, Math.ceil((deadlineTs - Date.now()) / 1000));
          timerEl.textContent = formatClock(remaining);
          timerEl.classList.toggle('is-urgent', remaining <= 60);
          if (remaining <= 0) {
            clearInterval(timer);
            submit(true);
          }
        };
        timer = setInterval(tick, 1000);
        tick();

        inputs.forEach((input, index) => {
          input.addEventListener('input', () => {
            state.answers[input.dataset.qid] = input.value;
            revision += 1;
            updateProgress();
            setSaveState('有未保存的更改…');
            scheduleSave();
          });
          input.addEventListener('keydown', (event) => {
            if (event.key !== 'Enter') return;
            event.preventDefault();
            if (index < inputs.length - 1) inputs[index + 1].focus();
            else submit(false);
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
            const input = card && card.querySelector('.answer-input');
            if (input) {
              input.scrollIntoView({ behavior: 'smooth', block: 'center' });
              setTimeout(() => input.focus({ preventScroll: true }), 180);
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
})();
