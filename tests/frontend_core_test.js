/* Node 自带的轻量前端核心回归：不依赖浏览器或第三方 npm 包。 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const store = new Map();
global.localStorage = {
  getItem: (key) => (store.has(key) ? store.get(key) : null),
  setItem: (key, value) => store.set(key, String(value)),
  removeItem: (key) => store.delete(key),
  key: (index) => Array.from(store.keys())[index] ?? null,
  get length() { return store.size; },
};
global.window = global;
global.document = { documentElement: { dataset: {} } };
require(path.join(__dirname, '..', 'frontend', 'assets', 'core.js'));
const A = global.AIEDU;

// 旧考试页不能继续藏在通用视图中：若正式 exam.js 未加载，路由应明确缺失而不是静默回退。
require(path.join(__dirname, '..', 'frontend', 'assets', 'views.js'));
assert.equal(A.views.exam, undefined);
require(path.join(__dirname, '..', 'frontend', 'assets', 'exam.js'));
assert.equal(typeof A.views.exam.render, 'function');
assert.equal(typeof A.views.examManage.render, 'function');

const aliceKey = A.examDraftKey('midterm-2026', { username: 'alice' });
const bobKey = A.examDraftKey('midterm-2026', { username: 'bob' });
assert.notEqual(aliceKey, bobKey);
store.set(aliceKey, '{"answers":{"q1":"alice"}}');
store.set(bobKey, '{"answers":{"q1":"bob"}}');
store.set('ai_edu_exam_draft_midterm-2026', '{"answers":{"q1":"legacy"}}');
A.clearExamDrafts({ username: 'alice' });
assert.equal(store.has(aliceKey), false);
assert.equal(store.has(bobKey), true);
assert.equal(store.has('ai_edu_exam_draft_midterm-2026'), false);

assert.equal(A.csvCell('normal'), 'normal');
assert.equal(A.csvCell('=SUM(1,2)'), '"\'=SUM(1,2)"');
assert.equal(A.csvCell('+cmd'), "'+cmd");
assert.equal(A.csvCell('-1'), "'-1");
assert.equal(A.csvCell('@formula'), "'@formula");
assert.equal(A.csvCell('a,b'), '"a,b"');
assert.equal(A.csvCell('a"b'), '"a""b"');

assert.equal(A.giteaUrl('class-2301/project-a'), '/api/v1/repo-open/class-2301/project-a');
assert.equal(
  A.giteaUrl('class-2301/project-a', '/commit/abc1234'),
  '/api/v1/repo-open/class-2301/project-a?path=%2Fcommit%2Fabc1234',
);
assert.equal(
  A.giteaUrl('class-2301/project-a', '/actions'),
  '/api/v1/repo-open/class-2301/project-a?path=%2Factions',
);

// 弹窗动画不能覆盖 translateX(-50%) 居中变换，否则右侧会超出视口。
const appCss = fs.readFileSync(path.join(__dirname, '..', 'frontend', 'assets', 'app.css'), 'utf8');
const modalRule = appCss.match(/\.modal-panel\s*\{([\s\S]*?)\}/)?.[1] || '';
assert.match(modalRule, /animation:\s*modalIn\b/);
assert.doesNotMatch(modalRule, /animation:\s*fadeUp\b/);
assert.match(appCss, /@keyframes modalIn\s*\{[\s\S]*?translate\(-50%,\s*6px\)[\s\S]*?translate\(-50%,\s*0\)/);

// 实名开通必须包含强制改密、不可误关结果框和统一开通接口。
const appJs = fs.readFileSync(path.join(__dirname, '..', 'frontend', 'assets', 'app.js'), 'utf8');
const coreJs = fs.readFileSync(path.join(__dirname, '..', 'frontend', 'assets', 'core.js'), 'utf8');
const viewsJs = fs.readFileSync(path.join(__dirname, '..', 'frontend', 'assets', 'views.js'), 'utf8');
const indexHtml = fs.readFileSync(path.join(__dirname, '..', 'frontend', 'index.html'), 'utf8');
const examJs = fs.readFileSync(path.join(__dirname, '..', 'frontend', 'assets', 'exam.js'), 'utf8');
assert.match(appJs, /must_change_password/);
assert.match(appJs, /dismissible:\s*!force/);
assert.match(coreJs, /close\(force = false\)/);
assert.match(viewsJs, /\/api\/v1\/onboarding\/accounts/);
assert.match(viewsJs, /实名开通/);
assert.match(viewsJs, /\/api\/v1\/assignments/);
assert.match(viewsJs, /\/api\/v1\/assignments\/audience/);
assert.match(viewsJs, /派发新作业/);
assert.match(viewsJs, /我的作业/);
assert.match(viewsJs, /准备学生仓库/);
assert.match(viewsJs, /data-student-account/);
assert.match(viewsJs, /audience_type/);
assert.match(viewsJs, /指定学生（可多选）/);
assert.match(viewsJs, /\/repos`, \{ method: 'POST'/);
assert.match(viewsJs, /function classOptionsHtml/);
assert.match(viewsJs, /新增班级/);
assert.match(viewsJs, /id="nu-class-new"/);
assert.match(viewsJs, /\/api\/v1\/ops\/monitoring/);
assert.match(viewsJs, /监控健康摘要/);
assert.match(viewsJs, /当前活动告警/);
assert.match(viewsJs, /人工复核确认/);
assert.match(viewsJs, /assessment-review-form/);
assert.match(viewsJs, /\/review`, \{ method: 'POST'/);
assert.match(indexHtml, /views\.js\?v=20261227-assessment-review/);
assert.match(examJs, /revision:\s*state\.revision/);
assert.match(examJs, /应考对象/);
assert.match(examJs, /data-exam-student/);
assert.match(examJs, /提交人次/);
assert.match(examJs, /release-results/);
assert.match(examJs, /data-exam-copy/);
assert.match(examJs, /score_policy/);
assert.match(examJs, /saveRetryTimer/);
assert.match(examJs, /performance\.now\(\)/);
assert.match(appCss, /\.audience-students\s*\{[\s\S]*?max-height:/);
assert.match(appCss, /\.form-field \.audience-student input\[type="checkbox"\]/);
assert.match(appCss, /\.metric-card\.is-bad\s*\{/);

(async () => {
  global.fetch = async () => { throw new TypeError('fetch failed'); };
  await assert.rejects(() => A.api('/api/v1/healthz'), /无法连接服务/);
  console.log('frontend_core_test: ok');
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
