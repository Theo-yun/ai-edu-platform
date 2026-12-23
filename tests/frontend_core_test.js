/* Node 自带的轻量前端核心回归：不依赖浏览器或第三方 npm 包。 */
const assert = require('node:assert/strict');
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

(async () => {
  global.fetch = async () => { throw new TypeError('fetch failed'); };
  await assert.rejects(() => A.api('/api/v1/healthz'), /无法连接服务/);
  console.log('frontend_core_test: ok');
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
