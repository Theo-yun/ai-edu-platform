#!/usr/bin/env bash
# 构建判分沙箱镜像并启动/更新平台与判分服务（在宿主机 WSL / Linux 仓库根目录执行）。
# 用法：bash scripts/deploy_grader.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
COMPOSE_DIR="$ROOT/deploy/compose"
ENV_FILE="$COMPOSE_DIR/.env"

if [ ! -f "$ENV_FILE" ]; then
  echo "缺少 $ENV_FILE，请先参考 .env.example 配置" >&2
  exit 1
fi
# 防御：.env 若在 Windows 侧编辑/写入过会带 CRLF，source 时报 $'\r': command not found
if grep -q $'\r' "$ENV_FILE"; then
  sed -i 's/\r$//' "$ENV_FILE"
  echo "[warn] 检测到 .env 为 CRLF 换行，已就地转为 LF" >&2
fi
set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a

: "${GRADER_IMAGE:=ai-edu/grader-python:3.12}"
: "${GRADER_WORK_ROOT:?需要在 .env 设置 GRADER_WORK_ROOT（宿主机绝对路径，且与容器内路径一致）}"
: "${GRADER_SERVICE_TOKEN:?需要在 .env 设置 GRADER_SERVICE_TOKEN}"

mkdir -p "$GRADER_WORK_ROOT"
chmod 755 "$GRADER_WORK_ROOT"

echo "[1/4] 构建判分沙箱镜像 $GRADER_IMAGE"
docker build -f "$ROOT/deploy/Dockerfile.grader" -t "$GRADER_IMAGE" "$ROOT"

echo "[2/4] 重建并启动 ai-edu 与 grader 服务"
(cd "$COMPOSE_DIR" && docker compose up -d --build ai-edu grader)

echo "[3/4] 等待判分服务 /healthz"
ready=0
for i in $(seq 1 30); do
  if (cd "$COMPOSE_DIR" && docker compose exec -T grader python -c \
      "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8081/healthz', timeout=2).status == 200 else 1)" \
      >/dev/null 2>&1); then
    ready=1
    break
  fi
  sleep 2
done
if [ "$ready" != "1" ]; then
  echo "grader 未就绪，请检查：docker compose logs --tail=80 grader" >&2
  exit 1
fi
(cd "$COMPOSE_DIR" && docker compose exec -T grader python -c \
  "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8081/healthz', timeout=3).read().decode())")

echo "[4/4] 判定一致性自测（engine 沙箱后端）"
if command -v python3 >/dev/null 2>&1; then
  (cd "$ROOT" && GRADER_IMAGE="$GRADER_IMAGE" PYTHONPATH=. python3 scripts/grader_selftest.py \
    --backend engine --json-out reports/generated/grader-selftest-engine.json) || \
    echo "自测失败或 Python 环境缺依赖，可稍后手动执行：make grader-selftest"
else
  echo "宿主机无 python3，跳过自测"
fi

cat <<'EOF'
部署完成。验证端到端自动测评（模拟 CI 上报，真实拉取归档 + 真实沙箱判分）：
  cd deploy/compose && docker compose exec -T ai-edu python scripts/verify_auto_assessment.py --repo class-2301/project-a
随后门户「测评结果」或 GET /api/v1/assessments 即可看到自动生成的记录。
EOF
