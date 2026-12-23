#!/usr/bin/env bash
# k3s/Helm 滚动更新与回滚演练：
#   部署 postgres（数据层）→ Helm 安装 ai-edu（2 副本，maxUnavailable=0）→ NodePort 持续探活
#   → 镜像 1.0.0 → 1.0.1 滚动更新并计时 → rollout undo 回滚并计时 → 输出 JSON 报告
#
# 前置条件（在 WSL/部署机执行一次）：
#   1) k3s 已安装且节点 Ready，helm 可用，KUBECONFIG 可访问集群
#   2) 镜像已导入 k3s containerd（k3s 不走 docker daemon）：
#        docker save ai-edu/platform:1.0.0 | sudo k3s ctr images import -
#        docker save ai-edu/platform:1.0.1 | sudo k3s ctr images import -
#        docker save postgres:16.3-alpine | sudo k3s ctr images import -
#   3) 凭据取自 deploy/compose/.env（或同名的环境变量）
#
# 用法：deploy/k3s/drill.sh
# 产物：reports/generated/k3s-rollout-drill-<UTC时间戳>.json
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
NS="${NS:-ai-edu}"
RELEASE="${RELEASE:-ai-edu}"
REPO="${IMAGE_REPO:-ai-edu/platform}"
OLD_TAG="${OLD_TAG:-1.0.0}"
NEW_TAG="${NEW_TAG:-1.0.1}"
ROLLBACK_TARGET_SECONDS="${ROLLBACK_TARGET_SECONDS:-300}"
ROLLOUT_TIMEOUT="${ROLLOUT_TIMEOUT:-180s}"
PROBE_INTERVAL="${PROBE_INTERVAL:-0.1}"
REPORT_DIR="${REPORT_DIR:-${ROOT_DIR}/reports/generated}"
mkdir -p "$REPORT_DIR"

ENV_FILE="${ROOT_DIR}/deploy/compose/.env"
if [[ -f "$ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi
: "${POSTGRES_USER:?缺少 POSTGRES_USER（请先 source deploy/compose/.env）}"
: "${POSTGRES_PASSWORD:?缺少 POSTGRES_PASSWORD}"
: "${POSTGRES_DB:?缺少 POSTGRES_DB}"
: "${AI_EDU_WEBHOOK_SECRET:?缺少 AI_EDU_WEBHOOK_SECRET}"

export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/config}"
command -v kubectl >/dev/null || { echo "缺少 kubectl（k3s 自带，检查 PATH）" >&2; exit 1; }
command -v helm >/dev/null || { echo "缺少 helm" >&2; exit 1; }
command -v python3 >/dev/null || { echo "缺少 python3" >&2; exit 1; }

echo "[drill] 1/6 集群与命名空间/凭据/数据层"
kubectl get nodes >/dev/null
if ! kubectl -n kube-system rollout status deploy/local-path-provisioner --timeout=120s >/dev/null 2>&1; then
  echo "[drill] kube-system 基础组件未就绪（local-path-provisioner/CoreDNS），PVC 无法绑定。" >&2
  echo "[drill] 多为 k3s 内置 containerd 拉不到 docker.io 基础镜像：请配置 /etc/rancher/k3s/registries.yaml 并重启 k3s（见 deploy/k3s/README.md）。" >&2
  kubectl -n kube-system get pods -o wide >&2 || true
  exit 1
fi
kubectl apply -f "${SCRIPT_DIR}/manifests/namespace.yaml" >/dev/null
K8S_DB_URL="postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/${POSTGRES_DB}"
kubectl -n "$NS" create secret generic postgres-credentials \
  --from-literal=POSTGRES_USER="$POSTGRES_USER" \
  --from-literal=POSTGRES_PASSWORD="$POSTGRES_PASSWORD" \
  --from-literal=POSTGRES_DB="$POSTGRES_DB" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl -n "$NS" create secret generic ai-edu-secrets \
  --from-literal=AI_EDU_DB_URL="$K8S_DB_URL" \
  --from-literal=AI_EDU_WEBHOOK_SECRET="$AI_EDU_WEBHOOK_SECRET" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl apply -f "${SCRIPT_DIR}/manifests/postgres.yaml" >/dev/null
kubectl -n "$NS" rollout status statefulset/postgres --timeout=240s

echo "[drill] 2/6 Helm 安装 ${RELEASE}（${REPO}:${OLD_TAG}，2 副本，NodePort）"
helm upgrade --install "$RELEASE" "${ROOT_DIR}/deploy/helm/ai-edu" -n "$NS" \
  --set image.repository="$REPO" \
  --set image.tag="$OLD_TAG" \
  --set image.pullPolicy=IfNotPresent \
  --set existingSecret=ai-edu-secrets \
  --set service.type=NodePort \
  --set autoscaling.enabled=false \
  --set ingress.enabled=false \
  --wait --timeout 3m >/dev/null

NODE_PORT="$(kubectl -n "$NS" get svc "$RELEASE" -o jsonpath='{.spec.ports[0].nodePort}')"
NODE_IP="$(hostname -I | awk '{print $1}')"
PROBE_URL=""
for host in "$NODE_IP" 127.0.0.1; do
  if curl -fsS --max-time 2 "http://${host}:${NODE_PORT}/readyz" >/dev/null 2>&1; then
    PROBE_URL="http://${host}:${NODE_PORT}/readyz"
    break
  fi
done
[[ -n "$PROBE_URL" ]] || { echo "无法通过 NodePort ${NODE_PORT} 访问 /readyz（检查 kube-proxy/防火墙）" >&2; exit 1; }
echo "[drill] 探活地址: ${PROBE_URL}"

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"; [[ -n "${PROBE_PID:-}" ]] && kill "$PROBE_PID" 2>/dev/null || true' EXIT
PROBE_PY="${TMP_DIR}/probe.py"
cat > "$PROBE_PY" <<'PY'
import collections, json, os, sys, time, urllib.error, urllib.request

url, stop_file, out_file, interval = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
codes = collections.Counter()
total = 0
started = time.time()
while not os.path.exists(stop_file):
    total += 1
    try:
        with urllib.request.urlopen(url, timeout=1.5) as resp:
            code = str(resp.status)
    except urllib.error.HTTPError as exc:
        code = str(exc.code)
    except Exception as exc:  # 连接拒绝/超时等
        code = type(exc).__name__
    codes[code] += 1
    time.sleep(interval)
fails = total - codes.get("200", 0)
json.dump(
    {
        "url": url,
        "probes": total,
        "failures": fails,
        "status_codes": dict(codes),
        "duration_seconds": round(time.time() - started, 2),
    },
    open(out_file, "w", encoding="utf-8"),
)
PY

start_probe() {
  STOP_FILE="${TMP_DIR}/stop.$1"
  OUT_FILE="${TMP_DIR}/probe.$1.json"
  rm -f "$STOP_FILE" "$OUT_FILE"
  python3 "$PROBE_PY" "$PROBE_URL" "$STOP_FILE" "$OUT_FILE" "$PROBE_INTERVAL" &
  PROBE_PID=$!
  sleep 1.5
}
stop_probe() {
  touch "$STOP_FILE"
  wait "$PROBE_PID" 2>/dev/null || true
  PROBE_PID=""
  for _ in $(seq 1 30); do
    [[ -s "$OUT_FILE" ]] && break
    sleep 0.2
  done
  cat "$OUT_FILE"
}

echo "[drill] 3/6 滚动更新 ${OLD_TAG} -> ${NEW_TAG}"
start_probe rollout
T0=$(date +%s%3N)
kubectl -n "$NS" set image "deploy/${RELEASE}" "ai-edu=${REPO}:${NEW_TAG}" >/dev/null
kubectl -n "$NS" rollout status "deploy/${RELEASE}" --timeout="$ROLLOUT_TIMEOUT" >/dev/null
T1=$(date +%s%3N)
ROLLOUT_MS=$((T1 - T0))
PROBE_ROLLOUT_JSON="$(stop_probe)"
echo "[drill] 滚动更新完成: $((ROLLOUT_MS)) ms；探针: ${PROBE_ROLLOUT_JSON}"

echo "[drill] 4/6 回滚到上一版本（目标 ≤ ${ROLLBACK_TARGET_SECONDS}s）"
start_probe rollback
T0=$(date +%s%3N)
kubectl -n "$NS" rollout undo "deploy/${RELEASE}" >/dev/null
kubectl -n "$NS" rollout status "deploy/${RELEASE}" --timeout="$ROLLOUT_TIMEOUT" >/dev/null
T1=$(date +%s%3N)
ROLLBACK_MS=$((T1 - T0))
PROBE_ROLLBACK_JSON="$(stop_probe)"
echo "[drill] 回滚完成: $((ROLLBACK_MS)) ms；探针: ${PROBE_ROLLBACK_JSON}"

echo "[drill] 5/6 校验当前镜像已回到 ${OLD_TAG}"
CURRENT_IMAGE="$(kubectl -n "$NS" get "deploy/${RELEASE}" -o jsonpath='{.spec.template.spec.containers[0].image}')"
POD_IMAGES="$(kubectl -n "$NS" get pods -l app.kubernetes.io/name=ai-edu -o jsonpath='{range .items[*]}{.metadata.name}={.spec.containers[0].image}{"\n"}{end}')"
REPLICAS_READY="$(kubectl -n "$NS" get "deploy/${RELEASE}" -o jsonpath='{.status.readyReplicas}/{.spec.replicas}')"
REVISION="$(kubectl -n "$NS" get "deploy/${RELEASE}" -o jsonpath='{.metadata.annotations.deployment\.kubernetes\.io/revision}')"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
REPORT_FILE="${REPORT_DIR}/k3s-rollout-drill-${STAMP}.json"
echo "[drill] 6/6 写入报告 ${REPORT_FILE}"
export R_STAMP="$STAMP" R_NS="$NS" R_RELEASE="$RELEASE" R_REPO="$REPO" \
  R_OLD_TAG="$OLD_TAG" R_NEW_TAG="$NEW_TAG" R_CURRENT_IMAGE="$CURRENT_IMAGE" \
  R_POD_IMAGES="$POD_IMAGES" R_REPLICAS_READY="$REPLICAS_READY" R_REVISION="$REVISION" \
  R_PROBE_URL="$PROBE_URL" R_ROLLBACK_TARGET="$ROLLBACK_TARGET_SECONDS"
python3 - "$REPORT_FILE" "$ROLLOUT_MS" "$ROLLBACK_MS" "$PROBE_ROLLOUT_JSON" "$PROBE_ROLLBACK_JSON" <<'PY'
import json, os, sys

report_file, rollout_ms, rollback_ms, probe_rollout, probe_rollback = sys.argv[1:6]
env = os.environ
rollout = json.loads(probe_rollout)
rollback = json.loads(probe_rollback)
before = f"{env['R_REPO']}:{env['R_OLD_TAG']}"
target = int(env["R_ROLLBACK_TARGET"])
report = {
    "timestamp_utc": env["R_STAMP"],
    "namespace": env["R_NS"],
    "helm_release": env["R_RELEASE"],
    "image_before": before,
    "image_after": f"{env['R_REPO']}:{env['R_NEW_TAG']}",
    "current_image": env["R_CURRENT_IMAGE"],
    "pod_images": env["R_POD_IMAGES"].splitlines(),
    "replicas_ready": env["R_REPLICAS_READY"],
    "deployment_revision": env["R_REVISION"],
    "strategy": {"type": "RollingUpdate", "maxUnavailable": 0, "maxSurge": 1},
    "probe_url": env["R_PROBE_URL"],
    "rollout": {
        "duration_seconds": round(int(rollout_ms) / 1000, 2),
        "probes": rollout["probes"],
        "failures": rollout["failures"],
        "status_codes": rollout["status_codes"],
    },
    "rollback": {
        "duration_seconds": round(int(rollback_ms) / 1000, 2),
        "probes": rollback["probes"],
        "failures": rollback["failures"],
        "status_codes": rollback["status_codes"],
    },
    "targets": {"rollback_seconds": target, "zero_downtime": True},
    "checks": {
        "zero_downtime_rollout": rollout["failures"] == 0,
        "zero_downtime_rollback": rollback["failures"] == 0,
        "rollback_within_target": int(rollback_ms) / 1000 <= target,
        "restored_to_original_image": env["R_CURRENT_IMAGE"] == before,
    },
}
report["meets_target"] = all(report["checks"].values())
with open(report_file, "w", encoding="utf-8") as fh:
    json.dump(report, fh, ensure_ascii=False, indent=2)
print(json.dumps(report, ensure_ascii=False, indent=2))
PY
