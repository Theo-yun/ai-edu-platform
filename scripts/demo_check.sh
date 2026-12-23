#!/usr/bin/env bash
# 答辩演示前自检：在 WSL 仓库根目录执行 `bash scripts/demo_check.sh`
# 退出码 0 表示演示环境全部就绪；非 0 表示有检查项未通过（按 [FAIL] 逐项处理）。
# 只做只读探测，不修改任何数据，不打印任何密码。
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PASS=0
FAIL=0
ok() { printf '  [ OK ] %s\n' "$1"; PASS=$((PASS + 1)); }
bad() { printf '  [FAIL] %s\n' "$1"; FAIL=$((FAIL + 1)); }

# 门户接口需要登录：从环境变量或 deploy/compose/.env 读取演示账号（默认教师），不打印口令
AUTH_JAR="$(mktemp)"
trap 'rm -f "$AUTH_JAR"' EXIT
env_file="deploy/compose/.env"
env_val() { # key default
  local key="$1" default="${2:-}" val
  local -n ref="$key"
  val="${ref:-}"
  if [[ -z "$val" && -f "$env_file" ]]; then
    val="$(grep -E "^${key}=" "$env_file" | tail -n1 | cut -d= -f2- || true)"
  fi
  printf '%s' "${val:-$default}"
}
DEMO_USER="$(env_val AI_EDU_DEMO_USER teacher)"
DEMO_PASS="$(env_val AI_EDU_DEMO_PASSWORD '')"

check_http() { # name url [expected_code]
  local name="$1" url="$2" expect="${3:-200}" code
  code="$(curl -sk -b "$AUTH_JAR" -o /dev/null -w '%{http_code}' --max-time 6 "$url" || true)"
  if [[ "$code" == "$expect" ]]; then ok "$name (HTTP $code)"; else bad "$name (期望 $expect，实际 ${code:-无响应})"; fi
}

echo "== 1) 容器状态（Docker Compose） =="
if command -v docker >/dev/null 2>&1; then
  for svc in postgres gitea gitea-runner ai-edu optics-vlab alert-relay prometheus alertmanager grafana loki promtail nginx node-exporter cadvisor blackbox-exporter; do
    state="$(docker compose -f deploy/compose/docker-compose.yml ps --format '{{.Service}} {{.State}}' 2>/dev/null | awk -v s="$svc" '$1==s {print $2}')"
    if [[ "$state" == "running" ]]; then
      ok "容器 $svc running"
    else
      bad "容器 $svc 状态=${state:-未创建}"
    fi
  done
else
  bad "未找到 docker 命令（请在 WSL 中执行本脚本）"
fi

echo "== 2) 服务入口可达性 =="
check_http "AI_EDU 健康检查" "https://localhost/healthz"
check_http "Gitea 首页" "https://localhost/"
check_http "Grafana 健康检查" "https://localhost/monitor/api/health"
check_http "Prometheus ready" "http://localhost:9090/-/ready"
check_http "Prometheus targets" "http://localhost:9090/api/v1/targets"
check_http "Alertmanager ready" "http://localhost:9093/-/ready"
check_http "optics-vlab 页面" "https://localhost/vlab/"

echo "== 2.1) 门户登录与权限校验 =="
noauth_code="$(curl -sk -o /dev/null -w '%{http_code}' --max-time 6 'https://localhost/api/v1/signals?account=alice' || true)"
if [[ "$noauth_code" == "401" ]]; then
  ok "未登录访问受保护接口被拒绝 (HTTP 401)"
else
  bad "未登录访问受保护接口应返回 401，实际 ${noauth_code:-无响应}"
fi
login_code="000"
if [[ -n "$DEMO_PASS" ]]; then
  login_code="$(curl -sk -c "$AUTH_JAR" -o /dev/null -w '%{http_code}' --max-time 8 \
    -H 'Content-Type: application/json' \
    -d "$(printf '{\"username\":\"%s\",\"password\":\"%s\"}' "$DEMO_USER" "$DEMO_PASS")" \
    'https://localhost/api/v1/auth/login' || true)"
fi
if [[ "$login_code" == "200" ]]; then
  ok "门户登录成功（用户 $DEMO_USER）"
else
  bad "门户登录失败（用户 $DEMO_USER，HTTP ${login_code:-无响应}）：在 deploy/compose/.env 设置 AI_EDU_DEMO_USER/AI_EDU_DEMO_PASSWORD 并确认已运行 seed_users.py"
fi
check_http "考试题目接口" "https://localhost/api/v1/exams/midterm-2026/questions"

echo "== 3) 演示数据 =="
sig="$(curl -sk -b "$AUTH_JAR" --max-time 6 'https://localhost/api/v1/signals?account=alice' || true)"
if echo "$sig" | grep -q '"signal_type"'; then
  cnt="$(echo "$sig" | grep -o '"count": *[0-9]*' | head -n1 | grep -o '[0-9]*' || true)"
  ok "alice 已派生信号（count=${cnt:-?}）"
else
  bad "alice 无信号：检查 Webhook 配置或先运行脚本准备演示数据"
fi

echo "== 4) 监控状态 =="
targets="$(curl -s --max-time 5 http://localhost:9090/api/v1/targets || true)"
if echo "$targets" | grep -q '"health":"down"'; then
  bad "存在 down 的抓取目标（打开 http://localhost:9090/targets 查看）"
else
  ok "所有抓取目标均为 up"
fi
alerts="$(curl -s --max-time 5 http://localhost:9090/api/v1/alerts || true)"
alert_count="$(echo "$alerts" | grep -o '"alertname":"' | wc -l | tr -d ' ')"
if [[ "$alert_count" == "0" ]]; then
  ok "当前无告警（适合开始演示）"
else
  printf '  [INFO] 当前有 %s 条告警，演示前确认是否预期（http://localhost:9090/alerts）\n' "$alert_count"
fi

echo "== 5) 证据与脚本 =="
for f in \
  reports/generated/grader-selftest-docker.json \
  reports/generated/migration-verify-20261218T005555Z.json \
  reports/generated/loadtest-report-20261218.md \
  reports/generated/restore-drill-report-20261218.md \
  reports/generated/k3s-rollout-drill-report-20261218.md \
  reports/generated/ci-metrics-20261218.json \
  docs/verification.md \
  docs/demo-guide.md; do
  if [[ -f "$f" ]]; then ok "存在 $f"; else bad "缺少 $f"; fi
done
[[ -x scripts/grader_selftest.py ]] || true
command -v python3 >/dev/null 2>&1 && ok "python3 可用" || bad "未找到 python3"

echo
echo "结果：通过 ${PASS} 项，失败 ${FAIL} 项"
if [[ "$FAIL" -eq 0 ]]; then
  echo "演示环境就绪。"
  exit 0
else
  echo "请先修复 [FAIL] 项后再演示。"
  exit 1
fi
