import http from 'k6/http';
import { check, sleep } from 'k6';
import { randomIntBetween } from 'https://jslib.k6.io/k6-utils/1.4.0/index.js';

// 在线考试压测：200 人并发作答，提交接口 P95 ≤ 500ms、错误率 < 0.1%
// 运行（需登录；建议使用教师账号，可保留随机学号负载）：
//   k6 run -e BASE_URL=https://exam.class2301.edu.cn \
//          -e EXAM_USERNAME=teacher -e EXAM_PASSWORD='<teacher 口令>' loadtest/exam.js
const BASE_URL = __ENV.BASE_URL || 'http://127.0.0.1:8080';
const EXAM_ID = __ENV.EXAM_ID || 'midterm-2026';
const USERNAME = __ENV.EXAM_USERNAME || 'teacher';
const PASSWORD = __ENV.EXAM_PASSWORD || '';

export const options = {
  scenarios: {
    exam_submit: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '30s', target: 50 },
        { duration: '1m', target: 200 },
        { duration: '3m', target: 200 },
        { duration: '30s', target: 0 },
      ],
      gracefulRampDown: '30s',
    },
  },
  thresholds: {
    'http_req_duration{name:exam_submit}': ['p(95)<500'],
    'http_req_failed{name:exam_submit}': ['rate<0.001'],
    checks: ['rate>0.999'],
  },
};

function login(tags) {
  const res = http.post(`${BASE_URL}/api/v1/auth/login`, JSON.stringify({ username: USERNAME, password: PASSWORD }), {
    headers: { 'Content-Type': 'application/json' },
    tags,
  });
  return res.status === 200 ? res.json('csrf_token') : '';
}

export function setup() {
  const csrf = login({ name: 'exam_login' });
  check(csrf, { 'login 200': (v) => !!v });
  const res = http.get(`${BASE_URL}/api/v1/exams/${EXAM_ID}/questions`, {
    headers: csrf ? { 'X-CSRF-Token': csrf } : {},
    tags: { name: 'exam_questions' },
  });
  check(res, { 'questions 200': (r) => r.status === 200 });
  return { questions: res.status === 200 ? res.json('questions') : [] };
}

// 每个 VU 首次迭代时登录一次；k6 默认按 VU 维护 Cookie Jar，会话在后续迭代复用。
let csrfToken = '';

export default function (data) {
  if (!csrfToken) {
    csrfToken = login({ name: 'exam_login' });
    if (!csrfToken) {
      check(false, { 'login 200': () => false });
      return;
    }
  }
  const studentNo = `232892${String(randomIntBetween(1, 9999)).padStart(4, '0')}`;
  const answers = {};
  for (const q of data.questions) {
    answers[q.question_id] = q.question_id === 'q3' ? '/26' : '2';
  }
  const payload = JSON.stringify({ student_no: studentNo, answers });
  const res = http.post(`${BASE_URL}/api/v1/exams/${EXAM_ID}/submit`, payload, {
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken },
    tags: { name: 'exam_submit' },
  });
  if (res.status === 401) csrfToken = ''; // 会话过期时下一次迭代重新登录
  check(res, {
    'submit status 201': (r) => r.status === 201,
    'has score': (r) => r.status === 201 && typeof r.json('score') === 'number',
  });
  sleep(randomIntBetween(1, 3));
}
